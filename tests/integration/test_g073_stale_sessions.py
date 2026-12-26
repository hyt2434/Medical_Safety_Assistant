"""G7.3: db-init's stale-session cleanup ends only sessions left by an interrupted initializer.

Needs SYSTEM_TEST_DSN: a loopback superuser connection to a dedicated isolated test database
(marked by db/manage.py). Temporary roles are created with random names and dropped afterwards.
"""
import importlib.util
import os
from pathlib import Path
import secrets
import sys

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
import pytest

ROOT = Path(__file__).resolve().parents[2]
DSN = os.environ.get('SYSTEM_TEST_DSN')
pytestmark = [pytest.mark.skipif(not DSN, reason='SYSTEM_TEST_DSN identifies a dedicated isolated test DB'),
              pytest.mark.skipif(not (ROOT / 'deploy/db_init.py').is_file(), reason='deploy/ absent (image run)')]


def _db_init():
    spec = importlib.util.spec_from_file_location('g073_db_init_stale', ROOT / 'deploy/db_init.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _alive(connection):
    try:
        connection.execute('SELECT 1').fetchone()
        return True
    except psycopg.Error:
        return False


def test_only_interrupted_initializer_sessions_are_terminated():
    from db.manage import TEST_MARKER
    db_init = _db_init()
    su = psycopg.connect(DSN, autocommit=True)
    assert su.info.host in ('127.0.0.1', 'localhost', '::1')
    assert su.execute("SELECT shobj_description(oid,'pg_database') FROM pg_database WHERE datname=current_database()").fetchone()[0] == TEST_MARKER
    assert su.execute('SELECT rolsuper FROM pg_roles WHERE rolname=current_user').fetchone()[0]
    suffix = secrets.token_hex(4)
    owner, app, password = f'g073_owner_{suffix}', f'g073_app_{suffix}', secrets.token_urlsafe(24)
    base = conninfo_to_dict(DSN)
    base.pop('password', None)

    def login(user, name, dbname=None):
        return psycopg.connect(make_conninfo(**{**base, 'user': user, 'password': password, 'application_name': name,
                                                **({'dbname': dbname} if dbname else {})}), autocommit=True)
    for role in (owner, app):
        su.execute(sql.SQL('CREATE ROLE {} LOGIN NOSUPERUSER PASSWORD {}').format(
            sql.Identifier(role), sql.Literal(db_init.scram_verifier(password))))
    sessions = []
    try:
        su.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO {}, {}').format(sql.Identifier(su.info.dbname), sql.Identifier(owner), sql.Identifier(app)))
        stale_owner = login(owner, 'msa-db-init')
        stale_owner.execute('BEGIN')
        stale_owner.execute('SELECT pg_advisory_xact_lock(204004)')  # A dead run's migration lock.
        stale_backup = login(app, 'msa-db-init-backup')
        keep = {
            'backend_runtime_session': login(app, ''),
            'prefix_lookalike': login(app, 'msa-db-init-other'),
            'owner_psql': login(owner, 'psql'),
            'other_database': login(owner, 'msa-db-init', 'postgres'),
            'waiting_superuser_initializer': psycopg.connect(make_conninfo(DSN, application_name='msa-db-init'), autocommit=True),
        }
        sessions = [stale_owner, stale_backup, *keep.values()]
        config = type('Config', (), {'owner': owner, 'app': app})()
        assert db_init.terminate_stale_sessions(su, config) == 2
        assert not _alive(stale_owner) and not _alive(stale_backup)
        assert {name: _alive(c) for name, c in keep.items()} == dict.fromkeys(keep, True)
        assert su.execute("SELECT count(*) FROM pg_locks WHERE locktype='advisory' AND objid=204004").fetchone()[0] == 0
        assert db_init.terminate_stale_sessions(su, config) == 0
    finally:
        for connection in sessions:
            connection.close()
        su.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename IN (%s,%s)", (owner, app))
        for role in (owner, app):
            su.execute(sql.SQL('DROP OWNED BY {}').format(sql.Identifier(role)))
            su.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(role)))
        su.close()
