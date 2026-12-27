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
