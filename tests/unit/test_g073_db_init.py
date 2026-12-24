"""G7.3: deployment initializer helpers, DDInter volume sync and the Compose contract (no Docker/DB needed)."""
import base64
import hashlib
import hmac
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / 'deploy'
# deploy/ is a checkout input; the runtime/test images do not contain it unless it is mounted.
pytestmark = pytest.mark.skipif(not (DEPLOY / 'db_init.py').is_file(), reason='deploy/ absent (image run)')


def _load(name):
    spec = importlib.util.spec_from_file_location('g073_' + name, DEPLOY / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve their module while the class is created.
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope='module')
def db_init():
    return _load('db_init')


@pytest.fixture(scope='module')
def make_env():
    return _load('make_env')


def _supports_symlinks(tmp_path):
    try:
        os.symlink('target', tmp_path / 'probe-link')
    except (OSError, NotImplementedError):
        return False
    (tmp_path / 'probe-link').unlink()
    return True


BUILD = '463cd6c56dc5476fcabf5ad13405a909f3d0254a0043c3d5509140fb92ba1ab9'


def valid_env(**overrides):
    env = {'POSTGRES_PASSWORD': 'S' * 20, 'MSA_DB_OWNER_PASSWORD': 'O' * 20, 'MSA_DB_APP_PASSWORD': 'A' * 20,
           'CORE_REFERENCE_BUILD': BUILD}
    env.update(overrides)
    return {k: v for k, v in env.items() if v is not None}


# --- configuration ------------------------------------------------------------------------

def test_defaults_name_three_distinct_roles_and_the_internal_host(db_init):
    config = db_init.load_config(valid_env())
    assert (config.host, config.port, config.database) == ('postgres', 5432, 'msa')
    assert (config.superuser, config.owner, config.app) == ('postgres', 'msa_owner', 'msa_app')
    assert config.ddinter_required is False


@pytest.mark.parametrize('key,value,message', [
    ('MSA_DB_APP_PASSWORD', 'CHANGE-ME-runtime-password', 'placeholder'),
    ('MSA_DB_APP_PASSWORD', 'short', '16\\+'),
    ('MSA_DB_APP_PASSWORD', 'has a space in it ok!', '16\\+'),
    ('MSA_DB_APP_PASSWORD', 'pässwörd-ünïcode-123', '16\\+'),
    ('MSA_DB_APP_PASSWORD', None, 'required'),
    ('MSA_DB_OWNER_PASSWORD', 'A' * 20, 'differ'),
    ('MSA_DB_APP_USER', 'msa_owner', 'different roles'),
    ('MSA_DB_APP_USER', 'pg_monitor', 'identifier'),
    ('MSA_DB_OWNER', 'Owner; DROP', 'identifier'),
    ('CORE_REFERENCE_BUILD', 'latest', '64-hex'),
    ('POSTGRES_PORT', '99999', 'range'),
    ('MSA_DDINTER_REQUIRED', 'yes', '0 or 1'),
])
def test_unsafe_configuration_is_refused(db_init, key, value, message):
    with pytest.raises(db_init.ConfigError, match=message):
        db_init.load_config(valid_env(**{key: value}))


@pytest.mark.parametrize('key', ['DATABASE_URL', 'AUTH_DATABASE_URL', 'AUTH_DB_PATH', 'CORE_DB_DSN'])
def test_connection_overrides_that_could_reach_another_database_are_refused(db_init, key):
    with pytest.raises(db_init.ConfigError, match=key):
        db_init.load_config(valid_env(**{key: 'postgresql://elsewhere/db'}))


def test_example_env_placeholders_are_rejected(db_init):
    example = dict(line.split('=', 1) for line in (ROOT / '.env.example').read_text(encoding='utf-8').splitlines()
                   if line and not line.startswith('#'))
    with pytest.raises(db_init.ConfigError, match='placeholder'):
        db_init.load_config(valid_env(POSTGRES_PASSWORD=example['POSTGRES_SUPERUSER_PASSWORD']))
    assert example['CORE_REFERENCE_BUILD'] == BUILD


