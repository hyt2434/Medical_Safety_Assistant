"""G7.4: frontend image, nginx reverse proxy and full Compose wiring (static checks, no Docker needed)."""
import json
from pathlib import Path
import re

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / 'deploy'
pytestmark = pytest.mark.skipif(not (DEPLOY / 'frontend.Dockerfile').is_file(), reason='deploy/ absent (image run)')


@pytest.fixture(scope='module')
def nginx():
    text = (DEPLOY / 'nginx/nginx.conf').read_text(encoding='utf-8')
    return re.sub(r'#.*', '', text)  # Directives only.


@pytest.fixture(scope='module')
def compose():
    return yaml.safe_load((ROOT / 'compose.yaml').read_text(encoding='utf-8'))


def location(config, prefix):
    start = config.index('location ' + prefix)
    depth, i = 0, re.compile(r'\{[ \t]*\n').search(config, start).start()  # Block brace, not a regex {8}.
    for j in range(i, len(config)):
        depth += {'{': 1, '}': -1}.get(config[j], 0)
        if depth == 0:
            return config[start:j]
    raise AssertionError(prefix)


def size_mb(value):
    return float(value.rstrip('m'))


def test_frontend_image_is_multi_stage_pinned_and_unprivileged():
    dockerfile = (DEPLOY / 'frontend.Dockerfile').read_text(encoding='utf-8')
    backend = (DEPLOY / 'backend.Dockerfile').read_text(encoding='utf-8')
    node = re.search(r'ARG NODE_IMAGE=(\S+)', dockerfile)[1]
    assert node == re.search(r'ARG NODE_IMAGE=(\S+)', backend)[1]
    assert re.fullmatch(r'nginx:stable-alpine@sha256:[0-9a-f]{64}', re.search(r'ARG NGINX_IMAGE=(\S+)', dockerfile)[1])
    assert 'npm ci' in dockerfile and 'npm install' not in dockerfile and 'npm run build' in dockerfile
    runtime = dockerfile.split('AS runtime', 1)[1]
    assert re.findall(r'^COPY .*', runtime, re.M) == ['COPY deploy/nginx/nginx.conf /etc/nginx/nginx.conf',
                                                      'COPY --from=build /build/dist /usr/share/nginx/html']
    assert 'USER 101:101' in runtime and 'EXPOSE 8080' in runtime and 'HEALTHCHECK' in runtime


def test_frontend_calls_the_api_through_relative_urls_only():
    for path in (ROOT / 'apps/frontend/src').rglob('*.ts*'):
        text = path.read_text(encoding='utf-8')
        assert not re.search(r'https?://(127\.0\.0\.1|localhost|0\.0\.0\.0)(:\d+)?', text), path
    assert 'VITE_API' not in (ROOT / 'apps/frontend/src/api.ts').read_text(encoding='utf-8')


def test_api_proxy_keeps_paths_cookies_and_overwrites_forwarded_headers(nginx):
    api = location(nginx, '/api/')
    assert re.search(r'proxy_pass http://backend;', api)  # No URI part: the request path is preserved.
    assert 'proxy_set_header X-Forwarded-For $remote_addr;' in api and '$proxy_add_x_forwarded_for' not in nginx
    assert 'proxy_set_header Host $host;' in api and 'X-Forwarded-Proto $scheme' in api
    assert 'Cookie' not in api and 'Origin' not in api.replace('# Cookies, Origin', '')  # Never rewritten.
    assert 'server backend:8000 resolve;' in nginx and 'resolver 127.0.0.11' in nginx


def test_api_responses_are_never_cached_and_slow_inference_is_allowed(nginx):
    api = location(nginx, '/api/')
    assert 'add_header Cache-Control "no-store" always;' in api and 'proxy_cache off;' in api
    read = int(re.search(r'proxy_read_timeout (\d+)s;', api)[1])
    chat_ms = int(re.search(r'VITE_CHAT_TIMEOUT_MS\) \|\| ([\d_]+)', (ROOT / 'apps/frontend/src/IntakeWorkspace.tsx').read_text(encoding='utf-8'))[1].replace('_', ''))
    assert read * 1000 > chat_ms and read >= 300  # The proxy never ends a request the browser still waits for.
    assert 'no-store' in location(nginx, '@api_unavailable')


def test_upload_limit_admits_every_backend_limit(nginx):
    limit = size_mb(re.search(r'client_max_body_size (\d+m);', nginx)[1])
    body_limit = (ROOT / 'apps/backend/api/body_limit.py').read_text(encoding='utf-8')
    backend_max = max(int(n) for n in re.findall(r'(\d+) \* 1024 \* 1024', body_limit))
    assert limit > backend_max  # The backend's own JSON 413 answers every over-limit upload.


def test_static_caching_and_spa_fallback(nginx):
    hashed = location(nginx, '~ "^/assets/')
    assert 'immutable' in hashed and 'try_files $uri =404;' in hashed
    assert 'no-cache' in location(nginx, '/assets/ ') and 'try_files $uri =404;' in location(nginx, '/assets/ ')
    root = location(nginx, '/ {')
    assert 'try_files $uri /index.html;' in root and 'no-cache' in root
    assert re.search(r'log_format privacy [^;]*\$uri', nginx) and '$request ' not in nginx and '$args' not in nginx
    assert 'listen 8080;' in nginx and 'pid /tmp/nginx.pid;' in nginx


def test_only_the_frontend_is_published_and_only_on_loopback(compose):
    services = compose['services']
    published = {name: s['ports'] for name, s in services.items() if 'ports' in s}
    assert published == {'frontend': ['127.0.0.1:${TIEUBACH_HTTP_PORT:-8080}:8080']}
    assert compose['networks']['web'] == {'internal': True} and compose['networks']['db'] == {'internal': True}
    assert set(services['frontend']['networks']) == {'web', 'edge'}
    assert set(services['backend']['networks']) == {'db', 'web', 'egress'}
    assert all(name in ('backend', 'frontend') for name, s in services.items() if 'web' in s.get('networks', []))
    assert services['frontend']['depends_on'] == {'backend': {'condition': 'service_healthy'}}
    assert services['backend']['environment']['FORWARDED_ALLOW_IPS'] == '*'
    for name in ('frontend', 'backend', 'db-init'):
        assert services[name]['init'] is True and services[name]['read_only'] is True


def test_default_origins_match_the_published_port(compose):
    origins = compose['services']['backend']['environment']['AUTH_ALLOWED_ORIGINS']
    assert origins == '${AUTH_ALLOWED_ORIGINS:-http://127.0.0.1:8080,http://localhost:8080}'
    example = dict(line.split('=', 1) for line in (ROOT / '.env.example').read_text(encoding='utf-8').splitlines()
                   if line and not line.startswith('#'))
    assert example['TIEUBACH_HTTP_PORT'] == '8080'
    assert example['AUTH_ALLOWED_ORIGINS'] == 'http://127.0.0.1:8080,http://localhost:8080'


def test_logs_are_capped_and_query_strings_are_not_logged_by_the_backend(compose):
    for name, service in compose['services'].items():
        assert service['logging'] == {'driver': 'json-file', 'options': {'max-size': '10m', 'max-file': '3'}}, name
    dockerfile = (DEPLOY / 'backend.Dockerfile').read_text(encoding='utf-8')
    image_cmd = json.loads(re.search(r'^CMD (\[.*\])$', dockerfile, re.M)[1])  # The image's own exec-form CMD.
    assert compose['services']['backend']['command'] == image_cmd + ['--no-access-log']
