"""G4: model lifecycle, shared reference caches and request efficiency (no real Ollama/DB)."""
import json
import os
import threading
import time

import httpx
import pytest

from apps.backend.api import resources
from module1_intake.nlp.models import Medication, Understanding
from module1_intake.nlp.understanding.providers import (
    GENERATION_OPTIONS, InferenceCategory, InferenceError, OllamaProvider, understand)
from shared.resource_cache import FileStateCache, file_state
from tests.unit.test_nlp import FakeCore


@pytest.fixture(autouse=True)
def clean_resources(monkeypatch):
    for key in ('NLP_WARMUP', 'NLP_OLLAMA_KEEP_ALIVE', 'NLP_OLLAMA_COOLDOWN', 'NLP_OLLAMA_CONNECT_TIMEOUT'):
        monkeypatch.delenv(key, raising=False)
    resources.clear_caches()
    yield
    resources.clear_caches()


def chat_response(content):
    return httpx.Response(200, json={'done': True, 'done_reason': 'stop', 'message': {'content': content}})


def extraction(name='A'):
    return Understanding(medications=[Medication(name_raw=name, evidence_text=name)]).model_dump_json()


# -- shared.resource_cache ---------------------------------------------------------------------

def test_file_state_cache_builds_once_and_rebuilds_only_when_files_change(tmp_path):
    source = tmp_path / 'data.csv'
    source.write_text('v1', encoding='utf-8')
    cache, builds = FileStateCache(), []
    build = lambda: builds.append(source.read_text(encoding='utf-8')) or len(builds)
    assert cache.get('k', [source], build) == 1
    assert cache.get('k', [source], build) == 1 and builds == ['v1']
    source.write_text('v2 longer', encoding='utf-8')  # Size changes even within one mtime tick.
    assert cache.get('k', [source], build) == 2 and builds == ['v1', 'v2 longer']


def test_concurrent_first_requests_share_one_initialization(tmp_path):
    cache, builds, gate = FileStateCache(), [], threading.Barrier(8)

    def slow_build():
        builds.append(1)
        time.sleep(0.2)
        return object()

    def request():
        gate.wait()
        return cache.get('dataset', [tmp_path], slow_build)

    threads, results = [], []
    for _ in range(8):
        thread = threading.Thread(target=lambda: results.append(request()))
        threads.append(thread)
        thread.start()
    for thread in threads:
        thread.join()
    assert len(builds) == 1 and len({id(value) for value in results}) == 1


def test_failures_are_cached_for_the_same_files_and_retried_after_a_change(tmp_path):
    source = tmp_path / 'manifest.json'
    cache, attempts = FileStateCache(), []

    def build():
        attempts.append(1)
        if not source.exists():
            raise OSError('missing')
        return 'loaded'
    for _ in range(3):
        with pytest.raises(OSError):
            cache.get('k', [source], build)
    assert len(attempts) == 1
    source.write_text('{}', encoding='utf-8')
    assert cache.get('k', [source], build) == 'loaded' and len(attempts) == 2


def test_file_state_is_stat_only_and_covers_directory_files(tmp_path):
    (tmp_path / 'a.csv').write_text('x', encoding='utf-8')
    before = file_state([tmp_path, tmp_path / 'missing'])
    assert any(path.endswith('a.csv') for path, _, _ in before) and (str(tmp_path / 'missing'), None, None) in before
    (tmp_path / 'b.csv').write_text('y', encoding='utf-8')
    assert file_state([tmp_path]) != before


# -- reference dataset ----------------------------------------------------------------------------

def test_reference_dataset_is_verified_once_per_file_state(monkeypatch, tmp_path):
    index = tmp_path / 'official.sqlite'
    index.write_bytes(b'index')
    monkeypatch.setenv('MSA_DDINTER_INDEX', str(index))
    created = []

    class Dataset:
        def __init__(self):
            created.append(self)
    monkeypatch.setattr('module3_interactions.official_ddinter.dataset.OfficialDataset', Dataset)
    first = resources.reference_dataset()
    assert resources.reference_dataset() is first and len(created) == 1
    (tmp_path / 'ddinter_downloads_code_A.csv').write_text('changed', encoding='utf-8')
    assert resources.reference_dataset() is not first and len(created) == 2


def test_missing_reference_dataset_disables_assessment_without_rehashing(monkeypatch, tmp_path):
    monkeypatch.setenv('MSA_DDINTER_INDEX', str(tmp_path / 'official.sqlite'))
    attempts = []

    def broken():
        attempts.append(1)
        raise ValueError('Unified index schema/hash mismatch')
    monkeypatch.setattr('module3_interactions.official_ddinter.dataset.OfficialDataset', broken)
    assert resources.reference_dataset() is None and resources.reference_dataset() is None
    assert len(attempts) == 1


