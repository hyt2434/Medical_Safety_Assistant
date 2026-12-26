"""Backend tests use the canonical repository src/ package tree.

Database isolation: shared.auth.settings loads apps/backend/.env (override=False), whose
AUTH_DATABASE_URL/CORE_DB_DSN name the development databases. Those values must never reach a
test. Every test starts with them neutralised (SQLite under its own AUTH_DB_PATH, no Core DSN),
and engines/connections are refused unless they target SQLite or a loopback database whose name
is reserved for isolated tests. A test that needs PostgreSQL sets its own dedicated *_TEST_* URL.
"""
import os
import re

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict
from sqlalchemy.engine import make_url

import shared.auth.db as auth_db

LOOPBACK = {'127.0.0.1', '::1', 'localhost'}
TEST_AUTH_DB = re.compile(r'msa_auth_test_[a-z0-9_]+')
TEST_CORE_DB = re.compile(r'msa_core_test_v4[a-z0-9]*checks')
# Unit tests that only exercise connection failure use deliberately unresolvable DSNs.
NEVER_REACHABLE = {'unit-test-unprovisioned-core'}
DEV_DATABASE_KEYS = ('AUTH_DATABASE_URL', 'CORE_DB_DSN', 'DATABASE_URL', 'DB_HOST', 'DB_PORT', 'DB_NAME',
                     'DB_USER', 'DB_PASSWORD', 'DB_APP_USER', 'DB_APP_PASSWORD', 'DATABASE_MODE')


def isolated_auth_url(url):
    if str(url).startswith('sqlite'):
        return True
    parsed = make_url(str(url))
    return parsed.host in LOOPBACK and bool(TEST_AUTH_DB.fullmatch(parsed.database or '')
                                            or TEST_CORE_DB.fullmatch(parsed.database or ''))


def isolated_core_dsn(dsn, **params):
    if dsn in NEVER_REACHABLE:
        return True
    try:
        options = conninfo_to_dict(dsn or '')
    except psycopg.ProgrammingError:
        return False
    # SQLAlchemy and callers may pass host/dbname as keywords instead of a conninfo string.
    options.update({k: str(v) for k, v in params.items() if k in ('host', 'hostaddr', 'dbname') and v is not None})
    return options.get('host') in LOOPBACK and bool(TEST_CORE_DB.fullmatch(options.get('dbname', ''))
                                                    or TEST_AUTH_DB.fullmatch(options.get('dbname', '')))


@pytest.fixture(autouse=True)
def isolated_databases(monkeypatch, tmp_path):
    for key in DEV_DATABASE_KEYS:
        monkeypatch.delenv(key, raising=False)
    # Present-but-empty: load_dotenv(override=False) can no longer inject the development URL/DSN.
    monkeypatch.setenv('AUTH_DATABASE_URL', '')
    monkeypatch.setenv('CORE_DB_DSN', '')
    monkeypatch.setenv('AUTH_DB_PATH', str(tmp_path / 'auth.sqlite'))
    real_create_engine, real_connect = auth_db.create_engine, psycopg.connect

    def guarded_engine(url, *args, **kwargs):
        if not isolated_auth_url(url):
            raise RuntimeError('Refusing a non-test Auth database in backend tests: ' + make_url(str(url)).render_as_string(hide_password=True))
        return real_create_engine(url, *args, **kwargs)

    def guarded_connect(conninfo='', *args, **kwargs):
        if not isolated_core_dsn(conninfo, **kwargs):
            # Same error class as an unreachable server: routes answer 503, tests never touch the DB.
            raise psycopg.OperationalError('Refusing a non-test Core database in backend tests')
        return real_connect(conninfo, *args, **kwargs)

    monkeypatch.setattr(auth_db, 'create_engine', guarded_engine)
    monkeypatch.setattr(psycopg, 'connect', guarded_connect)
    auth_db.reset_connection()
    yield
    auth_db.reset_connection()


@pytest.fixture(autouse=True)
def explicit_test_identity_configuration(monkeypatch, isolated_databases):
    monkeypatch.setenv('AUTH_SEED_DEMO', '1')
    monkeypatch.setenv('AUTH_ENV', 'test')
