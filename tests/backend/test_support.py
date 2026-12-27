"""UC-16/UC-17 support tickets: HTTP contract with real Auth over a mocked repository.

Row access and status rules run on real PostgreSQL in tests/integration/test_support.py.
"""
from contextlib import nullcontext
from datetime import datetime, timezone
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy import select

from apps.backend.api.app import app
from apps.backend.api.routes.domains import account_repository
from shared.auth.db import transaction
from shared.auth.directory import account_names, active_role_accounts
from shared.auth.models import User, UserRole
from shared.db.errors import DomainConflict
from support import service
from tests.backend.test_rbac import client, login

TICKETS, QUEUE, ASSIGN = '/api/v1/support/tickets', '/api/v1/support/queue', '/api/v1/support/assignments'
AT = datetime(2026, 12, 27, 3, tzinfo=timezone.utc)
PASSWORDS = {'mai': 'Mai-patient-2026', 'an': 'An-hcp-2026', 'khoa': 'Khoa-support-2026', 'ha': 'Ha-admin-2026'}


def ticket(**changes):
    return {'id': uuid4(), 'subject': 'Synthetic', 'status': 'OPEN', 'created_at': AT, 'updated_at': AT,
            'requester_user_id': uuid4(), 'assigned_support_user_id': None, **changes}


@pytest.fixture
def repo(monkeypatch):
    repo = Mock(owner=uuid4(), permissions=frozenset())
    repo.domain_transaction = nullcontext
    repo._all.return_value = []
    repo._insert.side_effect = lambda table, **values: ticket(**{k: v for k, v in values.items() if k in ('requester_user_id', 'subject')})
    monkeypatch.setattr(service, 'account_names', lambda ids: {str(value): 'Synthetic name' for value in ids})
    app.dependency_overrides[account_repository] = lambda: repo
    yield repo
    app.dependency_overrides.pop(account_repository, None)


@pytest.mark.parametrize('name', PASSWORDS)
def test_every_role_can_report_an_issue(client, repo, name):
    login(client, name, PASSWORDS[name])
    response = client.post(TICKETS, json={'subject': '  Lỗi lịch ', 'description': ' Trang trắng '})
    assert response.status_code == 201, response.text
    body = response.json()
    assert body['subject'] == 'Lỗi lịch' and body['status'] == 'OPEN' and body['code'].startswith('SUP-')
    assert repo._insert.call_args.kwargs['content'] == 'Trang trắng'
    assert client.get(TICKETS).json() == []


@pytest.mark.parametrize('body', [{}, {'subject': 'A'}, {'subject': ' ', 'description': 'B'}, {'subject': 'A', 'description': ' '},
    {'subject': 'A' * 151, 'description': 'B'}, {'subject': 'A', 'description': 'B' * 4001},
    {'subject': 'A', 'description': 'B', 'requester_user_id': 'forged'}, {'subject': 'A', 'description': 'B', 'status': 'RESOLVED'}])
def test_invalid_report_stores_nothing(client, repo, body):
    login(client)
    assert client.post(TICKETS, json=body).status_code == 422
    repo._insert.assert_not_called()


def test_support_requires_a_session(client):
    url = f'{TICKETS}/{uuid4()}'
    for method, path in [('GET', TICKETS), ('POST', TICKETS), ('GET', url), ('POST', url + '/messages'), ('POST', url + '/close'),
                         ('GET', QUEUE), ('GET', ASSIGN), ('PUT', url + '/assignee')]:
        assert client.request(method, path).status_code == 401, path


@pytest.mark.parametrize('name, queue, assign', [('mai', 403, 403), ('an', 403, 403), ('khoa', 200, 403), ('ha', 403, 200)])
def test_queue_and_assignment_follow_the_role(client, repo, name, queue, assign):
    login(client, name, PASSWORDS[name])
    assert client.get(QUEUE).status_code == queue
    assert client.get(ASSIGN).status_code == assign
    if assign == 403:
        assert client.put(f'{TICKETS}/{uuid4()}/assignee', json={'staff_id': str(uuid4())}).status_code == 403
    repo._insert.assert_not_called()
    repo._one.assert_not_called()


def test_former_assignee_without_the_queue_permission_cannot_read(repo):
    repo._one.return_value = ticket(assigned_support_user_id=repo.owner)
    with pytest.raises(PermissionError):
        service.SupportService(repo).detail(uuid4())
    repo.permissions = frozenset({'operations.queue'})
    assert service.SupportService(repo).detail(uuid4())['role'] == 'STAFF'


@pytest.mark.parametrize('body', [{'text': 'A', 'status': 'CLOSED'}, {'text': 'A', 'status': 'OPEN'}, {'text': ' '}, {}])
def test_invalid_reply_stores_nothing(client, repo, body):
    login(client)
    assert client.post(f'{TICKETS}/{uuid4()}/messages', json=body).status_code == 422
    repo._insert.assert_not_called()