def test_shared_resources_hold_no_owner_or_session_state(monkeypatch):
    monkeypatch.setenv('NLP_OLLAMA_MODEL', 'qwen3.5:9b')
    provider, documents = resources.chat_resources()
    assert resources.chat_resources() == (provider, documents)
    for value in (provider, documents):
        names = set(vars(value))
        assert not names & {'repo', 'owner', 'workflow', 'conversation', 'question', 'answers', 'session'}


# -- model lifecycle ---------------------------------------------------------------------------

def test_keep_alive_and_load_options_are_identical_for_warm_up_and_requests():
    seen = []

    def handler(request):
        seen.append((request.url.path, json.loads(request.content)))
        if request.url.path == '/api/generate':
            return httpx.Response(200, json={'done': True, 'done_reason': 'load', 'load_duration': 2_500_000_000})
        return chat_response(extraction())
    provider = OllamaProvider('m', transport=httpx.MockTransport(handler))
    assert provider.warm_up() == {'load_s': 2.5} and provider.state == 'ready'
    assert understand(provider, 'A', {}).medications
    (warm_path, warm), (chat_path, chat) = seen
    assert (warm_path, chat_path) == ('/api/generate', '/api/chat')
    assert warm['prompt'] == '' and warm['keep_alive'] == chat['keep_alive'] == '30m'
    assert warm['options'] == chat['options'] == GENERATION_OPTIONS == {'temperature': 0, 'num_ctx': 16384}


@pytest.mark.parametrize('value,expected', [('1h', '1h'), ('300', 300), ('-1', -1), ('0', 0)])
def test_keep_alive_is_configurable(monkeypatch, value, expected):
    monkeypatch.setenv('NLP_OLLAMA_KEEP_ALIVE', value)
    assert OllamaProvider('m').keep_alive == expected


def test_invalid_keep_alive_is_rejected():
    with pytest.raises(ValueError):
        OllamaProvider('m', keep_alive='forever')


def test_one_pooled_http_client_is_reused_and_closed():
    provider = OllamaProvider('m', transport=httpx.MockTransport(lambda r: chat_response(extraction())))
    client = provider._http()
    understand(provider, 'A', {})
    understand(provider, 'A', {})
    assert provider._http() is client
    provider.close()
    assert client.is_closed and provider._http() is not client


def test_warm_up_failure_marks_the_model_unavailable_and_requests_fail_fast():
    calls = []

    def down(request):
        calls.append(request.url.path)
        raise httpx.ConnectError('refused', request=request)
    provider = OllamaProvider('m', transport=httpx.MockTransport(down), cooldown=30)
    with pytest.raises(InferenceError) as caught:
        provider.warm_up()
    assert caught.value.category == InferenceCategory.CONNECTIVITY and provider.state == 'unavailable'
    with pytest.raises(InferenceError):
        understand(provider, 'A', {})
    assert calls == ['/api/generate']  # No second wait for a server known to be down.


# -- request efficiency ------------------------------------------------------------------------

@pytest.mark.parametrize('error', [httpx.ConnectError, httpx.ReadTimeout])
def test_transport_failures_are_not_retried(error):
    calls = []

    def fail(request):
        calls.append(1)
        raise error('down', request=request)
    provider = OllamaProvider('m', transport=httpx.MockTransport(fail), cooldown=0)
    with pytest.raises(InferenceError) as caught:
        understand(provider, 'A', {}, attempts=2)
    assert len(calls) == 1 and len(caught.value.diagnostics) == 1


def test_model_output_failures_are_still_retried():
    responses = iter([chat_response('not json'), chat_response(extraction())])
    provider = OllamaProvider('m', transport=httpx.MockTransport(lambda r: next(responses)))
    assert understand(provider, 'A', {}, attempts=2).medications


def test_cooldown_expires_and_recovery_resets_state():
    state = {'up': False}

    def handler(request):
        if not state['up']:
            raise httpx.ConnectError('refused', request=request)
        return chat_response(extraction())
    provider = OllamaProvider('m', transport=httpx.MockTransport(handler), cooldown=0.2)
    with pytest.raises(InferenceError):
        understand(provider, 'A', {})
    state['up'] = True
    with pytest.raises(InferenceError):  # Still cooling down.
        understand(provider, 'A', {})
    time.sleep(0.25)
    assert understand(provider, 'A', {}).medications and provider.state == 'ready'


def test_extraction_schema_is_built_once():
    schemas = []

    def handler(request):
        schemas.append(json.loads(request.content)['format'])
        return chat_response(extraction())
    provider = OllamaProvider('m', transport=httpx.MockTransport(handler))
    understand(provider, 'A', {})
    understand(provider, 'A', {})
    assert schemas[0] == schemas[1] and 'dialogue_act' not in schemas[0]['properties']
    assert 'timing_slots_raw' not in schemas[0]['$defs']['Administration']['properties']


