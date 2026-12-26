"""G7.2: opt-in Ollama host allowlist and backend image build inputs (no Docker needed)."""
from pathlib import Path
import re

import httpx
import pytest

from module1_intake.nlp.understanding.providers import (LOOPBACK_HOSTS, InferenceCategory, InferenceError,
                                                        OllamaProvider, allowed_ollama_hosts)

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / 'deploy'
TEST_ONLY = {'coverage', 'pytest', 'pytest-cov', 'pytest-html', 'httpx2'}
# Build inputs exist in a checkout, not inside the image (tests mounted into a container).
build_inputs = pytest.mark.skipif(not (DEPLOY / 'backend.Dockerfile').is_file(), reason='Build inputs absent (image run)')


@pytest.fixture(autouse=True)
def _no_allowlist(monkeypatch):
    monkeypatch.delenv('NLP_OLLAMA_ALLOWED_HOSTS', raising=False)


# --- Ollama endpoint policy -------------------------------------------------------------

@pytest.mark.parametrize('url', ['http://127.0.0.1:11434', 'http://localhost:11434', 'http://[::1]:11434'])
def test_loopback_endpoints_stay_accepted_without_configuration(url):
    assert OllamaProvider('m', base_url=url).base_url == url


@pytest.mark.parametrize('url', ['http://host.docker.internal:11434', 'http://192.168.1.10:11434',
                                 'http://ollama:11434', 'http://localhost.evil.test:11434'])
def test_non_loopback_endpoints_are_rejected_by_default(url):
    with pytest.raises(ValueError, match='loopback'):
        OllamaProvider('m', base_url=url)


def test_configured_host_is_accepted_exactly(monkeypatch):
    monkeypatch.setenv('NLP_OLLAMA_ALLOWED_HOSTS', ' Host.Docker.Internal ')
    assert OllamaProvider('m', base_url='http://host.docker.internal:11434').base_url == 'http://host.docker.internal:11434'
    assert OllamaProvider('m', base_url='http://HOST.docker.internal:11434')  # URL hostnames are case-insensitive
    for url in ('http://docker.internal:11434', 'http://x.host.docker.internal:11434',
                'http://host.docker.internal.evil.test:11434', 'http://192.168.1.10:11434'):
        with pytest.raises(ValueError):
            OllamaProvider('m', base_url=url)


def test_allowlist_keeps_the_other_endpoint_rules(monkeypatch):
    monkeypatch.setenv('NLP_OLLAMA_ALLOWED_HOSTS', 'host.docker.internal')
    for url in ('https://host.docker.internal:11434', 'http://user:pw@host.docker.internal:11434',
                'http://host.docker.internal:11434/?q=1', 'http://host.docker.internal:11434/#f',
                'ftp://host.docker.internal'):
        with pytest.raises(ValueError):
            OllamaProvider('m', base_url=url)


@pytest.mark.parametrize('value', ['*', '*.internal', 'host.docker.internal:11434', 'http://host.docker.internal',
                                   'host.docker.internal/x', 'user@host', 'host_name', '-bad.example', 'a..b'])
def test_malformed_allowlist_is_rejected_as_a_whole(monkeypatch, value):
    monkeypatch.setenv('NLP_OLLAMA_ALLOWED_HOSTS', f'host.docker.internal,{value}')
    with pytest.raises(ValueError, match='NLP_OLLAMA_ALLOWED_HOSTS'):
        OllamaProvider('m', base_url='http://127.0.0.1:11434')


def test_allowlist_parsing():
    assert allowed_ollama_hosts('') == LOOPBACK_HOSTS
    assert allowed_ollama_hosts(' , ') == LOOPBACK_HOSTS
    assert allowed_ollama_hosts('host.docker.internal, ollama-host') == LOOPBACK_HOSTS | {'host.docker.internal', 'ollama-host'}


def test_http_client_ignores_proxies_and_redirects(monkeypatch):
    monkeypatch.setenv('NLP_OLLAMA_ALLOWED_HOSTS', 'host.docker.internal')
    monkeypatch.setenv('HTTP_PROXY', 'http://proxy.invalid:3128')
    provider = OllamaProvider('m', base_url='http://host.docker.internal:11434')
    client = provider._http()
    try:
        assert client.follow_redirects is False
        assert client._trust_env is False
        assert not client._mounts  # no proxy transport picked up from the environment
    finally:
        provider.close()