def test_scram_verifier_matches_rfc5802_derivation_and_hides_the_password(db_init):
    salt = bytes(range(16))
    verifier = db_init.scram_verifier('Synthetic-password-123', salt=salt)
    match = re.fullmatch(r'SCRAM-SHA-256\$4096:([^$]+)\$([^:]+):(.+)', verifier)
    assert match and base64.b64decode(match[1]) == salt
    salted = hashlib.pbkdf2_hmac('sha256', b'Synthetic-password-123', salt, 4096)
    client_key = hmac.new(salted, b'Client Key', hashlib.sha256).digest()
    assert base64.b64decode(match[2]) == hashlib.sha256(client_key).digest()
    assert base64.b64decode(match[3]) == hmac.new(salted, b'Server Key', hashlib.sha256).digest()
    assert 'Synthetic' not in verifier
    assert db_init.scram_verifier('Synthetic-password-123') != db_init.scram_verifier('Synthetic-password-123')


# --- DDInter volume -------------------------------------------------------------------------

def release(folder, **files):
    folder.mkdir(parents=True, exist_ok=True)
    for name, content in {'official.sqlite': b'index-v1', 'official.manifest.json': b'{}', 'manifest.json': b'{}', **files}.items():
        (folder / name).write_bytes(content)
    return folder


@pytest.fixture
def volume(tmp_path, db_init):
    if not _supports_symlinks(tmp_path):
        pytest.skip('Symlinks unavailable (Windows without Developer Mode); covered by the container run')
    checked = []
    return tmp_path / 'source', tmp_path / 'volume', checked, lambda index: checked.append(Path(index).parent.name)


def test_first_sync_copies_verifies_and_switches_atomically(db_init, volume):
    source, target, checked, verify = volume
    release(source, **{'.hidden': b'not part of a release'})
    result = db_init.sync_ddinter(source, target, verify=verify)
    current = target / 'current'
    assert result['status'] == 'READY' and result['copied'] and current.is_symlink()
    assert os.readlink(current) == f"releases/{result['release']}"
    assert sorted(p.name for p in current.iterdir()) == ['manifest.json', 'official.manifest.json', 'official.sqlite']
    assert (current / 'official.sqlite').read_bytes() == b'index-v1'
    assert checked[0] == 'source' and checked[1].startswith('.staging-')  # Source and staged copy both verified.
    assert not list(target.glob('.staging-*'))


def test_unchanged_source_is_not_recopied(db_init, volume):
    source, target, _, verify = volume
    release(source)
    first = db_init.sync_ddinter(source, target, verify=verify)
    second = db_init.sync_ddinter(source, target, verify=verify)
    assert second['status'] == 'READY' and second['copied'] is False and second['release'] == first['release']


def test_missing_source_keeps_a_verified_release_or_reports_unavailable(db_init, volume, tmp_path):
    source, target, _, verify = volume
    assert db_init.sync_ddinter(source, target, verify=verify)['status'] == 'UNAVAILABLE'
    with pytest.raises(db_init.Refused, match='REQUIRED'):
        db_init.sync_ddinter(source, target, required=True, verify=verify)
    release(source)
    rid = db_init.sync_ddinter(source, target, verify=verify)['release']
    empty = tmp_path / 'empty'
    empty.mkdir()
    kept = db_init.sync_ddinter(empty, target, verify=verify)
    assert kept['status'] == 'KEPT_EXISTING' and kept['release'] == rid
    os.chmod(target / 'current' / 'official.sqlite', 0o644)
    (target / 'current' / 'official.sqlite').write_bytes(b'tampered')
    assert db_init.sync_ddinter(empty, target, verify=verify)['status'] == 'UNAVAILABLE'


def test_source_failing_verification_leaves_the_volume_untouched(db_init, volume):
    source, target, _, verify = volume
    release(source)
    rid = db_init.sync_ddinter(source, target, verify=verify)['release']
    (source / 'official.sqlite').write_bytes(b'index-corrupt')

    def reject(index):
        raise ValueError('Unified index schema/hash mismatch')
    with pytest.raises(db_init.Refused, match='left unchanged'):
        db_init.sync_ddinter(source, target, verify=reject)
    assert os.readlink(target / 'current') == f'releases/{rid}'
    assert sorted(p.name for p in (target / 'releases').iterdir()) == [rid]


