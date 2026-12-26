"""One-shot, idempotent database initializer for the Docker deployment (compose service db-init).

Order of work, all under one PostgreSQL advisory lock so two initializers never overlap:

1. Wait for PostgreSQL 18. Refuse any server or database that is not this deployment's own
   (container data directory, deployment marker, or a pristine database claimed on first run).
2. As the bootstrap superuser: create the owner/migration role (NOSUPERUSER, BYPASSRLS, owns the
   schema) and the runtime role (NOSUPERUSER, NOBYPASSRLS, owns nothing). Existing roles are
   verified, never altered; existing passwords are never reset.
3. Plan pending Auth (Alembic) and Core V4 migrations and the reference-data import. Reuse the
   published build when the dataset hashes are unchanged.
4. Take a verified pg_dump backup before changing a database that already holds data.
5. Auth: migrations, role catalog and opt-in synthetic demo accounts (shared.auth.db.initialize).
   Core V4: identity registry, migrations, reference import and Auth identity links
   (db.setup_system.install_core) in ONE transaction, rolled back on any failure.
6. Grant the runtime role exactly what the application uses and self-check it.
7. Copy DDInter into its named volume: staged, hash-verified, switched atomically.

Never writes .env, never deletes database rows, never prints passwords.
Exit codes: 0 ready, 2 configuration error, 3 refused (incompatible schema/data), 1 other failure.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
for _path in (ROOT, ROOT / 'src'):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

APPLICATION_NAME = 'msa-db-init'
BACKUP_APPLICATION_NAME = 'msa-db-init-backup'
LOCK_KEY = 740318300  # Distinct from the Auth (7403182x) and Core (204004) migration locks.
MARKER = 'Medication Safety Assistant Docker deployment v1'
PG_MAJOR = 18
PG_DATA_DIRECTORY = '/var/lib/postgresql/18/docker'
DDINTER_INDEX = 'official.sqlite'
ROLE_NAME = re.compile(r'^[a-z_][a-z0-9_]{0,62}$')
# Auth tables whose rows the application deletes (expired sessions and login throttles).
AUTH_DELETE_TABLES = ('auth_sessions', 'login_throttles')


class InitError(RuntimeError):
    exit_code = 1


class ConfigError(InitError):
    exit_code = 2


class Refused(InitError):
    exit_code = 3


def log(message):
    print('db-init: ' + message, flush=True)


# --------------------------------------------------------------------------- configuration

@dataclass(frozen=True)
class Config:
    host: str
    port: int
    database: str
    superuser: str
    superuser_password: str
    owner: str
    owner_password: str
    app: str
    app_password: str
    build: str
    datasets: Path
    ddinter_source: Path
    ddinter_target: Path
    ddinter_required: bool
    backups: Path
    report: Path
    ready_timeout: float
    lock_timeout: float

    def conninfo(self, role, *, label=True):
        from psycopg.conninfo import make_conninfo
        user, password = {'superuser': (self.superuser, self.superuser_password),
                          'owner': (self.owner, self.owner_password),
                          'app': (self.app, self.app_password)}[role]
        extra = {'application_name': APPLICATION_NAME} if label else {}
        return make_conninfo(host=self.host, port=self.port, dbname=self.database, user=user,
                             password=password, connect_timeout=5, **extra)

    def owner_url(self):
        from sqlalchemy.engine import URL
        return URL.create('postgresql+psycopg', username=self.owner, password=self.owner_password,
                          host=self.host, port=self.port, database=self.database).render_as_string(hide_password=False)


def check_password(name, value):
    """Printable ASCII only (SCRAM SASLprep is then the identity), at least 16 characters."""
    if not value:
        raise ConfigError(f'{name} is required')
    if 'change-me' in value.lower() or 'changeme' in value.lower():
        raise ConfigError(f'{name} still holds the .env.example placeholder')
    if len(value) < 16 or not value.isascii() or not value.isprintable() or any(c.isspace() for c in value):
        raise ConfigError(f'{name} must be 16+ printable ASCII characters without spaces')
    return value


def check_role(name, value):
    if not ROLE_NAME.fullmatch(value) or value.startswith('pg_'):
        raise ConfigError(f'{name} must be a lower-case PostgreSQL identifier, not pg_*')
    return value


def load_config(env=None):
    env = os.environ if env is None else env

    def flag(key, default='0'):
        value = env.get(key, default)
        if value not in ('0', '1'):
            raise ConfigError(f'{key} must be 0 or 1')
        return value == '1'

    for key in ('AUTH_DATABASE_URL', 'AUTH_DB_PATH', 'DATABASE_URL', 'CORE_DB_DSN'):
        if env.get(key):
            raise ConfigError(f'{key} must not be set for db-init; it is configured from POSTGRES_*/MSA_DB_*')
    try:
        port = int(env.get('POSTGRES_PORT', '5432'))
        ready_timeout = float(env.get('MSA_DB_INIT_READY_TIMEOUT', '120'))
        lock_timeout = float(env.get('MSA_DB_INIT_LOCK_TIMEOUT', '600'))
    except ValueError:
        raise ConfigError('POSTGRES_PORT and MSA_DB_INIT_*_TIMEOUT must be numbers') from None
    if not 1 <= port <= 65535 or ready_timeout <= 0 or lock_timeout <= 0:
        raise ConfigError('POSTGRES_PORT or a timeout is out of range')
    build = env.get('CORE_REFERENCE_BUILD', '')
    if not re.fullmatch(r'[0-9a-f]{64}', build):
        raise ConfigError('CORE_REFERENCE_BUILD must be the 64-hex Core reference build to serve')
    config = Config(
        host=env.get('POSTGRES_HOST', 'postgres'), port=port,
        database=check_role('POSTGRES_DB', env.get('POSTGRES_DB', 'msa')),
        superuser=check_role('POSTGRES_USER', env.get('POSTGRES_USER', 'postgres')),
        superuser_password=check_password('POSTGRES_PASSWORD', env.get('POSTGRES_PASSWORD', '')),
        owner=check_role('MSA_DB_OWNER', env.get('MSA_DB_OWNER', 'msa_owner')),
        owner_password=check_password('MSA_DB_OWNER_PASSWORD', env.get('MSA_DB_OWNER_PASSWORD', '')),
        app=check_role('MSA_DB_APP_USER', env.get('MSA_DB_APP_USER', 'msa_app')),
        app_password=check_password('MSA_DB_APP_PASSWORD', env.get('MSA_DB_APP_PASSWORD', '')),
        build=build,
        datasets=Path(env.get('MSA_DATASETS_DIR', ROOT / 'data/datasets')),
        ddinter_source=Path(env.get('MSA_DDINTER_SOURCE', '/srv/ddinter-source')),
        ddinter_target=Path(env.get('MSA_DDINTER_TARGET', '/srv/ddinter')),
        ddinter_required=flag('MSA_DDINTER_REQUIRED'),
        backups=Path(env.get('MSA_BACKUP_DIR', '/var/backups/msa')),
        report=Path(env.get('MSA_DB_INIT_REPORT', ROOT / 'artifacts/db-init/last-run.json')),
        ready_timeout=ready_timeout, lock_timeout=lock_timeout)
    if len({config.superuser, config.owner, config.app}) != 3:
        raise ConfigError('POSTGRES_USER, MSA_DB_OWNER and MSA_DB_APP_USER must be three different roles')
    if len({config.superuser_password, config.owner_password, config.app_password}) != 3:
        raise ConfigError('The superuser, owner and runtime passwords must all differ')
    return config


def scram_verifier(password, *, salt=None, iterations=4096):
    """SCRAM-SHA-256 verifier (RFC 5802/7677), so a plain password never reaches SQL or server logs."""
    salt = os.urandom(16) if salt is None else salt
    salted = hashlib.pbkdf2_hmac('sha256', password.encode('ascii'), salt, iterations)
    stored = hashlib.sha256(hmac.new(salted, b'Client Key', 'sha256').digest()).digest()
    server = hmac.new(salted, b'Server Key', 'sha256').digest()
    b64 = lambda raw: base64.b64encode(raw).decode('ascii')
    return f'SCRAM-SHA-256${iterations}:{b64(salt)}${b64(stored)}:{b64(server)}'


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


# --------------------------------------------------------------------------- PostgreSQL

def connect(conninfo):
    import psycopg
    return psycopg.connect(conninfo, autocommit=True)


def wait_ready(config):
    """Return a superuser connection once PostgreSQL accepts queries and is not in recovery."""
    import psycopg
    deadline = time.monotonic() + config.ready_timeout
    last = None
    while time.monotonic() < deadline:
        try:
            db = connect(config.conninfo('superuser'))
            if not db.execute('SELECT pg_is_in_recovery()').fetchone()[0]:
                return db
            db.close()
            last = 'server is in recovery'
        except psycopg.OperationalError as error:
            last = str(error).strip().splitlines()[0] if str(error).strip() else type(error).__name__
        time.sleep(1)
    raise InitError(f'PostgreSQL not ready after {config.ready_timeout:.0f} s ({last})')


def check_server(su):
    if su.info.server_version // 10000 != PG_MAJOR:
        raise Refused(f'PostgreSQL {PG_MAJOR} required, server is {su.info.server_version}')
    if not su.execute('SELECT rolsuper FROM pg_roles WHERE rolname=current_user').fetchone()[0]:
        raise ConfigError('POSTGRES_USER must be the container bootstrap superuser')
    # The deployment container's data directory: a native/dev server never matches.
    if su.execute('SHOW data_directory').fetchone()[0] != PG_DATA_DIRECTORY:
        raise Refused('Not the deployment PostgreSQL container (unexpected data directory)')


def acquire_lock(su, timeout):
    deadline = time.monotonic() + timeout
    announced = False
    while not su.execute('SELECT pg_try_advisory_lock(%s)', (LOCK_KEY,)).fetchone()[0]:
        if time.monotonic() >= deadline:
            raise InitError('Another db-init still holds the initialization lock')
        if not announced:
            log('waiting for another initializer to finish')
            announced = True
        time.sleep(1)


# Exactly the sessions db-init itself opens as the owner/runtime role: client backends of this
# database carrying one of its two application names, never this connection. Backend, psql or
# superuser sessions (including a competing initializer waiting for the lock) never match.
STALE_SESSIONS_SQL = """SELECT pid FROM pg_stat_activity
    WHERE backend_type='client backend' AND datname=current_database() AND pid<>pg_backend_pid()
      AND application_name IN (%s,%s) AND usename IN (%s,%s)"""


def terminate_stale_sessions(su, config):
    """End sessions left by an initializer that was killed (its container vanished without closing TCP).

    Called only while holding the initialization lock. A live competing initializer holds nothing but
    its waiting superuser session, so any other db-init owner/runtime session (or its pg_dump) belongs
    to a dead run and may still hold migration locks or an open transaction.
    """
    pids = [r[0] for r in su.execute(STALE_SESSIONS_SQL, (APPLICATION_NAME, BACKUP_APPLICATION_NAME, config.owner, config.app))]
    for pid in pids:
        su.execute('SELECT pg_terminate_backend(%s, 10000)', (pid,))
    return len(pids)


def database_state(su):
    comment, owner = su.execute("""SELECT shobj_description(d.oid,'pg_database'), pg_get_userbyid(d.datdba)
        FROM pg_database d WHERE d.datname=current_database()""").fetchone()
    schemas = su.execute(r"""SELECT count(*) FROM pg_namespace WHERE nspname NOT IN ('public','information_schema')
        AND nspname NOT LIKE 'pg\_%'""").fetchone()[0]
    public = su.execute("SELECT count(*) FROM pg_class WHERE relnamespace='public'::regnamespace").fetchone()[0]
    return {'marker': comment, 'owner': owner, 'pristine': schemas == 0 and public == 0}


def check_claim(su, config):
    """Adopt only a database this initializer created; a pre-existing database is never adopted."""
    state = database_state(su)
    if state['marker'] not in (None, '', MARKER):
        raise Refused('Database carries a foreign comment; refusing a database this deployment did not create')
    if state['marker'] != MARKER and not state['pristine']:
        raise Refused('Database holds objects but no deployment marker; existing databases are never adopted')
    if state['owner'] != config.owner and not state['pristine']:
        raise Refused(f'Database owner is {state["owner"]}, expected {config.owner}; refusing to transfer populated data')
    return state


def claim_database(su, config, state):
    from psycopg import sql
    if state['owner'] != config.owner:
        su.execute(sql.SQL('ALTER DATABASE {} OWNER TO {}').format(sql.Identifier(config.database), sql.Identifier(config.owner)))
    if state['marker'] != MARKER:
        su.execute(sql.SQL('COMMENT ON DATABASE {} IS {}').format(sql.Identifier(config.database), sql.Literal(MARKER)))
    return 'claimed' if state['marker'] != MARKER else 'existing'


def ensure_role(su, name, password, *, bypassrls):
    from psycopg import sql
    row = su.execute("""SELECT rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls,rolcanlogin
        FROM pg_roles WHERE rolname=%s""", (name,)).fetchone()
    if row is None:
        su.execute(sql.SQL('CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT {} PASSWORD {}').format(
            sql.Identifier(name), sql.SQL('BYPASSRLS' if bypassrls else 'NOBYPASSRLS'), sql.Literal(scram_verifier(password))))
        return 'created'
    if tuple(row) != (False, False, False, False, bypassrls, True):
        raise Refused(f'Existing role {name} has unexpected attributes; roles are verified, never altered')
    if su.execute('SELECT count(*) FROM pg_auth_members WHERE member=(SELECT oid FROM pg_roles WHERE rolname=%s)', (name,)).fetchone()[0]:
        raise Refused(f'Existing role {name} is a member of another role; refusing inherited privileges')
    return 'existing'


def bootstrap(su, config):
    """Roles and database-level privileges. Runs as the bootstrap superuser, under the lock."""
    from psycopg import sql
    state = check_claim(su, config)  # Refuse before creating anything.
    roles = {config.owner: ensure_role(su, config.owner, config.owner_password, bypassrls=True),
             config.app: ensure_role(su, config.app, config.app_password, bypassrls=False)}
    database = claim_database(su, config, state)
    # Only the runtime role may connect besides the owner; nobody else creates in public.
    for name in (config.database, 'postgres'):
        su.execute(sql.SQL('REVOKE ALL ON DATABASE {} FROM PUBLIC').format(sql.Identifier(name)))
    su.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO {}').format(sql.Identifier(config.database), sql.Identifier(config.app)))
    su.execute('REVOKE CREATE ON SCHEMA public FROM PUBLIC')
    return {'roles': roles, 'database': database}


def check_login(config, role):
    import psycopg
    try:
        return connect(config.conninfo(role))
    except psycopg.OperationalError as error:
        if 'password authentication failed' in str(error):
            raise Refused(f'The configured password for the {role} role does not match the database; '
                          'credentials are never reset automatically') from None
        raise


# --------------------------------------------------------------------------- planning

def auth_plan(db):
    from alembic.config import Config as AlembicConfig
    from alembic.script import ScriptDirectory
    alembic = AlembicConfig()
    alembic.set_main_option('script_location', str(ROOT / 'db/auth/migrations'))
    script = ScriptDirectory.from_config(alembic)
    heads = set(script.get_heads())
    if db.execute("SELECT to_regclass('public.auth_alembic_version')").fetchone()[0] is None:
        return {'current': [], 'head': sorted(heads), 'pending': True, 'exists': False}
    current = {r[0] for r in db.execute('SELECT version_num FROM public.auth_alembic_version')}
    for revision in current:
        try:
            if script.get_revision(revision) is None:
                raise KeyError(revision)
        except Exception:
            raise Refused(f'Auth schema revision {revision} is unknown to this release') from None
    return {'current': sorted(current), 'head': sorted(heads), 'pending': current != heads, 'exists': True}


def core_plan(db):
    from db.manage import BASELINE_COMPATIBILITY
    paths = sorted((ROOT / 'db/migrations').glob('[0-9][0-9][0-9]_*.sql'))
    checksums = {p.name: file_sha256(p) for p in paths}
    row = db.execute("SELECT obj_description(oid,'pg_namespace') FROM pg_namespace WHERE nspname='msa'").fetchone()
    if row is None:
        return {'applied': [], 'pending': list(checksums), 'exists': False}
    try:
        ledger = json.loads(row[0] or '{}')
    except ValueError:
        raise Refused('Core schema ledger is unreadable') from None
    if ledger.get('version') != 4:
        raise Refused('Core schema is not a V4 ledger; no automatic destructive migration')
    applied = dict(ledger.get('migrations', {'001_v4.sql': ledger.get('migration_sha256')}))
    compatible = BASELINE_COMPATIBILITY.get(checksums.get('001_v4.sql'), set())
    for name, digest in applied.items():
        if name not in checksums or (checksums[name] != digest and not (name == '001_v4.sql' and digest in compatible)):
            raise Refused('Applied Core migration changed or is missing from this release: ' + name)
    if list(applied) != list(checksums)[:len(applied)]:
        raise Refused('Core migration history is not an ordered prefix of this release')
    return {'applied': list(applied), 'pending': [n for n in checksums if n not in applied], 'exists': True}


def dataset_hashes(directory, build=None):
    """Hashes of the approved files as recorded in the ledger (the mapping entry covers the approved supplement)."""
    from shared.db.importer import COUNTS, file_hashes
    for name in COUNTS:
        path = Path(directory) / (name + '.csv')
        if not path.is_file():
            raise Refused(f'Approved dataset missing: {path.name}')
    return file_hashes(directory, build)


def manifest_path(build):
    return ROOT / 'artifacts/core_db_v4/manifests' / (build + '.json')


def reference_plan(db, config, hashes):
    """none: published build with these exact files and its manifest; restore_manifest; import."""
    ledger = {'builds': {}}
    if db.execute("SELECT to_regnamespace('msa_ref')").fetchone()[0] is not None:
        from shared.db.importer import read_ledger
        ledger = read_ledger(db)
    entry = ledger.get('builds', {}).get(config.build)
    if entry and entry.get('published'):
        if entry.get('files') != hashes:
            raise Refused('Approved datasets differ from the pinned CORE_REFERENCE_BUILD; '
                          'update CORE_REFERENCE_BUILD deliberately after review')
        path = manifest_path(config.build)
        if path.is_file() and file_sha256(path) == config.build:
            return 'none'
        return 'restore_manifest'
    return 'import'


def identity_links_ok(db):
    if db.execute("SELECT to_regclass('identity.users')::text, to_regclass('public.users')::text").fetchone() != ('identity.users', 'users'):
        return False
    trigger = db.execute("""SELECT count(*) FROM pg_trigger WHERE tgname='register_core_identity'
        AND tgrelid='public.users'::regclass AND NOT tgisinternal""").fetchone()[0]
    missing = db.execute('SELECT count(*) FROM public.users u LEFT JOIN identity.users i ON i.id=u.user_id WHERE i.id IS NULL').fetchone()[0]
    return trigger == 1 and missing == 0


# --------------------------------------------------------------------------- execution

def run_auth(config):
    """Alembic migrations, role catalog and opt-in demo accounts, connected as the owner role."""
    os.environ['DATABASE_URL'] = config.owner_url()  # In-process only; never written to .env.
    from shared.auth import db as auth_db
    auth_db.reset_connection()
    try:
        auth_db.initialize()
    finally:
        auth_db.reset_connection()


def run_core(db, config):
    """Core V4 in one transaction: any failure, including a build mismatch, rolls back everything."""
    from db.setup_system import install_core
    folder = manifest_path(config.build).parent
    before = set(folder.glob('*.json')) if folder.is_dir() else set()
    try:
        with db.transaction():
            result = install_core(db, config.datasets, build=config.build)
            if result['dataset_build'] != config.build:
                raise Refused('Approved datasets produce build %s, not the pinned CORE_REFERENCE_BUILD'
                              % result['dataset_build'][:12])
            return result
    except BaseException:
        # A manifest written for a build that was rolled back is not left behind.
        for path in (set(folder.glob('*.json')) if folder.is_dir() else set()) - before:
            path.unlink(missing_ok=True)
        raise


def auth_tables():
    from shared.auth.models import Base
    return sorted(table.name for table in Base.metadata.sorted_tables)


def apply_grants(db, config):
    """Exactly the runtime role's privileges, re-derived on every run (no drift, no leftovers)."""
    from psycopg import sql
    app = sql.Identifier(config.app)
    tables = auth_tables()
    present = {r[0] for r in db.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'")}
    if not set(tables) <= present or 'auth_alembic_version' not in present:
        raise Refused('Auth tables are incomplete after migration')
    unknown = sorted(present - set(tables) - {'auth_alembic_version'})
    with db.transaction():
        for schema in ('public', 'identity', 'msa', 'msa_ref'):
            db.execute(sql.SQL('REVOKE ALL ON ALL TABLES IN SCHEMA {} FROM {}').format(sql.Identifier(schema), app))
            db.execute(sql.SQL('REVOKE ALL ON ALL SEQUENCES IN SCHEMA {} FROM {}').format(sql.Identifier(schema), app))
        db.execute(sql.SQL('GRANT USAGE ON SCHEMA public, identity, msa, msa_ref TO {}').format(app))
        names = lambda items: sql.SQL(',').join(sql.Identifier('public', t) for t in items)
        db.execute(sql.SQL('GRANT SELECT, INSERT, UPDATE ON {} TO {}').format(names(tables), app))
        db.execute(sql.SQL('GRANT DELETE ON {} TO {}').format(names(AUTH_DELETE_TABLES), app))
        db.execute(sql.SQL('GRANT SELECT ON public.auth_alembic_version TO {}').format(app))
        # Account creation registers the Core identity through the (invoker) Auth trigger.
        db.execute(sql.SQL('GRANT SELECT, INSERT ON identity.users TO {}').format(app))
        db.execute(sql.SQL('GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA msa TO {}').format(app))
        db.execute(sql.SQL('GRANT SELECT ON ALL TABLES IN SCHEMA msa_ref TO {}').format(app))
        db.execute(sql.SQL('GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public, msa TO {}').format(app))
    return {'auth_tables': len(tables), 'ungranted_public_tables': unknown}


def runtime_check(config):
    """Prove the runtime role is unprivileged and that row security hides patient rows without context."""
    from psycopg import sql
    with check_login(config, 'app') as db:
        flags = db.execute('SELECT rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolreplication FROM pg_roles WHERE rolname=current_user').fetchone()
        if any(flags):
            raise Refused('Runtime role has elevated attributes')
        owned = db.execute("""SELECT (SELECT count(*) FROM pg_class WHERE relowner=r.oid)
            + (SELECT count(*) FROM pg_namespace WHERE nspowner=r.oid) + (SELECT count(*) FROM pg_proc WHERE proowner=r.oid)
            + (SELECT count(*) FROM pg_type WHERE typowner=r.oid) + (SELECT count(*) FROM pg_database WHERE datdba=r.oid)
            FROM pg_roles r WHERE r.rolname=current_user""").fetchone()[0]
        if owned:
            raise Refused('Runtime role owns database objects')
        creates = db.execute("""SELECT has_database_privilege(current_database(),'CREATE') OR has_database_privilege(current_database(),'TEMP')
            OR bool_or(has_schema_privilege(n,'CREATE')) FROM unnest(ARRAY['public','identity','msa','msa_ref']) n""").fetchone()[0]
        writes_reference = db.execute("""SELECT bool_or(has_table_privilege(c.oid,'INSERT') OR has_table_privilege(c.oid,'UPDATE')
            OR has_table_privilege(c.oid,'DELETE')) FROM pg_class c WHERE c.relnamespace='msa_ref'::regnamespace AND c.relkind='r'""").fetchone()[0]
        if creates or writes_reference:
            raise Refused('Runtime role can create objects or change reference data')
        reference = db.execute('SELECT count(*) FROM msa_ref.medications WHERE dataset_build=%s', (config.build,)).fetchone()[0]
        if not reference:
            raise Refused('Runtime role cannot read the pinned reference build')
        protected = [r[0] for r in db.execute("""SELECT DISTINCT c.relname FROM pg_class c JOIN pg_policy p ON p.polrelid=c.oid
            WHERE c.relnamespace='msa'::regnamespace AND c.relrowsecurity AND c.relforcerowsecurity ORDER BY 1""")]
        unforced = db.execute("""SELECT count(*) FROM pg_class c WHERE c.relnamespace='msa'::regnamespace
            AND c.relrowsecurity AND NOT c.relforcerowsecurity""").fetchone()[0]
        visible = {}
        with db.transaction(force_rollback=True):
            db.execute("SELECT set_config('msa.authenticated_owner','',true), set_config('msa.authenticated_permissions','[]',true)")
            for name in protected:
                count = db.execute(sql.SQL('SELECT count(*) FROM {}').format(sql.Identifier('msa', name))).fetchone()[0]
                if count:
                    visible[name] = count
        if visible or unforced:
            raise Refused('Row security does not hide patient rows from the runtime role: ' + ', '.join(visible))
    return {'reference_medications': reference, 'rls_tables_checked': len(protected)}


# --------------------------------------------------------------------------- DDInter volume

def inventory(folder):
    """sha256 and size of every top-level regular file (dot-files and links are not part of a release)."""
    folder = Path(folder)
    return {p.name: {'sha256': file_sha256(p), 'size': p.stat().st_size}
            for p in sorted(folder.iterdir()) if not p.name.startswith('.') and p.is_file() and not p.is_symlink()}


def release_id(files):
    return hashlib.sha256(json.dumps({n: v['sha256'] for n, v in files.items()}, sort_keys=True,
                                     separators=(',', ':')).encode()).hexdigest()


def release_intact(folder, rid):
    """A release is content-addressed: its files must still hash to its own name."""
    try:
        files = inventory(folder)
    except OSError:
        return False
    return DDINTER_INDEX in files and release_id(files) == rid


def current_release(target):
    link = Path(target) / 'current'
    if not link.is_symlink():
        return None
    parts = Path(os.readlink(link)).parts
    if len(parts) != 2 or parts[0] != 'releases' or not re.fullmatch(r'[0-9a-f]{64}', parts[1]):
        raise Refused('DDInter volume pointer is not a release created by db-init')
    return parts[1]


def verify_official_index(index):
    """The application's own seal and dependency hash checks (module3 OfficialDataset)."""
    from module3_interactions.official_ddinter.dataset import OfficialDataset
    OfficialDataset(index)


def _fsync_dir(path):
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _copy_file(source, target):
    with open(source, 'rb') as reader, open(target, 'xb') as writer:
        shutil.copyfileobj(reader, writer, 1 << 20)
        writer.flush()
        os.fsync(writer.fileno())
    os.chmod(target, 0o444)


def _remove_tree(path):
    def writable(function, name, _):
        os.chmod(os.path.dirname(name), 0o755)
        os.chmod(name, 0o644)
        function(name)
    shutil.rmtree(path, onexc=writable)


def sync_ddinter(source, target, *, required=False, verify=verify_official_index):
    """Copy a verified DDInter release into the volume and switch `current` to it atomically.

    A missing source leaves a verified existing release in service; with none, interaction checks
    report UNAVAILABLE (never a false confirmation). A source failing verification is refused and
    the volume is left untouched. Interrupted copies stay in .staging-* and are discarded next run.
    """
    source, target = Path(source), Path(target)
    releases = target / 'releases'
    releases.mkdir(parents=True, exist_ok=True)
    for stale in target.glob('.staging-*'):
        _remove_tree(stale)
    for stale in target.glob('.current-*'):
        stale.unlink()
    current = current_release(target)
    if not (source / DDINTER_INDEX).is_file():
        if current and release_intact(releases / current, current):
            return {'status': 'KEPT_EXISTING', 'release': current, 'copied': False,
                    'note': 'DDInter source not mounted; serving the verified existing release'}
        if required:
            raise Refused('MSA_DDINTER_REQUIRED=1 but no DDInter source is mounted')
        return {'status': 'UNAVAILABLE', 'release': None, 'copied': False,
                'note': 'No DDInter source; interaction checks report UNAVAILABLE'}
    files = inventory(source)
    rid = release_id(files)
    try:
        verify(source / DDINTER_INDEX)
    except (OSError, ValueError, KeyError) as error:
        raise Refused(f'DDInter source failed verification ({error}); the volume was left unchanged') from None
    destination = releases / rid
    copied = False
    if not release_intact(destination, rid):
        if destination.exists():
            _remove_tree(destination)  # A damaged derived copy; the source was just re-verified.
        staging = target / f'.staging-{rid[:16]}-{os.getpid()}'
        staging.mkdir()
        for name in files:
            _copy_file(source / name, staging / name)
        if inventory(staging) != files:
            raise InitError('DDInter copy does not match its source hashes (source changed during copy?)')
        verify(staging / DDINTER_INDEX)
        _fsync_dir(staging)
        os.rename(staging, destination)
        _fsync_dir(releases)
        copied = True
    previous = current if current != rid else None
    if current != rid:
        link = target / f'.current-{os.getpid()}'
        os.symlink(f'releases/{rid}', link)
        os.replace(link, target / 'current')
        _fsync_dir(target)
        # On a switch keep the new release and the one it replaced (rollback); older copies go.
        for old in sorted(releases.iterdir()):
            if old.name not in (rid, previous):
                _remove_tree(old)
    return {'status': 'READY', 'release': rid, 'copied': copied, 'previous': previous,
            'files': len(files), 'bytes': sum(v['size'] for v in files.values())}


# --------------------------------------------------------------------------- main

def initialize(config):
    timings, started = {}, time.monotonic()

    def lap(name, since):
        timings[name] = round(time.monotonic() - since, 3)
        return time.monotonic()

    report = {'schema': 'msa-db-init.v1', 'database': config.database, 'build': config.build}
    with wait_ready(config) as su:
        mark = lap('ready', started)
        check_server(su)
        acquire_lock(su, config.lock_timeout)
        report['stale_sessions_ended'] = terminate_stale_sessions(su, config)
        if report['stale_sessions_ended']:
            log(f"ended {report['stale_sessions_ended']} session(s) left by an interrupted initializer")
        mark = lap('lock', mark)
        report['bootstrap'] = bootstrap(su, config)
        with check_login(config, 'owner') as db:
            hashes = dataset_hashes(config.datasets, config.build)
            from shared.db.indication_approvals import load_overlay
            load_overlay(config.datasets, expected_source_sha256=hashes['medication_indications'])
            auth, core = auth_plan(db), core_plan(db)
            reference = reference_plan(db, config, hashes)
            links = identity_links_ok(db)
            report['plan'] = {'auth_pending': auth['pending'], 'core_pending': core['pending'],
                              'reference': reference, 'identity_links_ok': links}
            mark = lap('plan', mark)
            populated = auth['exists'] or core['exists']
            if populated and (auth['pending'] or core['pending'] or reference == 'import'):
                from db.setup_system import backup_database
                os.environ['PGAPPNAME'] = BACKUP_APPLICATION_NAME  # Identifiable if this run is interrupted.
                backup = backup_database(config.conninfo('owner', label=False), config.backups)
                report['backup'] = {'file': backup.name, 'bytes': backup.stat().st_size}
                log('verified backup ' + backup.name)
                mark = lap('backup', mark)
            run_auth(config)
            mark = lap('auth', mark)
            if core['pending'] or reference != 'none' or not links:
                core_result = run_core(db, config)
                report['core'] = {k: core_result[k] for k in ('migrations', 'reused_build', 'source_records', 'linked_accounts')}
                mark = lap('core', mark)
            report['grants'] = apply_grants(db, config)
            mark = lap('grants', mark)
        report['runtime_role'] = runtime_check(config)
        mark = lap('runtime_check', mark)
        report['ddinter'] = sync_ddinter(config.ddinter_source, config.ddinter_target, required=config.ddinter_required)
        lap('ddinter', mark)
        su.execute('SELECT pg_advisory_unlock(%s)', (LOCK_KEY,))
    timings['total'] = round(time.monotonic() - started, 3)
    report['timings_s'] = timings
    return report


def write_report(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    os.replace(temporary, path)


def main():
    try:
        config = load_config()
        report = initialize(config)
        write_report(config.report, report)
    except InitError as error:
        log(f'FAILED: {error}')
        return error.exit_code
    except Exception as error:  # Report the cause without a traceback that could carry connection details.
        log(f'FAILED: {type(error).__name__}: {str(error).strip().splitlines()[0] if str(error).strip() else ""}')
        return 1
    plan = report['plan']
    log('ready: build %s, pending auth=%s core=%d, reference %s, DDInter %s, %.1f s' % (
        config.build[:12], plan['auth_pending'], len(plan['core_pending']), plan['reference'],
        report['ddinter']['status'], report['timings_s']['total']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
