"""UC-20 personal account and UC-15 account administration against a real, isolated Auth database."""
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from apps.backend.api.app import app
from shared.auth import accounts
from shared.auth.db import transaction
from shared.auth.models import AuditEvent, User
from tests.backend.test_rbac import admin, client, grant, login

OLD, NEW = 'Mai-patient-2026', 'Synthetic-2027'
ORIGIN = {'origin': 'http://127.0.0.1:5173'}


def change(client, current=OLD, new=NEW):
    return client.post('/api/auth/password', json={'currentPassword': current, 'newPassword': new})


def account_id(client, name):
    return next(row['id'] for row in client.get('/api/admin/accounts').json()['accounts'] if row['email'].startswith(name + '.'))


def actions():
    with transaction() as db:
        return [(event.action_code, event.success) for event in db.scalars(select(AuditEvent).order_by(AuditEvent.event_id))]


def new_account(client, **changes):
    return client.post('/api/admin/accounts', json={'email': 'Moi.Nguyen@example.com', 'fullName': ' Nguyễn Mới ', 'roleCode': 'hcp', **changes})


def test_owner_updates_the_display_name_only(client):
    before = login(client).json()
    response = client.patch('/api/auth/me', json={'fullName': '  Trần Mai  '})
    assert response.status_code == 200 and response.json()['account'] == {**before['account'], 'fullName': 'Trần Mai'}
    assert client.get('/api/auth/me').json()['roles'] == before['roles']
    for body in [{}, {'fullName': ' '}, {'fullName': 'A' * 201}, {'fullName': 'A\nB'}, {'fullName': 'A', 'email': 'other@example.com'},
                 {'fullName': 'A', 'roles': ['admin']}]:
        assert client.patch('/api/auth/me', json=body).status_code == 422, body
    assert actions().count(('account.updated', True)) == 1


def test_password_change_ends_the_other_sessions(client):
    login(client)
    old_token = client.cookies.get('msa_session')
    with TestClient(app, headers=ORIGIN) as other:
        login(other)
        assert change(client).status_code == 200
        assert client.cookies.get('msa_session') != old_token
        assert client.get('/api/auth/me').status_code == 200
        assert other.get('/api/auth/me').status_code == 401
        other.cookies.set('msa_session', old_token)
        assert other.get('/api/auth/me').status_code == 401
        assert login(other).status_code == 401
        assert login(other, password=NEW).status_code == 200


@pytest.mark.parametrize('current, new, code', [('wrong', NEW, 'WRONG_PASSWORD'), (OLD, OLD, 'WEAK_PASSWORD'), (OLD, 'Short-2026', None),
    (OLD, 'Short-202', 'WEAK_PASSWORD'), (OLD, 'only-letters-here', 'WEAK_PASSWORD'), (OLD, '1234567890', 'WEAK_PASSWORD'),
    (OLD, 'mai.demo-2026', 'WEAK_PASSWORD'), (OLD, 'a1' * 64, None), (OLD, 'a1' * 64 + 'b', 'WEAK_PASSWORD')])
def test_password_rules(client, current, new, code):
    login(client)
    response = change(client, current, new)
    if code is None:
        assert response.status_code == 200, response.text
        return
    assert response.status_code == 422 and response.json()['error']['code'] == code
    assert client.get('/api/auth/me').status_code == 200, 'a refused change keeps the session'
    assert login(client).status_code == 200, 'and the old password'
    assert (('account.password_denied', False) in actions()) == (code == 'WRONG_PASSWORD')


def test_guessing_the_current_password_is_limited(client, monkeypatch):
    monkeypatch.setenv('AUTH_LOGIN_ACCOUNT_LIMIT', '3')
    login(client)
    assert [change(client, 'wrong').status_code for _ in range(3)] == [422, 422, 429]


def test_admin_creates_an_account_that_can_sign_in(client):
    admin(client)
    response = new_account(client)
    assert response.status_code == 201, response.text
    created = response.json()
    row = next(row for row in created['accounts'] if row['id'] == created['id'])
    assert (row['email'], row['fullName'], row['roles'], row['accountStatus']) == ('moi.nguyen@example.com', 'Nguyễn Mới', ['hcp'], 'active')
    assert new_account(client, email='MOI.nguyen@example.com').json()['error']['code'] == 'EMAIL_TAKEN'
    with transaction() as db:
        assert created['temporaryPassword'] not in db.get(User, created['id']).password_hash
    with TestClient(app, headers=ORIGIN) as other:
        signed_in = other.post('/api/auth/login', json={'email': 'moi.nguyen@example.com', 'password': created['temporaryPassword']})
        assert signed_in.status_code == 200 and signed_in.json()['activeContext'] == 'hcp'


