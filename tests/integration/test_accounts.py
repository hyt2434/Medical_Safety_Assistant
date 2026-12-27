"""UC-15/UC-20 accounts on the unified PostgreSQL database, through the API as the restricted role.

Set MODULE2_TEST_DSN (administrator, marked test database) and MODULE2_APP_TEST_DSN (restricted role).
"""
import hashlib
import os
from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg
from psycopg.conninfo import conninfo_to_dict
import pytest
from sqlalchemy.engine import URL

from apps.backend.api.app import app
from shared.auth.db import reset_connection
from shared.auth.passwords import hash_password

ORIGIN = {'origin': 'http://127.0.0.1:5173'}
PASSWORD = 'Synthetic-2026'


@pytest.fixture
def admins(monkeypatch):
    dsn, app_dsn = os.environ.get('MODULE2_TEST_DSN'), os.environ.get('MODULE2_APP_TEST_DSN')
    if not dsn or not app_dsn:
        pytest.skip('MODULE2_TEST_DSN and MODULE2_APP_TEST_DSN are required')
    options = conninfo_to_dict(app_dsn)
    assert options['host'] in ('127.0.0.1', 'localhost', '::1') and options['dbname'].startswith('msa_core_test_v4')
    monkeypatch.setenv('AUTH_DATABASE_URL', URL.create('postgresql+psycopg', username=options['user'], password=options['password'],
        host=options['host'], port=int(options.get('port', 5432)), database=options['dbname']).render_as_string(hide_password=False))
    monkeypatch.setenv('AUTH_SEED_DEMO', '0')
    monkeypatch.setenv('AUTH_ALLOWED_ORIGINS', ORIGIN['origin'])
    monkeypatch.setenv('CORE_DB_DSN', app_dsn)
    reset_connection()
    domain, peer = f'{uuid4().hex}.example.com', 'synthetic-' + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as db:
        for name in ('first', 'second'):
            with db.transaction():
                uid = db.execute("INSERT INTO public.users(user_id,email,password_hash,full_name,account_status) VALUES (%s,%s,%s,'Synthetic','active') RETURNING user_id",
                                 (uuid4(), f'{name}@{domain}', hash_password(PASSWORD))).fetchone()[0]
                db.execute("INSERT INTO public.user_roles(grant_id,user_id,role_id,granted_at) SELECT %s,%s,role_id,now() FROM public.roles WHERE role_code='admin'",
                           (uuid4(), uid))
        clients = []

        def sign_in(name, password=PASSWORD):
            client = TestClient(app, headers=ORIGIN, client=(peer, 50000))
            clients.append(client)
            return client, client.post('/api/auth/login', json={'email': f'{name}@{domain}', 'password': password})
        try:
            yield db, domain, sign_in
        finally:
            for client in clients:
                client.close()
            reset_connection()
            ids = [row[0] for row in db.execute('SELECT user_id FROM public.users WHERE email LIKE %s', ('%@' + domain,))]
            names = [row[0] for row in db.execute('SELECT email FROM public.users WHERE user_id=ANY(%s)', (ids,))]
            keys = [hashlib.sha256(value.encode()).hexdigest() for value in ['account:' + name for name in names] + ['peer:' + peer]]
            with db.transaction():
                db.execute("SET LOCAL session_replication_role='replica'")
                db.execute('DELETE FROM public.audit_events WHERE actor_user_id=ANY(%s) OR target_id=ANY(%s)', (ids, [str(value) for value in ids]))
                db.execute('DELETE FROM public.login_throttles WHERE key_hash=ANY(%s)', (keys,))
                for table in ('public.auth_sessions', 'public.user_roles', 'public.users'):
                    db.execute(f'DELETE FROM {table} WHERE user_id=ANY(%s)', (ids,))
                db.execute('DELETE FROM identity.users WHERE id=ANY(%s)', (ids,))


def test_created_account_owns_its_core_data_and_changes_its_password(admins):
    db, domain, sign_in = admins
    admin, response = sign_in('first')
    assert response.status_code == 200, response.text
    created = admin.post('/api/admin/accounts', json={'email': 'new@' + domain, 'fullName': 'Synthetic patient', 'roleCode': 'patient'})
    assert created.status_code == 201, created.text
    created = created.json()
    assert db.execute('SELECT count(*) FROM identity.users WHERE id=%s', (created['id'],)).fetchone()[0] == 1
    patient, response = sign_in('new', created['temporaryPassword'])
    assert response.status_code == 200
    assert patient.get('/api/v1/support/tickets').json() == [], 'the Core database accepts the new account'
    other, _ = sign_in('new', created['temporaryPassword'])
    changed = patient.post('/api/auth/password', json={'currentPassword': created['temporaryPassword'], 'newPassword': 'Changed-2027'})
    assert changed.status_code == 200, changed.text
    assert patient.get('/api/auth/me').status_code == 200 and other.get('/api/auth/me').status_code == 401
    assert patient.patch('/api/auth/me', json={'fullName': 'Đổi Tên'}).json()['account']['fullName'] == 'Đổi Tên'


def test_a_locked_administrator_loses_access_at_once(admins):
    db, domain, sign_in = admins
    (first, _), (second, _) = sign_in('first'), sign_in('second')
    ids = {row['email'].split('@')[0]: row['id'] for row in first.get('/api/admin/accounts').json()['accounts'] if row['email'].endswith(domain)}
    assert first.put(f"/api/admin/accounts/{ids['second']}/lock", json={'locked': True}).status_code == 200
    assert second.put(f"/api/admin/accounts/{ids['first']}/lock", json={'locked': True}).status_code == 401
    assert first.put(f"/api/admin/accounts/{ids['first']}/lock", json={'locked': True}).status_code == 409
    assert sign_in('second')[1].status_code == 403
    assert db.execute('SELECT account_status FROM public.users WHERE user_id=%s', (ids['first'],)).fetchone()[0] == 'active'
