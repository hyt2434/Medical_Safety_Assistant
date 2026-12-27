"""Run the tests that need PostgreSQL (tests/integration and db/tests) with coverage (PA5 c.3).

    python scripts/test_database.py [pytest arguments]

Most of the persistence code is SQL, which the unit tests do not start. These tests run it on dedicated,
marked databases on this computer, made from the same reference database as the system tests
(scripts/system_server.py, which also explains where the server is configured). They use synthetic patients
and never DDInter content. Tests that need a language model, OCR or the research datasets skip with their reason.

Results: artifacts/test-results/database-*.xml, coverage in artifacts/coverage/backend-database/, and together with
the unit tests in artifacts/coverage/backend-combined/ when those ran before.
"""
import os
from pathlib import Path
import subprocess
import sys

import psycopg
from psycopg.conninfo import make_conninfo

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'artifacts/coverage/backend-database'
RESULTS = ROOT / 'artifacts/test-results'
APPLICATION = ('msa_core_test_v4dbapp1checks', 'msa_core_test_v4dbapp2checks')
SCHEMA, UPGRADE = 'msa_core_test_v4systemdbchecks', 'msa_core_test_v4systemupgradedbchecks'
SCHEMA_TESTS = ['db/tests/test_system_domains.py', 'tests/integration/test_nlp_v4.py',
                'tests/integration/test_nlp_mvp_v4.py', 'tests/integration/test_chat_retry_v4.py',
                'tests/integration/test_nlp_module2_flow_v4.py', 'tests/integration/test_g086_b1_v4.py',
                'tests/integration/test_g073_stale_sessions.py']


def prepare():
    """A copy of the reference database for each group, and an empty database for the upgrade test."""
    from db.manage import prepare_test
    from shared.auth.db import initialize, reset_connection
    from system_server import BASE, admin_dsn, auth_url, build_base, copy_base, runtime_role
    admin = admin_dsn()
    dsn = {name: make_conninfo(admin, dbname=name) for name in (*APPLICATION, SCHEMA, UPGRADE)}
    with psycopg.connect(admin, dbname='postgres', autocommit=True) as db:
        db.execute("SELECT pg_advisory_lock(hashtext('msa-system-tests'))")  # As in system_server.py.
        build = build_base(make_conninfo(admin, dbname=BASE))
        for name in (*APPLICATION, SCHEMA):
            copy_base(admin, name)
    prepare_test(dsn[UPGRADE], explicit=True)
    environments = {'schema': {'SYSTEM_TEST_DSN': dsn[SCHEMA], 'SYSTEM_UPGRADE_TEST_DSN': dsn[UPGRADE], 'NLP_TEST_DSN': dsn[SCHEMA]}}
    for number, name in enumerate(APPLICATION, 1):
        os.environ['AUTH_DATABASE_URL'] = auth_url(dsn[name])
        reset_connection()
        initialize()  # The roles must exist before a test adds its accounts.
        reset_connection()
        environments[f'application-{number}'] = {
            'UNIFIED_POSTGRES_TEST_DSN': dsn[name], 'MODULE2_TEST_DSN': dsn[name], 'AUTH_SEED_DEMO': '1',
            'MODULE2_APP_TEST_DSN': runtime_role(dsn[name], f'msa_test_db{number}', build)}
    return environments


def main(arguments):
    os.chdir(ROOT)
    sys.path[:0] = [str(ROOT), str(ROOT / 'src'), str(ROOT / 'scripts')]
    environments = prepare()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    RESULTS.mkdir(parents=True, exist_ok=True)
    for old in OUTPUT.glob('.coverage*'):
        old.unlink()
    # The folders below tests/integration need the research datasets instead of a database.
    paths = [path.relative_to(ROOT).as_posix() for path in sorted((ROOT / 'tests/integration').glob('test_*.py'))]
    paths = [path for path in paths if path not in SCHEMA_TESTS]
    tests = {'schema': SCHEMA_TESTS} | {f'application-{number}': paths[number - 1::len(APPLICATION)]
                                        for number in range(1, len(APPLICATION) + 1)}
    # Separate databases, so the groups run at the same time.
    running = {}
    for name, extra in environments.items():
        env = {key: value for key, value in os.environ.items() if key not in ('CORE_DB_DSN', 'AUTH_DATABASE_URL', 'CORE_REFERENCE_BUILD')}
        env |= extra | {'PYTHONPATH': os.pathsep.join(['src', '.', 'db']), 'COVERAGE_FILE': str(OUTPUT / f'.coverage.{name}')}
        command = [sys.executable, '-X', 'utf8', '-m', 'pytest', '-q', '-rfE', '--tb=short', '-p', 'no:cacheprovider',
                   '--cov', '--cov-config=.coveragerc', '--cov-report=', f'--junitxml={RESULTS / f"database-{name}.xml"}',
                   *tests[name], *arguments]
        log = (RESULTS / f'database-{name}.log').open('w', encoding='utf-8')
        running[name] = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT), log
    failed = []
    for name, (process, log) in running.items():
        if process.wait():
            failed.append(name)
        log.close()
        print(f'== {name}\n' + (RESULTS / f'database-{name}.log').read_text(encoding='utf-8')[-6000:], flush=True)
    data = f'--data-file={OUTPUT / ".coverage"}'
    for step in (['combine', data, str(OUTPUT)], ['json', '-q', data, '-o', str(OUTPUT / 'coverage.json')],
                 ['html', '-q', data, '-d', str(OUTPUT / 'html')]):
        subprocess.run([sys.executable, '-m', 'coverage', *step], check=True)
    unit = ROOT / 'artifacts/coverage/backend/.coverage'
    if unit.is_file():  # The unit tests ran too (scripts/test-unit.ps1): lines reached by either of them.
        both = ROOT / 'artifacts/coverage/backend-combined'
        both.mkdir(exist_ok=True)
        data = f'--data-file={both / ".coverage"}'
        for step in (['combine', '--keep', data, str(unit), str(OUTPUT / '.coverage')], ['json', '-q', data, '-o', str(both / 'coverage.json')],
                     ['html', '-q', data, '-d', str(both / 'html')]):
            subprocess.run([sys.executable, '-m', 'coverage', *step], check=True)
    subprocess.run([sys.executable, '-X', 'utf8', 'scripts/coverage_summary.py'], check=True)
    if failed:
        raise SystemExit('Failed: ' + ', '.join(failed))


if __name__ == '__main__':
    main(sys.argv[1:])
