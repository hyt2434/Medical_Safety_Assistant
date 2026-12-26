"""Development .env database settings can never reach backend tests (see conftest)."""
import os
import socket

import psycopg
import pytest
from dotenv import load_dotenv

import shared.auth.db as auth_db
from shared.auth import settings

DEV_AUTH = 'postgresql+psycopg://someone@127.0.0.1:55432/msa_auth_dev'
DEV_CORE = 'host=127.0.0.1 port=55432 dbname=msa_core_dev user=msa_core_app'


def test_dotenv_reload_cannot_override_test_database(tmp_path):
    env = tmp_path / '.env'
    env.write_text(f"AUTH_DATABASE_URL='{DEV_AUTH}'\nCORE_DB_DSN='{DEV_CORE}'\n", encoding='utf-8')
    load_dotenv(env, override=False)  # Exactly how shared.auth.settings loads apps/backend/.env.
    url = auth_db.database_url()
    assert url.startswith('sqlite:///') and url.endswith('auth.sqlite')
    assert os.environ['AUTH_DB_PATH'].startswith(str(tmp_path.parent))
    assert settings.core_database_dsn() in ('', None)


def test_development_auth_database_is_refused_before_any_engine(monkeypatch):
    monkeypatch.setenv('AUTH_DATABASE_URL', DEV_AUTH)
    auth_db.reset_connection()
    with pytest.raises(RuntimeError, match='non-test Auth database'):
        auth_db.engine()


def test_development_core_database_is_refused_without_a_network_attempt(monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError('guard must refuse before opening a socket')
    monkeypatch.setattr(socket, 'create_connection', no_network)
    monkeypatch.setattr(socket.socket, 'connect', no_network)
    with pytest.raises(psycopg.OperationalError, match='non-test Core database'):
        psycopg.connect(DEV_CORE)


@pytest.mark.parametrize('dsn', ['host=10.0.0.5 dbname=msa_core_test_v4nlpchecks',
                                 'host=127.0.0.1 dbname=msa_core_test_v4',
                                 'host=127.0.0.1 dbname=msa_core_dev'])
def test_only_loopback_reserved_test_names_pass_the_guard(dsn):
    with pytest.raises(psycopg.OperationalError):
        psycopg.connect(dsn)


def test_backend_auth_api_uses_the_isolated_sqlite_store():
    from fastapi.testclient import TestClient
    from apps.backend.api.app import app
    client = TestClient(app, headers={'origin': 'http://127.0.0.1:5173'})
    login = client.post('/api/auth/login', json={'email': 'mai.demo@example.com', 'password': 'Mai-patient-2026'})
    assert login.status_code == 200
    assert auth_db.engine().dialect.name == 'sqlite'
    assert auth_db.engine().url.database.endswith('auth.sqlite')