def test_redirect_responses_are_not_followed(monkeypatch):
    monkeypatch.setenv('NLP_OLLAMA_ALLOWED_HOSTS', 'host.docker.internal')
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(307, headers={'location': 'http://elsewhere.invalid/api/generate'})

    provider = OllamaProvider('m', base_url='http://host.docker.internal:11434', transport=httpx.MockTransport(handler))
    with pytest.raises(InferenceError) as raised:
        provider.warm_up(timeout=1)
    assert raised.value.category is InferenceCategory.HTTP_STATUS
    assert seen == ['http://host.docker.internal:11434/api/generate']


# --- Image build inputs ------------------------------------------------------------------

def _requirement_lines(path):
    return [line.strip() for line in path.read_text(encoding='utf-8').splitlines()
            if line.strip() and not line.lstrip().startswith('#')]


def _name(line):
    return re.split(r'[\[<>=!~ ]', line, maxsplit=1)[0].lower()


@build_inputs
def test_runtime_requirements_are_requirements_txt_without_test_packages():
    runtime = _requirement_lines(DEPLOY / 'requirements-runtime.in')
    full = _requirement_lines(ROOT / 'requirements.txt')
    expected = [line.replace('-r src/', '-r ../src/') for line in full if _name(line) not in TEST_ONLY]
    assert runtime == expected


def _locked(path):
    text = path.read_text(encoding='utf-8')
    entries = re.findall(r'^([a-z0-9][a-z0-9._-]*)==(\S+) \\\n((?:\s+--hash=sha256:[0-9a-f]{64}(?: \\)?\n)+)', text, re.M)
    names = re.findall(r'^([a-z0-9][a-z0-9._-]*)==', text, re.M)
    assert len(entries) == len(names), 'every pinned package carries sha256 hashes'
    return {name: version for name, version, _ in entries}


@build_inputs
def test_locks_are_hashed_consistent_and_match_validated_versions():
    runtime, test = _locked(DEPLOY / 'requirements-linux-py314.lock'), _locked(DEPLOY / 'requirements-linux-py314-test.lock')
    assert {'fastapi', 'uvicorn', 'faster-whisper', 'ctranslate2', 'psycopg-binary', 'pymupdf'} <= set(runtime)
    assert not {'pytest', 'pytest-html'} & set(runtime)
    assert {'pytest', 'pytest-html'} <= set(test)
    assert {name: test[name] for name in runtime} == runtime
    validated = dict(re.findall(r'^([A-Za-z0-9_.-]+)==(\S+)$', (DEPLOY / 'constraints-validated.txt').read_text(encoding='utf-8'), re.M))
    validated = {name.lower().replace('_', '-'): version for name, version in validated.items()}
    assert {name: version for name, version in runtime.items() if name in validated and validated[name] != version} == {}


@build_inputs
def test_dockerfile_pins_bases_and_runs_as_non_root():
    text = (DEPLOY / 'backend.Dockerfile').read_text(encoding='utf-8')
    images = re.findall(r'^ARG \w+_IMAGE=(\S+)$', text, re.M)
    assert images and all(re.search(r'@sha256:[0-9a-f]{64}$', image) for image in images)
    stages = re.findall(r'^FROM (\S+)(?: AS (\S+))?$', text, re.M)
    assert stages[-1][1] == 'runtime'  # the default build target is the production image
    assert all(source.startswith('${') or source in {'app'} for source, _ in stages)
    assert '--require-hashes' in text and '--only-binary=:all:' in text and 'npm ci' in text
    app = text.split('FROM ${PYTHON_IMAGE} AS app', 1)[1].split('FROM app AS test', 1)[0]
    assert re.search(r'^USER msa:msa$', app, re.M)
    assert '"--host", "0.0.0.0"' in app and '"--workers", "1"' in app
    copied = re.findall(r'^COPY (?!--from)(\S+)', text, re.M)
    assert not [path for path in copied if re.match(r'(tests|data|artifacts|\.env|apps/frontend)', path)]


@build_inputs
def test_build_context_is_restrictive():
    rules = _requirement_lines(ROOT / '.dockerignore')
    assert rules[0] == '*'
    admitted = [rule for rule in rules if rule.startswith('!')]
    assert admitted == ['!deploy/', '!apps/backend/api/', '!src/', '!db/', '!apps/frontend/']  # frontend: G7.4
    for rule in ('**/.env', '**/.env.*', '**/node_modules/', 'src/module1_intake/ocr/node/ocr/tessdata/', 'db/tests/'):
        assert rule in rules


@build_inputs
def test_deploy_files_are_lf_only():
    attributes = (ROOT / '.gitattributes').read_text(encoding='utf-8')
    assert '/deploy/** text eol=lf' in attributes and '/data/datasets/*.csv -text' in attributes
    for path in [*(p for p in DEPLOY.iterdir() if p.is_file()), ROOT / '.dockerignore']:
        assert b'\r' not in path.read_bytes(), path