def test_damaged_copy_and_interrupted_staging_are_repaired(db_init, volume):
    source, target, _, verify = volume
    release(source)
    rid = db_init.sync_ddinter(source, target, verify=verify)['release']
    damaged = target / 'releases' / rid / 'manifest.json'
    os.chmod(damaged, 0o644)
    damaged.write_bytes(b'{"tampered": true}')
    stale = target / '.staging-0123456789abcdef-99'
    stale.mkdir()
    (stale / 'official.sqlite').write_bytes(b'partial')
    os.symlink('releases/x', target / '.current-99')
    result = db_init.sync_ddinter(source, target, verify=verify)
    assert result['copied'] is True and result['release'] == rid
    assert (target / 'current' / 'manifest.json').read_bytes() == b'{}'
    assert not list(target.glob('.staging-*')) and not list(target.glob('.current-*'))


def test_version_update_keeps_one_previous_release_for_rollback(db_init, volume):
    source, target, _, verify = volume
    ids = []
    for version in (b'v1', b'v2', b'v3'):
        release(source, **{'official.sqlite': b'index-' + version})
        ids.append(db_init.sync_ddinter(source, target, verify=verify)['release'])
    assert len(set(ids)) == 3
    assert os.readlink(target / 'current') == f'releases/{ids[2]}'
    assert sorted(p.name for p in (target / 'releases').iterdir()) == sorted(ids[1:])
    assert db_init.sync_ddinter(source, target, verify=verify)['copied'] is False  # Unchanged run...
    assert sorted(p.name for p in (target / 'releases').iterdir()) == sorted(ids[1:])  # ...keeps the rollback.


def test_pointer_not_created_by_db_init_is_refused(db_init, volume):
    source, target, _, verify = volume
    release(source)
    target.mkdir()
    os.symlink('/etc', target / 'current')
    with pytest.raises(db_init.Refused, match='pointer'):
        db_init.sync_ddinter(source, target, verify=verify)


def test_release_id_is_content_addressed(db_init, tmp_path):
    a = release(tmp_path / 'a')
    b = release(tmp_path / 'b')
    assert db_init.release_id(db_init.inventory(a)) == db_init.release_id(db_init.inventory(b))
    (b / 'manifest.json').write_bytes(b'{"x":1}')
    assert db_init.release_id(db_init.inventory(a)) != db_init.release_id(db_init.inventory(b))
    assert db_init.release_intact(a, db_init.release_id(db_init.inventory(a)))
    assert not db_init.release_intact(tmp_path / 'missing', 'f' * 64)


# --- .env creation --------------------------------------------------------------------------

def test_make_env_fills_every_password_once_and_keeps_other_values(make_env):
    template = (ROOT / '.env.example').read_text(encoding='utf-8')
    tokens = iter(['tok-1', 'tok-2', 'tok-3'])
    rendered = make_env.render(template, token=lambda: next(tokens))
    values = dict(line.split('=', 1) for line in rendered.splitlines() if line and not line.startswith('#'))
    assert [values[k] for k in make_env.SECRETS] == ['tok-1', 'tok-2', 'tok-3']
    assert not any('CHANGE-ME' in v for v in values.values()) and values['AUTH_SEED_DEMO'] == '0'
    assert dict(line.split('=', 1) for line in make_env.render(template, demo=True).splitlines()
                if line and not line.startswith('#'))['AUTH_SEED_DEMO'] == '1'
    with pytest.raises(ValueError, match='MSA_DB_APP_PASSWORD'):
        make_env.render(template.replace('MSA_DB_APP_PASSWORD=', 'MSA_DB_APP_SECRET='))


def test_make_env_never_overwrites_an_existing_file(make_env, tmp_path, capsys):
    target = tmp_path / '.env'
    target.write_text('EXISTING=keep\n', encoding='utf-8')
    assert make_env.main(['--output', str(target)]) == 1
    assert target.read_text(encoding='utf-8') == 'EXISTING=keep\n'
    fresh = tmp_path / 'fresh.env'
    assert make_env.main(['--output', str(fresh)]) == 0
    text = fresh.read_text(encoding='utf-8')
    assert 'CHANGE-ME-' not in text.split('\n# --- PostgreSQL', 1)[1] and not any(line.split('=', 1)[1] in capsys.readouterr().out
                                                for line in text.splitlines() if line.startswith('MSA_DB_APP_PASSWORD='))