# -- warm-up orchestration ---------------------------------------------------------------------

def test_warm_up_is_opt_in():
    assert resources.start_warmup() is None and resources.warmup_status() == {'state': 'disabled'}


def test_warm_up_runs_in_background_and_reports_components(monkeypatch):
    monkeypatch.setenv('NLP_WARMUP', '1')
    release = threading.Event()

    class Provider:
        state = 'unknown'

        def warm_up(self):
            release.wait(5)
            self.state = 'ready'
    fake = Provider()
    monkeypatch.setattr(resources, 'provider', lambda: fake)
    monkeypatch.setattr(resources, '_warm_catalog', lambda: None)
    monkeypatch.setattr(resources, 'reference_dataset', lambda: None)
    monkeypatch.setattr(resources, '_warm_corpus', lambda: None)
    monkeypatch.setattr(resources, '_warm_products', lambda: None)
    started = time.perf_counter()
    thread = resources.start_warmup()
    assert time.perf_counter() - started < 0.5  # Startup never waits for the model.
    assert resources.warmup_status()['state'] == 'warming'
    release.set()
    thread.join(5)
    status = resources.warmup_status()
    assert status['state'] == 'ready' and set(status['components']) == {'model', 'catalog', 'dataset', 'corpus', 'products'}


def test_warm_up_failure_is_degraded_not_fatal(monkeypatch):
    monkeypatch.setenv('NLP_WARMUP', '1')

    class Provider:
        state = 'unknown'

        def warm_up(self):
            raise InferenceError(category=InferenceCategory.CONNECTIVITY)
    monkeypatch.setattr(resources, 'provider', lambda: Provider())
    for name in ('_warm_catalog', 'reference_dataset', '_warm_corpus', '_warm_products'):
        monkeypatch.setattr(resources, name, lambda: None)
    resources.start_warmup().join(5)
    status = resources.warmup_status()
    assert status['state'] == 'degraded'
    assert status['components']['model'] == {'ok': False, 's': status['components']['model']['s'], 'error': 'InferenceError'}


# -- catalog: per-request regex compilation removed ------------------------------------------

def _asked_ingredient_regex(keys, folded):
    """The pre-G4 expression (one compiled pattern per catalog key per request): the oracle."""
    import re
    return next((k for k in keys if ' ' not in k and len(k) >= 4
                 and re.search(rf'\bco (?:chua )?{re.escape(k)}\b', folded)), None)


def test_asked_ingredient_scan_matches_the_regex_definition():
    import random
    from module1_intake.nlp.qa_pipeline.catalog import asked_ingredient
    keys = ['paracetamol', 'chua', 'chuan', 'para', 'vitamin', 'vitamin.c', 'vitamin c', 'abc', 'b12_x',
            'acid 5%', '5%dex', 'ibuprofen', 'cafein', 'cafeine', 'ibuprofenx', 'co chua']
    words = ['co', 'chua', 'khong', 'thuoc', 'nay', 'paracetamol', 'paracetamolx', 'para', 'vitamin',
             'vitamin.c', 'vitamin_c', 'chuan', 'ibuprofen', 'cafeine', 'cafein', '5%dex', 'b12_x', 'xco', 'cochua', '.', '?']
    fixed = ['', 'co', 'co paracetamol', 'thuoc nay co chua paracetamol khong', 'co chua', 'co chuan khong',
             'co chua chuan', 'xco paracetamol', 'co paracetamolx', 'co vitamin.c', 'co vitamin.cx', 'co vitamin_c',
             'co co paracetamol', 'co 5%dex', 'co b12_x?', 'co cafeine', 'co cafein.', 'co  paracetamol']
    rng = random.Random(4)
    texts = fixed + [' '.join(rng.choice(words) for _ in range(rng.randint(1, 7))).replace(' .', '.')
                     for _ in range(3000)]
    for order in (keys, list(reversed(keys))):
        for text in texts:
            assert asked_ingredient(order, text) == _asked_ingredient_regex(order, text), (order[0], text)


# -- G4 finalization: unreachable server vs. slow generation -----------------------------------

def _provider(handler, **kw):
    return OllamaProvider('m', transport=httpx.MockTransport(handler), cooldown=30, **kw)


@pytest.mark.parametrize('error', [httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout])
def test_a_slow_generation_never_starts_the_provider_wide_cooldown(error):
    state = {'slow': True}

    def handler(request):
        if state['slow']:
            raise error('generation took too long', request=request)
        return chat_response(extraction())
    provider = _provider(handler)
    provider._record_success()
    with pytest.raises(InferenceError) as caught:
        understand(provider, 'A', {})
    assert caught.value.category == InferenceCategory.TIMEOUT  # Diagnostic contract unchanged.
    assert provider.state == 'ready' and provider._unavailable_until == 0.0
    state['slow'] = False
    assert understand(provider, 'A', {}).medications  # The next request is sent immediately.


