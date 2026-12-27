"""Run the API for the system tests on real PostgreSQL (PA5 c.2, apps/frontend/tests-system).

Playwright starts it (apps/frontend/playwright.system.config.ts):

    python scripts/system_server.py --port 8016 [--stop-file FILE]   # the stop file turns coverage on

Every run gets a fresh database, so scenarios never meet the data of an earlier run:
  1. msa_core_test_v4uibasechecks: all migrations and the reference catalog, built once and kept;
  2. msa_core_test_v4uirun<port>checks: a copy of it, replaced at every start.
The API signs in as a restricted role (row-level security applies) and creates the demo accounts.
The interaction data is the synthetic collection of tests/fixtures/ddinter.py, never DDInter content.
No language model is used: chat answers come from the rules and the medication catalog.

The server is read from SYSTEM_TEST_ADMIN_DSN (an administrator on this computer) or, without it, from
the DB_* settings in apps/backend/.env. Only databases carrying the test marker are ever dropped.
"""
import argparse
import os
from pathlib import Path
import runpy
import sys
import tempfile

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from sqlalchemy.engine import URL

ROOT = Path(__file__).resolve().parents[1]
BASE = 'msa_core_test_v4uibasechecks'
LOOPBACK = ('127.0.0.1', 'localhost', '::1')


def admin_dsn():
    dsn = os.environ.get('SYSTEM_TEST_ADMIN_DSN')
    if not dsn:
        from dotenv import dotenv_values
        saved = dotenv_values(ROOT / 'apps/backend/.env')
        if not saved.get('DB_HOST'):
            raise SystemExit('Set SYSTEM_TEST_ADMIN_DSN, or DB_HOST and DB_USER in apps/backend/.env')
        dsn = make_conninfo(host=saved['DB_HOST'], port=saved.get('DB_PORT') or 5432,
                            user=saved['DB_USER'], password=saved.get('DB_PASSWORD') or '')
    if conninfo_to_dict(dsn).get('host') not in LOOPBACK:
        raise SystemExit('System tests only use a PostgreSQL server on this computer')
    return dsn


def auth_url(dsn):
    options = conninfo_to_dict(dsn)
    return URL.create('postgresql+psycopg', username=options['user'], password=options.get('password'),
                      host=options['host'], port=int(options.get('port') or 5432),
                      database=options['dbname']).render_as_string(hide_password=False)


def build_base(dsn):
    """Create or update the reference database; a no-op when it is already current."""
    from db.manage import prepare_test
    from db.setup_system import install_core
    from shared.auth.db import migrate, reset_connection
    prepare_test(dsn, explicit=True)
    os.environ['AUTH_DATABASE_URL'] = auth_url(dsn)
    migrate()
    reset_connection()
    with psycopg.connect(dsn, autocommit=True) as db:
        return install_core(db, ROOT / 'data/datasets')['dataset_build']


def copy_base(admin, name):
    from db.manage import TEST_MARKER
    with psycopg.connect(admin, dbname='postgres', autocommit=True) as db:
        found = db.execute("SELECT shobj_description(oid,'pg_database') FROM pg_database WHERE datname=%s", (name,)).fetchone()
        if found and found[0] != TEST_MARKER:
            raise SystemExit(f'{name} exists and is not a test database')
        if found:
            db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
        db.execute(sql.SQL('CREATE DATABASE {} TEMPLATE {}').format(sql.Identifier(name), sql.Identifier(BASE)))
        db.execute(sql.SQL('COMMENT ON DATABASE {} IS {}').format(sql.Identifier(name), sql.Literal(TEST_MARKER)))


def runtime_role(dsn, name, build):
    from db.setup_system import install_runtime_role
    with psycopg.connect(dsn, autocommit=True) as db:
        if db.execute('SELECT 1 FROM pg_roles WHERE rolname=%s', (name,)).fetchone():  # Left by the previous run.
            db.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(name)))
        role, _ = install_runtime_role(db, dsn, build, name=name)
        return role.conninfo('app')


def interactions(folder):
    """The synthetic collection plus one pair whose names the catalog knows, so that UC-03 has a severe finding."""
    from module3_interactions.engine import HEADERS
    from tests.fixtures.ddinter import write_collection
    pair = ('DDInter393', 'Clarithromycin', 'DDInter1675', 'Simvastatin', 'Major')
    return write_collection(folder, [dict(zip(HEADERS, pair))]) / 'official.sqlite'


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--port', type=int, default=8016)
    parser.add_argument('--stop-file', type=Path)
    parser.add_argument('--check', action='store_true', help='only check that a PostgreSQL server is configured and reachable')
    args = parser.parse_args()
    if args.check:
        psycopg.connect(admin_dsn(), dbname='postgres', connect_timeout=5).close()
        return
    if args.stop_file:
        args.stop_file = args.stop_file.resolve()
    os.chdir(ROOT)
    sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
    admin = admin_dsn()
    name = f'msa_core_test_v4uirun{args.port}checks'
    with psycopg.connect(admin, dbname='postgres', autocommit=True) as db:
        # PostgreSQL copies a database only while nobody uses it: parallel runs take turns here.
        db.execute("SELECT pg_advisory_lock(hashtext('msa-system-tests'))")
        build = build_base(make_conninfo(admin, dbname=BASE))
        copy_base(admin, name)
    app = runtime_role(make_conninfo(admin, dbname=name), f'msa_test_ui{args.port}', build)
    print(f'System test database: {name}', flush=True)
    with tempfile.TemporaryDirectory(prefix='msa-ui-ddinter-') as folder:
        os.environ.update(AUTH_DATABASE_URL=auth_url(app), CORE_DB_DSN=app, CORE_REFERENCE_BUILD=build,
                          CORE_DATA_CONTEXT='SYNTHETIC_TEST', CORE_USER_BINDINGS='{}', AUTH_SEED_DEMO='1',
                          MSA_DDINTER_INDEX=str(interactions(folder)), NLP_WARMUP='0',
                          # No language model, also where Ollama is installed: the same answers on every computer.
                          NLP_OLLAMA_URL='http://127.0.0.1:9')
        if args.stop_file:
            sys.argv = ['coverage_server.py', '--port', str(args.port), '--stop-file', str(args.stop_file)]
            runpy.run_path(str(ROOT / 'scripts/coverage_server.py'), run_name='__main__')
        else:
            import uvicorn
            uvicorn.run('apps.backend.api.app:app', host='127.0.0.1', port=args.port)


if __name__ == '__main__':
    main()