# --- Compose / image contract ---------------------------------------------------------------

@pytest.fixture(scope='module')
def compose():
    return yaml.safe_load((ROOT / 'compose.yaml').read_text(encoding='utf-8'))


def test_postgres_is_pinned_internal_and_unpublished(compose):
    dockerfile = (DEPLOY / 'backend.Dockerfile').read_text(encoding='utf-8')
    pinned = re.search(r'ARG POSTGRES_IMAGE=(\S+)', dockerfile)[1]
    pg = compose['services']['postgres']
    assert pg['image'] == pinned and re.fullmatch(r'postgres:18@sha256:[0-9a-f]{64}', pinned)
    assert 'ports' not in pg and pg['networks'] == ['db'] and compose['networks']['db'] == {'internal': True}
    assert 'pgdata:/var/lib/postgresql' in pg['volumes']  # PG18 PGDATA lives below this mount.
    assert 'tcp_keepalives_idle=30' in pg['command']


def test_only_db_init_receives_bootstrap_and_owner_credentials(compose):
    services = compose['services']
    backend, init = services['backend']['environment'], services['db-init']['environment']
    assert backend['DB_USER'].startswith('${MSA_DB_APP_USER') and backend['DB_PASSWORD'].startswith('${MSA_DB_APP_PASSWORD')
    assert not any('OWNER' in str(v) or 'SUPERUSER_PASSWORD' in str(v) for v in backend.values())
    assert init['POSTGRES_PASSWORD'].startswith('${POSTGRES_SUPERUSER_PASSWORD') and 'MSA_DB_OWNER_PASSWORD' in init
    assert backend['AUTH_SEED_DEMO'] == '0' and init['AUTH_SEED_DEMO'] == '${AUTH_SEED_DEMO:-0}'


def test_startup_order_and_read_only_reference_data(compose):
    services = compose['services']
    assert services['db-init']['depends_on'] == {'postgres': {'condition': 'service_healthy'}}
    assert services['backend']['depends_on']['db-init'] == {'condition': 'service_completed_successfully'}
    backend = services['backend']['volumes']
    for mount in ('./data/datasets:/app/data/datasets:ro', './data/rag/raw:/app/data/rag/raw:ro',
                  './data/rag/sources.csv:/app/data/rag/sources.csv:ro', 'ddinter:/srv/ddinter:ro'):
        assert mount in backend
    assert 'rag_index:/app/data/rag/index' in backend
    assert services['backend']['environment']['MSA_DDINTER_INDEX'] == '/srv/ddinter/current/official.sqlite'
    assert './data/datasets:/app/data/datasets:ro' in services['db-init']['volumes']
    assert any(v.endswith(':/srv/ddinter-source:ro') for v in services['db-init']['volumes'])
    assert 'ports' not in services['backend']  # D8: only the G7.4 web entry point is published.
    for name in ('db-init', 'backend'):
        assert services[name]['read_only'] is True and services[name]['cap_drop'] == ['ALL']


# Short-syntax volume: SOURCE:TARGET[:MODE]; SOURCE may be ${VAR:-default}, which itself contains ':'.
_MOUNT = re.compile(r'^(?P<source>\$\{[^}]*\}|[^:]+):(?P<target>/[^:]*)(?::(?P<mode>[a-z,]+))?$')
# The only bind source a teammate supplies outside Git (deploy/README.md section 3).
EXTERNAL_BIND_DEFAULTS = {'./data/DDInter'}


def _mounts(service):
    parsed = []
    for mount in service.get('volumes', []):
        match = _MOUNT.match(mount)
        assert match, f'unparsed volume {mount!r}'
        source = match['source']
        default = re.fullmatch(r'\$\{[A-Z0-9_]+:-([^}]*)\}', source)
        parsed.append({'source': source, 'host': default[1] if default else source,
                       'target': match['target'], 'mode': match['mode'] or 'rw'})
    return parsed


def _is_bind(mount):
    return mount['host'].startswith(('.', '/'))