@pytest.mark.parametrize('error', [httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadError])
def test_an_unreachable_server_starts_the_cooldown(error):
    calls = []

    def handler(request):
        calls.append(1)
        raise error('unreachable', request=request)
    provider = _provider(handler)
    for _ in range(3):
        with pytest.raises(InferenceError):
            understand(provider, 'A', {})
    assert provider.state == 'unavailable' and calls == [1]


def test_an_ollama_error_response_is_not_treated_as_unreachable():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(500, json={'error': 'internal'})
    provider = _provider(handler)
    for _ in range(2):
        with pytest.raises(InferenceError) as caught:
            understand(provider, 'A', {}, attempts=1)
    assert caught.value.category == InferenceCategory.HTTP_STATUS and calls == [1, 1]
    assert provider._unavailable_until == 0.0


def test_warm_up_timeout_leaves_availability_unknown_without_cooldown():
    provider = _provider(lambda request: (_ for _ in ()).throw(httpx.ReadTimeout('loading', request=request)))
    with pytest.raises(InferenceError):
        provider.warm_up(timeout=1)
    assert provider.state == 'unknown' and provider._unavailable_until == 0.0
    assert resources.assistant_state() in ('unknown', 'warming')


def test_assistant_state_is_only_set_by_real_model_outcomes(monkeypatch):
    """Deterministic answers never mark the model ready; only an Ollama response does."""
    from module1_intake.nlp.interfaces.application import ApplicationService, TurnRequest
    monkeypatch.setenv('NLP_OLLAMA_COOLDOWN', '0')
    shared = resources.provider()
    shared.transport = httpx.MockTransport(lambda request: pytest.fail('greeting must not call Ollama'))
    service = ApplicationService(FakeCore(), shared, documents=None)
    initial = service.start()
    service.send(TurnRequest(workflow_id=initial.workflow_id, revision=initial.revision, text='Xin chào'))
    assert shared.state == 'unknown' and resources.assistant_state() == 'unknown'


# -- G4 finalization: cancel and retry never processes or stores a turn twice -------------------

def _turn_service(responses):
    from module1_intake.nlp.interfaces.application import ApplicationService
    from module1_intake.nlp.understanding.providers import MockProvider
    core, provider = FakeCore(), MockProvider(responses)
    return core, provider, ApplicationService(core, provider)


def _user_messages(core):
    return [r for r in core.tables.get('conversation_messages', {}).values() if r['role'] == 'USER']


def test_resending_a_request_key_returns_the_processed_turn_without_writing_again():
    from uuid import uuid4
    from module1_intake.nlp.interfaces.application import TurnRequest
    core, provider, service = _turn_service([extraction('Panadol')])
    initial = service.start()
    turn = TurnRequest(workflow_id=initial.workflow_id, revision=initial.revision, request_key=uuid4(),
                       text='Tôi đang uống Panadol 500mg, mỗi sáng 1 viên.')
    first = service.send(turn)
    messages = deepcopy_rows(core)
    retried = service.send(turn)  # Same key, original (now stale) revision: the client never saw `first`.
    assert provider.calls == 1 and deepcopy_rows(core) == messages
    assert retried.revision == first.revision and retried.workflow_id == first.workflow_id
    assert [m['metadata']['request_key'] for m in _user_messages(core)] == [str(turn.request_key)]


def test_read_only_turns_are_deduplicated_too():
    """A side question does not change the revision, so only the key prevents a duplicate pair."""
    from uuid import uuid4
    from module1_intake.nlp.interfaces.application import TurnRequest
    core, provider, service = _turn_service([])
    initial = service.start()
    turn = TurnRequest(workflow_id=initial.workflow_id, revision=initial.revision, request_key=uuid4(), text='Xin chào')
    service.send(turn)
    count = len(core.tables['conversation_messages'])
    service.send(turn)
    assert len(core.tables['conversation_messages']) == count and len(_user_messages(core)) == 1
    other = TurnRequest(workflow_id=initial.workflow_id, revision=service.resume(initial.workflow_id).revision,
                        request_key=uuid4(), text='Xin chào')
    service.send(other)  # A new submission (new key) is a new turn.
    assert len(_user_messages(core)) == 2 and provider.calls == 0


def test_turns_without_a_request_key_keep_their_previous_behaviour():
    from module1_intake.nlp.interfaces.application import TurnRequest
    core, _, service = _turn_service([])
    initial = service.start()
    service.send(TurnRequest(workflow_id=initial.workflow_id, revision=initial.revision, text='Xin chào'))
    assert 'request_key' not in _user_messages(core)[0]['metadata']


def deepcopy_rows(core):
    import copy
    return copy.deepcopy(core.tables)
