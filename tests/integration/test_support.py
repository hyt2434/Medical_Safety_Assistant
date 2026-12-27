"""UC-16/UC-17 support tickets on real PostgreSQL through the API; see test_schedule_proposals.py for the setup."""
import os
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from apps.backend.api import deps
from apps.backend.api.app import app
from support import service
from tests.db_cleanup import isolated_core_owner
from tests.integration.test_module2_core import postgres_repo

TICKETS, QUEUE, ASSIGN = '/api/v1/support/tickets', '/api/v1/support/queue', '/api/v1/support/assignments'
ROLES = {'patient': ['patient.workspace'], 'staff': ['operations.queue'], 'other': ['operations.queue'], 'admin': ['operations.assign']}


@pytest.fixture
def desk(postgres_repo, monkeypatch):
    db, actor = postgres_repo.db, {}

    def session(msa_session=None):
        return {'account': {'id': str(actor['id'])}, 'contextPermissions': actor['permissions']}
    with isolated_core_owner(db) as staff, isolated_core_owner(db) as other, isolated_core_owner(db) as admin:
        people = {'patient': postgres_repo.owner, 'staff': staff, 'other': other, 'admin': admin}
        app.dependency_overrides[deps.current_session] = session
        monkeypatch.setattr(deps, 'current_session', session)
        monkeypatch.setenv('AUTH_ALLOWED_ORIGINS', 'http://127.0.0.1:5173')
        monkeypatch.setenv('CORE_DB_DSN', os.environ.get('MODULE2_APP_TEST_DSN') or os.environ['MODULE2_TEST_DSN'])
        monkeypatch.setattr(service, 'account_names', lambda ids: {str(value): 'Synthetic name' for value in ids})
        monkeypatch.setattr(service, 'active_role_accounts', lambda role, uid=None: [
            (str(value), 'Synthetic staff') for value in (staff, other) if uid is None or str(uid) == str(value)])
        client = TestClient(app, headers={'origin': 'http://127.0.0.1:5173'})

        def call(who, method, url, expected=200, **body):
            actor.update(id=people[who], permissions=ROLES[who])
            response = client.request(method, url, **({'json': body} if body else {}))
            assert response.status_code == expected, response.text
            return response.json()
        try:
            yield SimpleNamespace(call=call, people=people)
        finally:
            app.dependency_overrides.clear()
            client.close()


def report(desk):
    return desk.call('patient', 'POST', TICKETS, 201, subject='Không mở được lịch', description='Trang lịch trắng')


def test_ticket_goes_from_report_to_assignment_reply_and_close(desk):
    ticket = report(desk)
    url = f"{TICKETS}/{ticket['id']}"
    assert ticket['status'] == 'OPEN' and ticket['assignee_id'] is None
    assert ticket['code'] == 'SUP-' + ticket['id'][:8].upper()
    # Before assignment no support member sees it.
    desk.call('staff', 'GET', url, 403)
    assert desk.call('staff', 'GET', QUEUE) == []

    listed = desk.call('admin', 'GET', ASSIGN)
    assert ticket['id'] in [row['id'] for row in listed['tickets']]
    assert {row['id'] for row in listed['staff']} == {str(desk.people['staff']), str(desk.people['other'])}
    assigned = desk.call('admin', 'PUT', url + '/assignee', staff_id=str(desk.people['staff']))
    assert assigned['assignee_id'] == str(desk.people['staff']) and assigned['status'] == 'OPEN'

    assert [row['id'] for row in desk.call('staff', 'GET', QUEUE)] == [ticket['id']]
    asked = desk.call('staff', 'POST', url + '/messages', 201, text='Bạn dùng trình duyệt nào?', status='AWAITING_USER')
    assert asked['role'] == 'STAFF' and asked['status'] == 'AWAITING_USER'
    answered = desk.call('patient', 'POST', url + '/messages', 201, text='Chrome')
    assert answered['role'] == 'REQUESTER' and answered['status'] == 'IN_PROGRESS'
    assert [(row['content'], row['mine']) for row in answered['messages']] == [
        ('Trang lịch trắng', True), ('Bạn dùng trình duyệt nào?', False), ('Chrome', True)]

    desk.call('staff', 'POST', url + '/messages', 201, text='Đã sửa', status='RESOLVED')
    assert desk.call('patient', 'POST', url + '/messages', 201, text='Vẫn lỗi')['status'] == 'IN_PROGRESS'
    desk.call('staff', 'POST', url + '/close', 403)
    assert desk.call('patient', 'POST', url + '/close')['status'] == 'CLOSED'
    assert desk.call('patient', 'POST', url + '/close')['status'] == 'CLOSED'
    desk.call('patient', 'POST', url + '/messages', 409, text='Mở lại')
    desk.call('admin', 'PUT', url + '/assignee', 409, staff_id=str(desk.people['other']))


def test_only_the_requester_and_the_current_assignee_read_the_conversation(desk):
    ticket = report(desk)
    url = f"{TICKETS}/{ticket['id']}"
    desk.call('admin', 'PUT', url + '/assignee', staff_id=str(desk.people['staff']))
    for who in ('other', 'admin'):
        desk.call(who, 'GET', url, 403)
        desk.call(who, 'POST', url + '/messages', 403, text='Synthetic')
        desk.call(who, 'POST', url + '/close', 403)
        assert desk.call(who, 'GET', TICKETS) == []
    # Handing the ticket over also hands over the access.
    desk.call('admin', 'PUT', url + '/assignee', staff_id=str(desk.people['other']))
    desk.call('staff', 'GET', url, 403)
    assert desk.call('staff', 'GET', QUEUE) == []
    assert desk.call('other', 'GET', url)['role'] == 'STAFF'


def test_assignment_needs_the_permission_and_an_active_support_member(desk):
    ticket = report(desk)
    url = f"{TICKETS}/{ticket['id']}/assignee"
    for who in ('patient', 'staff'):
        desk.call(who, 'PUT', url, 403, staff_id=str(desk.people['staff']))
        desk.call(who, 'GET', ASSIGN, 403)
    for person in (desk.people['admin'], uuid4()):
        desk.call('admin', 'PUT', url, 409, staff_id=str(person))
    desk.call('admin', 'PUT', f'{TICKETS}/{uuid4()}/assignee', 403, staff_id=str(desk.people['staff']))


def test_support_member_cannot_handle_a_ticket_they_reported(desk):
    ticket = desk.call('staff', 'POST', TICKETS, 201, subject='Synthetic', description='Synthetic')
    url = f"{TICKETS}/{ticket['id']}"
    desk.call('admin', 'PUT', url + '/assignee', 409, staff_id=str(desk.people['staff']))
    desk.call('admin', 'PUT', url + '/assignee', staff_id=str(desk.people['other']))
    desk.call('staff', 'POST', url + '/messages', 409, text='Synthetic', status='RESOLVED')