def test_volume_parser_handles_variable_sources():
    db_init = _mounts({'volumes': ['${MSA_DDINTER_SOURCE_DIR:-./data/DDInter}:/srv/ddinter-source:ro']})[0]
    assert db_init == {'source': '${MSA_DDINTER_SOURCE_DIR:-./data/DDInter}', 'host': './data/DDInter',
                       'target': '/srv/ddinter-source', 'mode': 'ro'}
    assert _mounts({'volumes': ['rag_index:/app/data/rag/index']})[0]['mode'] == 'rw'


def test_no_mount_is_nested_under_a_read_only_bind_mount(compose):
    # G7.5 fresh clone: a volume under a read-only bind mount needs a mountpoint that Docker cannot
    # create when the host folder lacks it (untracked data/rag/index), so the backend never started.
    for name, service in compose['services'].items():
        mounts = _mounts(service)
        for parent in (m['target'] for m in mounts if _is_bind(m) and 'ro' in m['mode'].split(',')):
            nested = [m['target'] for m in mounts if m['target'].startswith(parent.rstrip('/') + '/')]
            assert not nested, (name, parent, nested)


def _tracked_files():
    """Tracked paths of this checkout; skips only where no Git checkout can exist (image or archive run)."""
    if shutil.which('git') is None or not (ROOT / '.git').exists():
        pytest.skip('no git checkout here (image or source-archive run); the native checkout run covers this')
    # safe.directory: a checkout mounted into a container belongs to another uid. Any other git error fails.
    out = subprocess.run(['git', '-c', 'safe.directory=*', '-C', str(ROOT), 'ls-files', '-z'],
                         capture_output=True, check=True).stdout
    return set(out.decode('utf-8').split('\0')) - {''}


def test_bind_mounted_host_paths_are_tracked(compose):
    # Teammates have only tracked files plus the documented DDInter folder.
    binds = [(name, m) for name, service in compose['services'].items() for m in _mounts(service) if _is_bind(m)]
    relative = [(name, m['host']) for name, m in binds]
    assert all(host.startswith('./') for _, host in relative), 'bind sources must be relative to the checkout'
    external = {host for _, host in relative if host in EXTERNAL_BIND_DEFAULTS}
    assert external <= EXTERNAL_BIND_DEFAULTS
    for name, m in binds:  # External folders must stay overridable and must not be required by default.
        if m['host'] in EXTERNAL_BIND_DEFAULTS:
            assert m['source'].startswith('${') and m['mode'] == 'ro', (name, m)
    for name, host in relative:  # Checks that need no Git: tracked inputs exist in this tree.
        if host not in EXTERNAL_BIND_DEFAULTS:
            assert (ROOT / host[2:]).exists(), (name, host)
    tracked = _tracked_files()
    for name, host in relative:
        if host in EXTERNAL_BIND_DEFAULTS:
            path = host[2:]
            assert not any(t == path or t.startswith(path + '/') for t in tracked), f'{host} must stay untracked'
            continue
        path = host[2:]
        assert path in tracked or any(t.startswith(path + '/') for t in tracked), (name, host)


def test_every_required_compose_variable_is_documented(compose):
    text = (ROOT / 'compose.yaml').read_text(encoding='utf-8')
    variables = set(re.findall(r'\$\{([A-Z0-9_]+)', text))
    example = {line.split('=', 1)[0] for line in (ROOT / '.env.example').read_text(encoding='utf-8').splitlines()
               if line and not line.startswith('#')}
    assert variables <= example, sorted(variables - example)


def test_db_init_image_stage_adds_only_the_initializer_and_pg18_client():
    dockerfile = (DEPLOY / 'backend.Dockerfile').read_text(encoding='utf-8')
    stage = dockerfile.split('FROM app AS db-init', 1)[1].split('\nFROM ', 1)[0]
    assert 'COPY deploy/db_init.py /app/deploy/db_init.py' in stage and "grep -q ' 18\\.'" in stage
    assert re.findall(r'^COPY .*', stage, re.M) == ['COPY --from=pg-client /opt/pgclient /opt/pgclient',
                                                    'COPY deploy/db_init.py /app/deploy/db_init.py']
    assert dockerfile.rstrip().endswith('FROM app AS runtime')