@pytest.mark.parametrize('changes', [{'email': 'no-at'}, {'email': 'a b@example.com'}, {'fullName': ' '}, {'roleCode': 'owner'},
                                     {'password': 'chosen-by-client-1'}])
def test_invalid_account_is_not_created(client, changes):
    admin(client)
    count = len(client.get('/api/admin/accounts').json()['accounts'])
    assert new_account(client, **changes).status_code == 422
    assert len(client.get('/api/admin/accounts').json()['accounts']) == count


def test_no_account_is_left_when_core_is_unavailable(client, monkeypatch):
    admin(client)

    def refuse(*args, **kwargs):
        raise psycopg.OperationalError('synthetic')
    monkeypatch.setattr(accounts, 'core_database_dsn', lambda: 'synthetic')
    monkeypatch.setattr(accounts.psycopg, 'connect', refuse)
    response = new_account(client)
    assert response.status_code == 503 and 'synthetic' not in response.text
    assert all(row['email'] != 'moi.nguyen@example.com' for row in client.get('/api/admin/accounts').json()['accounts'])


def test_lock_ends_sessions_and_unlock_restores_sign_in(client):
    admin(client)
    url = f"/api/admin/accounts/{account_id(client, 'mai')}/lock"
    with TestClient(app, headers=ORIGIN) as other:
        login(other)
        for _ in range(2):
            rows = client.put(url, json={'locked': True}).json()['accounts']
            assert next(row for row in rows if row['email'].startswith('mai.'))['accountStatus'] == 'locked'
        assert other.get('/api/auth/me').status_code == 401
        assert login(other).status_code == 403
        assert client.put(url, json={'locked': False}).status_code == 200
        assert login(other).status_code == 200
    assert actions().count(('account.locked', True)) == actions().count(('account.unlocked', True)) == 1


def test_an_administrator_always_remains(client):
    admin(client)
    own, support = account_id(client, 'ha'), account_id(client, 'khoa')
    assert client.put(f'/api/admin/accounts/{own}/lock', json={'locked': True}).json()['error']['code'] == 'OWN_ACCOUNT'
    assert client.post(f'/api/admin/accounts/{own}/reset-password').json()['error']['code'] == 'OWN_ACCOUNT'
    # The second administrator is temporary, so the permanent one cannot be locked.
    assert grant(client, support, 'admin', expiresAt='2099-01-01T00:00:00Z').status_code == 200
    with TestClient(app, headers=ORIGIN) as other:
        login(other, 'khoa', 'Khoa-support-2026')
        assert other.post('/api/auth/switch-context', json={'context': 'admin'}).status_code == 200
        response = other.put(f'/api/admin/accounts/{own}/lock', json={'locked': True})
        assert response.status_code == 409 and response.json()['error']['code'] == 'LAST_ADMIN'
    assert client.put(f'/api/admin/accounts/{support}/lock', json={'locked': True}).status_code == 200


def test_reset_password_replaces_the_forgotten_one(client):
    admin(client)
    with TestClient(app, headers=ORIGIN) as other:
        login(other)
        password = client.post(f"/api/admin/accounts/{account_id(client, 'mai')}/reset-password").json()['temporaryPassword']
        assert other.get('/api/auth/me').status_code == 401
        assert login(other).status_code == 401
        assert login(other, password=password).status_code == 200
    assert client.post(f'/api/admin/accounts/{uuid4()}/reset-password').status_code == 404


@pytest.mark.parametrize('name, password, staff', [(None, None, 401), ('mai', OLD, 403), ('an', 'An-hcp-2026', 403),
                                                  ('khoa', 'Khoa-support-2026', 200)])
def test_only_administrators_manage_accounts(client, name, password, staff):
    if name:
        login(client, name, password)
    expected = 403 if name else 401
    target = f'/api/admin/accounts/{uuid4()}'
    assert new_account(client).status_code == expected
    assert client.put(target + '/lock', json={'locked': True}).status_code == expected
    assert client.post(target + '/reset-password').status_code == expected
    assert client.get('/api/admin/staff').status_code == staff
    if not name:
        assert client.patch('/api/auth/me', json={'fullName': 'A'}).status_code == 401
        assert change(client).status_code == 401


def test_staff_directory_has_no_patients_or_grants(client):
    login(client, 'khoa', 'Khoa-support-2026')
    rows = client.get('/api/admin/staff').json()
    assert rows and all(set(row) == {'id', 'fullName', 'email', 'accountStatus', 'roles'} for row in rows)
    assert not any(row['email'].startswith('mai.') for row in rows) and all('patient' not in row['roles'] for row in rows)


def test_temporary_passwords_follow_the_rules():
    values = {accounts.temporary_password() for _ in range(200)}
    assert len(values) == 200 and all(accounts.password_problem(value, 'zz-unused@example.com') is None for value in values)