def test_requester_cannot_choose_a_status(repo):
    repo._one.return_value = ticket(requester_user_id=repo.owner)
    with pytest.raises(DomainConflict, match='Only support'):
        service.SupportService(repo).reply(uuid4(), 'Synthetic', 'RESOLVED')
    repo._insert.assert_not_called()


def test_directory_lists_only_accounts_that_hold_the_role_now(client):
    [(staff, name)] = active_role_accounts('technical_support')
    assert account_names([staff]) == {str(staff): name} and account_names([]) == {}
    assert active_role_accounts('technical_support', staff) == [(staff, name)]
    assert active_role_accounts('technical_support', uuid4()) == []
    with transaction() as db:
        db.get(User, staff).account_status = 'locked'
    assert active_role_accounts('technical_support') == []
    with transaction() as db:
        db.get(User, staff).account_status = 'active'
        db.scalars(select(UserRole).where(UserRole.user_id == staff)).one().revoked_at = datetime.now(timezone.utc)
    assert active_role_accounts('technical_support') == []


STAFF_ID = uuid4()


@pytest.mark.parametrize('by_staff,before,status,after', [
    (True, 'OPEN', None, 'IN_PROGRESS'), (True, 'IN_PROGRESS', 'RESOLVED', 'RESOLVED'), (False, 'OPEN', None, 'OPEN'),
    (False, 'AWAITING_USER', None, 'IN_PROGRESS'), (False, 'RESOLVED', None, 'IN_PROGRESS')])
def test_a_reply_moves_the_ticket_to_the_right_status(repo, by_staff, before, status, after):
    repo.permissions = frozenset({'operations.queue'})
    repo._one.return_value = ticket(status=before, **{'assigned_support_user_id' if by_staff else 'requester_user_id': repo.owner})
    service.SupportService(repo).reply('t', 'Synthetic', status)
    assert repo._insert.call_args.kwargs == {'ticket_id': 't', 'author_user_id': repo.owner, 'content': 'Synthetic'}
    assert [c.args[1] for c in repo._one.call_args_list if c.args[0].startswith('UPDATE')] == [(after, 't')]


@pytest.mark.parametrize('before,status,message', [('CLOSED', None, 'Closed ticket'), ('OPEN', 'CLOSED', 'cannot set')])
def test_a_refused_staff_reply_stores_nothing(repo, before, status, message):
    repo.permissions = frozenset({'operations.queue'})
    repo._one.return_value = ticket(status=before, assigned_support_user_id=repo.owner)
    with pytest.raises(DomainConflict, match=message):
        service.SupportService(repo).reply('t', 'Synthetic', status)
    repo._insert.assert_not_called()


@pytest.mark.parametrize('before,writes', [('RESOLVED', 1), ('CLOSED', 0)])
def test_the_requester_closes_a_ticket_once(repo, before, writes):
    repo._one.return_value = ticket(status=before, requester_user_id=repo.owner)
    assert service.SupportService(repo).close('t')['role'] == 'REQUESTER'
    assert sum(c.args[0].startswith('UPDATE') for c in repo._one.call_args_list) == writes


def test_support_cannot_close_a_ticket(repo):
    repo.permissions = frozenset({'operations.queue'})
    repo._one.return_value = ticket(assigned_support_user_id=repo.owner)
    with pytest.raises(PermissionError, match='Only the requester'):
        service.SupportService(repo).close('t')


@pytest.fixture
def staffed(repo, monkeypatch):
    monkeypatch.setattr(service, 'active_role_accounts', lambda role, user_id=None: [(STAFF_ID, 'Synthetic staff')])
    repo._all.return_value = [{'id': STAFF_ID}]
    return repo


@pytest.mark.parametrize('assigned,writes', [(None, 1), (STAFF_ID, 0)])
def test_assignment_is_saved_only_when_it_changes(staffed, assigned, writes):
    staffed._one.side_effect = [ticket(assigned_support_user_id=assigned), ticket(assigned_support_user_id=STAFF_ID)]
    assert service.SupportService(staffed).assign('t', STAFF_ID)['assignee_id'] == STAFF_ID
    assert staffed._one.call_count == 1 + writes


@pytest.mark.parametrize('row,error,message', [
    (None, PermissionError, 'denied'), (ticket(status='CLOSED'), DomainConflict, 'Closed'),
    (ticket(requester_user_id=STAFF_ID), DomainConflict, 'other than the requester')])
def test_an_impossible_assignment_changes_nothing(staffed, row, error, message):
    staffed._one.return_value = row
    with pytest.raises(error, match=message):
        service.SupportService(staffed).assign('t', STAFF_ID)
    staffed._one.assert_called_once()


def test_only_an_active_linked_support_member_can_be_assigned(staffed):
    staffed._all.return_value = []
    with pytest.raises(DomainConflict, match='active support member'):
        service.SupportService(staffed).assign('t', STAFF_ID)
    staffed._one.assert_not_called()
