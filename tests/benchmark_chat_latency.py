"""Real Ollama/ASGI benchmark without writing application DB or corpus data.

Run before on baseline source, after on modified source (do not run concurrently):
  .venv/Scripts/python.exe tests/benchmark_chat_latency.py before
  .venv/Scripts/python.exe tests/benchmark_chat_latency.py after [group]
  .venv/Scripts/python.exe tests/benchmark_chat_latency.py matrix <label>   (BENCH_ROOT=<tree> for another tree)
  BENCH_CORE_DSN=<marked loopback test DB> .venv/Scripts/python.exe tests/benchmark_chat_latency.py stack|startup|concurrency|idle|cpu|provider-down <label>
The G4 modes (stack/startup/concurrency/idle) run the real FastAPI app and the real current_application
dependency against a marked isolated Core test DB (owner created and deleted by tests.db_cleanup) and a
throwaway Auth SQLite; only the session dependency is replaced.
Only %TEMP%/tieubach_chatbot_optimization/chat_latency_report.md (or $CHAT_LATENCY_REPORT) and, for
matrix, %TEMP%/tieubach_chatbot_optimization/bench/<label>.jsonl are written.
No prompts/responses are logged.
"""
import gzip
import json
import os
from pathlib import Path
import sys
import time
_T0 = time.perf_counter()  # Process-relative start for the startup benchmark (before app imports).
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
# BENCH_ROOT selects the implementation tree (e.g. the reconstructed pre-implementation code);
# test doubles (tests.unit.test_nlp.FakeCore) always come from this checkout.
TREE = Path(os.environ.get('BENCH_ROOT') or ROOT)
sys.path[:0] = [str(TREE), str(TREE / 'src'), str(ROOT)]
G4_MODES = ('stack', 'startup', 'startup-child', 'concurrency', 'idle', 'cpu', 'provider-down', 'paired', 'paired-child')


def _prepare_isolated_env():
    """Point the real app at a marked isolated Core test DB and a throwaway Auth SQLite.

    Runs before the app import so apps/backend/.env (dev databases) can never take effect.
    """
    import re
    import tempfile
    import psycopg
    from psycopg.conninfo import conninfo_to_dict
    dsn = os.environ.get('BENCH_CORE_DSN', '')
    params = conninfo_to_dict(dsn) if dsn else {}
    if params.get('host') not in ('127.0.0.1', 'localhost', '::1') or \
            not re.fullmatch(r'msa_core_test_v4[a-z0-9]*checks', params.get('dbname', '')):
        sys.exit('BENCH_CORE_DSN must name a loopback msa_core_test_v4*checks database')
    with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as db:
        marker = db.execute("SELECT shobj_description(oid,'pg_database') FROM pg_database "
                            "WHERE datname=current_database()").fetchone()[0]
    if marker != 'Medication Safety Assistant Core V4 isolated test':
        sys.exit('BENCH_CORE_DSN is not a marked isolated Core test database')
    auth = Path(tempfile.gettempdir()) / 'tieubach_chatbot_optimization' / 'bench' / f'auth-{os.getpid()}.sqlite'
    auth.parent.mkdir(parents=True, exist_ok=True)
    os.environ.update(CORE_DB_DSN=dsn, AUTH_DATABASE_URL='', DATABASE_URL='', DB_HOST='',
                      AUTH_DB_PATH=str(auth), AUTH_SEED_DEMO='0', AUTH_ENV='test')


if len(sys.argv) > 1 and sys.argv[1] in G4_MODES:
    _prepare_isolated_env()
from fastapi.testclient import TestClient
import httpx
from apps.backend.api.app import app
from apps.backend.api.routes.intake import current_application
from module1_intake.nlp.interfaces.application import ApplicationService
from module1_intake.nlp.understanding.providers import OllamaProvider
from module1_intake.nlp.qa_pipeline.composition import GroundedComposer
from tests.unit.test_nlp import FakeCore
_T_IMPORTED = time.perf_counter()

PHASES = {'detect': 'routing', 'infer': 'extraction', '_search_terms': 'translation',
          '_load': 'index_load', 'retrieve': 'retrieval', '_documents': 'composition',
          'validate_understanding': 'validation', 'align_medication_evidence': 'validation'}
QUERIES = [('greeting', 'Xin chào, bạn giúp được gì?'),
           ('intake', 'Tôi đang uống Panadol 500mg, dạng viên nén, mỗi sáng 1 viên.'),
           ('rag', 'Theo MedlinePlus, suy giáp là gì và có những triệu chứng nào?')]


def run(label):
    model = os.environ.get('NLP_OLLAMA_MODEL', 'qwen3.5:9b')
    samples = []
    original_send = httpx.Client.send
    original_gzip = gzip.open

    def readonly_gzip(path, mode='rb', *args, **kwargs):
        if any(c in mode for c in 'wax'):
            raise OSError('Benchmark forbids corpus cache writes')
        return original_gzip(path, mode, *args, **kwargs)

    for group, text in QUERIES:
        if len(sys.argv) > 2 and group != sys.argv[2]:
            continue
        for state in ('cold', 'warm'):
            for repeat in range(3):
                if state == 'cold':
                    with httpx.Client(trust_env=False, timeout=30) as ctl:
                        ctl.post('http://127.0.0.1:11434/api/generate', json={'model': model, 'keep_alive': 0}).raise_for_status()
                sample = dict(group=group, state=state, repeat=repeat + 1, phases={}, calls=[])
                stack = {}

                def profile(frame, event, arg):
                    name = frame.f_code.co_name
                    filename = frame.f_code.co_filename.replace('\\', '/')
                    if '/module1_intake/nlp/' not in filename or name not in PHASES:
                        return
                    if event == 'call':
                        stack[id(frame)] = time.perf_counter()
                    elif event == 'return' and id(frame) in stack:
                        key = PHASES[name]
                        sample['phases'][key] = sample['phases'].get(key, 0) + time.perf_counter() - stack.pop(id(frame))

                def send(client, request, **kwargs):
                    if request.url.path != '/api/chat':
                        return original_send(client, request, **kwargs)
                    payload = json.loads(request.content)
                    props = payload.get('format', {}).get('properties', {})
                    role = ('translation' if 'english_query' in props else 'verification' if 'supported' in props
                            else 'generation' if 'statements' in props or 'fact_ids' in props else 'extraction')
                    call = dict(role=role)
                    start = time.perf_counter()
                    try:
                        response = original_send(client, request, **kwargs)
                        call['http_status'] = response.status_code
                        body = response.json()
                        for key in ('load_duration', 'prompt_eval_duration', 'eval_duration', 'total_duration',
                                    'prompt_eval_count', 'eval_count', 'done_reason'):
                            if isinstance(body.get(key), (int, float, str)):
                                call[key] = body[key]
                        return response
                    except httpx.TimeoutException:
                        call['timeout'] = True
                        raise
                    finally:
                        call['wall_s'] = time.perf_counter() - start
                        sample['calls'].append(call)

                # TestClient lifespan must not run: it migrates/seeds the real Auth DB.
                with patch.object(httpx.Client, 'send', send), patch.object(gzip, 'open', readonly_gzip):
                    client = TestClient(app, raise_server_exceptions=False)
                    # One repository instance per turn, with start outside the timed HTTP turn.
                    repo = FakeCore()
                    provider = OllamaProvider(model)
                    if label == 'before':
                        service = ApplicationService(repo, provider, composer=GroundedComposer())
                    else:
                        from apps.backend.api.routes.intake import chat_resources
                        provider, documents = chat_resources()
                        service = ApplicationService(repo, provider, composer=GroundedComposer(provider), documents=documents)
                    initial = service.start()
                    def existing():
                        sys.setprofile(profile)
                        try:
                            yield service
                        finally:
                            sys.setprofile(None)
                    app.dependency_overrides[current_application] = existing
                    start = time.perf_counter()
                    response = client.post('/api/v1/intake/messages', headers={'Origin': 'http://127.0.0.1:5173'},
                        json={'workflow_id': str(initial.workflow_id), 'revision': initial.revision, 'text': text})
                    sample['e2e_s'] = time.perf_counter() - start
                    sample['http_status'] = response.status_code
                    body = response.json()
                    sample['intents'] = body.get('active_intents', [])
                    sample['entries'] = len(body.get('entries', []))
                    sample['error_code'] = body.get('error_code')
                    sample['qa'] = [{k: q.get(k) for k in ('status', 'coverage', 'composition')} for q in body.get('qa_results', [])]
                    client.close()
                app.dependency_overrides.clear()
                samples.append(sample)
                print(json.dumps(sample), flush=True)
    import tempfile
    path = Path(os.environ.get('CHAT_LATENCY_REPORT') or
                Path(tempfile.gettempdir()) / 'tieubach_chatbot_optimization' / 'chat_latency_report.md')
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as stream:
        stream.write('\n## ' + label + '\n\n```json\n' + json.dumps(samples, indent=2) + '\n```\n')


# --- Matrix benchmark (G3 verification) ---------------------------------------------------
# Identical inputs for every implementation tree. Setup turns are untimed.
MATRIX = [
    ('greeting', [], 'Xin chào, bạn giúp được gì?'),
    ('lookup', [], 'Panadol Extra là thuốc gì?'),
    ('indication', [], 'Dotidin 10 dùng để làm gì?'),
    ('interaction', [], 'Ibuprofen với aspirin có tương tác không?'),
    ('extraction', [], 'Tôi đang uống Panadol 500mg, dạng viên nén, mỗi sáng 1 viên.'),
    ('followup', ['Panadol Extra là thuốc gì?'], 'Thuốc này có hoạt chất gì?'),
    ('emergency', [], 'Tôi lỡ uống 20 viên paracetamol 500mg'),
    ('med_class', [], 'Thuốc kháng sinh dùng để làm gì?'),
    ('rag', [], 'Theo MedlinePlus, suy giáp là gì và có những triệu chứng nào?'),
    ('failure_provider_down', [], 'Tôi đang uống Augmentin 625mg, dạng viên nén, ngày 2 lần.'),
]


class ResourceSampler:
    """Samples GPU memory (nvidia-smi) and Ollama/benchmark process working sets every ~0.5 s."""
    def __init__(self):
        import threading
        self.peak_vram = self.peak_ollama = self.peak_self = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    @staticmethod
    def snapshot():
        import csv as _csv, io as _io, subprocess
        vram = ollama = own = 0
        try:
            out = subprocess.run(['nvidia-smi', '--query-gpu=memory.used', '--format=csv,noheader,nounits'],
                                 capture_output=True, text=True, timeout=5).stdout
            vram = sum(int(x) for x in out.split() if x.strip().isdigit())
        except (OSError, subprocess.SubprocessError):
            pass
        try:
            out = subprocess.run(['tasklist', '/FO', 'CSV', '/NH'], capture_output=True, text=True, timeout=5).stdout
            for row in _csv.reader(_io.StringIO(out)):
                if len(row) >= 5:
                    kib = int(''.join(ch for ch in row[4] if ch.isdigit()) or 0)
                    if row[0].lower().startswith(('ollama', 'llama')):
                        ollama += kib
                    if row[1] == str(os.getpid()):
                        own = kib
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
        return vram, ollama // 1024, own // 1024

    def _loop(self):
        while not self._stop.is_set():
            vram, ollama, own = self.snapshot()
            self.peak_vram, self.peak_ollama = max(self.peak_vram, vram), max(self.peak_ollama, ollama)
            self.peak_self = max(self.peak_self, own)
            self._stop.wait(0.5)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join(timeout=10)


def matrix(label, cold=3, warm=5):
    import inspect
    import tempfile
    from apps.backend.api.routes import intake as routes
    model = os.environ.get('NLP_OLLAMA_MODEL', 'qwen3.5:9b')
    out = Path(tempfile.gettempdir()) / 'tieubach_chatbot_optimization' / 'bench' / f'{label}.jsonl'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text('', encoding='utf-8')
    original_send = httpx.Client.send
    supports_catalog = 'catalog' in inspect.signature(ApplicationService.__init__).parameters
    meta = {'label': label, 'tree': str(TREE), 'model': model, 'supports_catalog': supports_catalog,
            'baseline_resources': dict(zip(('vram_mib', 'ollama_mib', 'self_mib'), ResourceSampler.snapshot()))}
    catalog = None
    if supports_catalog:
        from module1_intake.nlp.qa_pipeline.catalog import snapshot_lookup
        catalog = snapshot_lookup()
        started = time.perf_counter()
        meta['catalog_products'] = len(catalog.index.products)  # First access loads and caches the index.
        meta['catalog_load_s'] = round(time.perf_counter() - started, 3)
        meta['indication_status'] = getattr(catalog.index, 'indication_status', None)
        lookups = []
        for _ in range(50):
            for q in ('Panadol Extra là thuốc gì?', 'panadon là thuốc gì', 'Tôi đang uống Augmentin 625mg mỗi ngày'):
                t = time.perf_counter(); m = catalog.mentions(q); (catalog.suggestions(q) if not m else None)
                lookups.append((time.perf_counter() - t) * 1000)
        lookups.sort()
        meta['catalog_mention_ms'] = {'n': len(lookups), 'p50': round(lookups[len(lookups) // 2], 4),
                                      'p95': round(lookups[int(len(lookups) * .95)], 4)}
    with out.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps({'meta': meta}, ensure_ascii=False) + '\n')
    provider, documents = routes.chat_resources()
    try:  # Same optional reference dataset the production route passes.
        from module3_interactions.official_ddinter.dataset import OfficialDataset
        dataset = OfficialDataset()
    except (OSError, ValueError, KeyError):
        dataset = None
    meta_ds = dataset is not None
    down = OllamaProvider(model, base_url='http://127.0.0.1:9', timeout=5)
    for group, setup, text in MATRIX:
        if len(sys.argv) > 3 and group not in sys.argv[3].split(','):
            continue
        for state, count in (('cold', cold), ('warm', warm)):
            for repeat in range(count):
                if state == 'cold':
                    with httpx.Client(trust_env=False, timeout=30) as ctl:
                        ctl.post('http://127.0.0.1:11434/api/generate', json={'model': model, 'keep_alive': 0}).raise_for_status()
                    time.sleep(1)
                active = down if group.startswith('failure') else provider
                kwargs = dict(composer=GroundedComposer(active), documents=documents, dataset=dataset,
                              dataset_build=os.environ.get('CORE_REFERENCE_BUILD'))
                if supports_catalog:
                    kwargs['catalog'] = catalog
                service = ApplicationService(FakeCore(), active, **kwargs)
                response = service.start()
                for turn in setup:  # Untimed setup turns.
                    from module1_intake.nlp.interfaces.application import TurnRequest
                    response = service.send(TurnRequest(workflow_id=response.workflow_id, revision=response.revision, text=turn))
                sample = dict(group=group, state=state, repeat=repeat + 1, dataset=meta_ds, calls=[])

                def send(client, request, **kw):
                    if request.url.path != '/api/chat':
                        return original_send(client, request, **kw)
                    payload = json.loads(request.content)
                    props = payload.get('format', {}).get('properties', {})
                    call = dict(role='translation' if 'english_query' in props else 'verification' if 'supported' in props
                                else 'generation' if 'statements' in props or 'fact_ids' in props else 'extraction')
                    start = time.perf_counter()
                    try:
                        result = original_send(client, request, **kw)
                        call['http_status'] = result.status_code
                        body = result.json()
                        for key in ('load_duration', 'prompt_eval_duration', 'eval_duration', 'total_duration',
                                    'prompt_eval_count', 'eval_count', 'done_reason'):
                            if isinstance(body.get(key), (int, float, str)):
                                call[key] = body[key]
                        return result
                    except httpx.HTTPError as error:
                        call['error'] = type(error).__name__
                        raise
                    finally:
                        call['wall_s'] = time.perf_counter() - start
                        sample['calls'].append(call)

                def existing():
                    yield service
                app.dependency_overrides[routes.current_application] = existing
                with patch.object(httpx.Client, 'send', send), ResourceSampler() as sampler:
                    client = TestClient(app, raise_server_exceptions=False)
                    started = time.perf_counter()
                    reply = client.post('/api/v1/intake/messages', headers={'Origin': 'http://127.0.0.1:5173'},
                        json={'workflow_id': str(response.workflow_id), 'revision': response.revision, 'text': text})
                    sample['e2e_s'] = time.perf_counter() - started
                    client.close()
                app.dependency_overrides.clear()
                body = reply.json() if reply.headers.get('content-type', '').startswith('application/json') else {}
                model_s = sum(c['wall_s'] for c in sample['calls'])
                sample.update(http_status=reply.status_code, route=body.get('route'), llm_calls=len(sample['calls']),
                              model_s=model_s, app_s=sample['e2e_s'] - model_s, entries=len(body.get('entries', [])),
                              error_code=body.get('error_code'), reply_chars=len(body.get('assistant_message') or ''),
                              peak_vram_mib=sampler.peak_vram, peak_ollama_mib=sampler.peak_ollama,
                              peak_self_mib=sampler.peak_self,
                              qa=[{k: q.get(k) for k in ('status', 'coverage', 'composition')} for q in body.get('qa_results', [])])
                with out.open('a', encoding='utf-8') as stream:
                    stream.write(json.dumps(sample, ensure_ascii=False) + '\n')
                print(group, state, repeat + 1, round(sample['e2e_s'], 2), 'calls', len(sample['calls']), flush=True)


# --- G4 verification: real app + real dependency, startup and concurrency --------------------
# Identical procedure for every tree (BENCH_ROOT). Inputs are a subset of MATRIX.
STACK = [(group, setup, text) for group, setup, text in MATRIX
         if group in ('greeting', 'lookup', 'emergency', 'followup', 'extraction', 'rag')]
DETERMINISTIC = ('greeting', 'lookup', 'emergency', 'followup')
ORIGIN = {'Origin': 'http://127.0.0.1:5173'}


def _out(label):
    import tempfile
    out = Path(tempfile.gettempdir()) / 'tieubach_chatbot_optimization' / 'bench' / f'{label}.jsonl'
    out.parent.mkdir(parents=True, exist_ok=True)
    return out


def _write(label, record, *, reset=False):
    out = _out(label)
    with out.open('w' if reset else 'a', encoding='utf-8') as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + '\n')


def _unload_model(model):
    with httpx.Client(trust_env=False, timeout=30) as ctl:
        ctl.post('http://127.0.0.1:11434/api/generate', json={'model': model, 'keep_alive': 0}).raise_for_status()
    time.sleep(2)


def _loaded_models():
    with httpx.Client(trust_env=False, timeout=10) as ctl:
        return [{k: m.get(k) for k in ('name', 'expires_at', 'size_vram', 'context_length')}
                for m in ctl.get('http://127.0.0.1:11434/api/ps').json().get('models', [])]


class CallRecorder:
    """Records Ollama calls (role, timings, token counts); never prompts or responses."""
    def __init__(self):
        import threading
        self.calls, self.warmups, self._lock = [], [], threading.Lock()
        self._original = httpx.Client.send

    def mark(self):
        with self._lock:
            return len(self.calls)

    def since(self, mark):
        with self._lock:
            return list(self.calls[mark:])

    def __enter__(self):
        recorder = self

        def send(client, request, **kw):
            path = request.url.path
            if path not in ('/api/chat', '/api/generate') or request.url.port != 11434:
                return recorder._original(client, request, **kw)
            payload = json.loads(request.content or b'{}')
            if path == '/api/generate':
                call = dict(role='warmup' if payload.get('keep_alive') != 0 else 'unload',
                            keep_alive=payload.get('keep_alive'), num_ctx=(payload.get('options') or {}).get('num_ctx'))
            else:
                props = payload.get('format', {}).get('properties', {})
                call = dict(role='translation' if 'english_query' in props else 'verification' if 'supported' in props
                            else 'generation' if 'statements' in props or 'fact_ids' in props else 'extraction',
                            keep_alive=payload.get('keep_alive'), num_ctx=(payload.get('options') or {}).get('num_ctx'))
            start = time.perf_counter()
            try:
                result = recorder._original(client, request, **kw)
                call['http_status'] = result.status_code
                try:
                    body = result.json()
                except ValueError:
                    body = {}
                for key in ('load_duration', 'prompt_eval_duration', 'eval_duration', 'total_duration',
                            'prompt_eval_count', 'eval_count', 'done_reason'):
                    if isinstance(body.get(key), (int, float, str)):
                        call[key] = body[key]
                return result
            except httpx.HTTPError as error:
                call['error'] = type(error).__name__
                raise
            finally:
                call['wall_s'] = time.perf_counter() - start
                call['t'] = time.perf_counter() - _T0
                if call['role'] != 'unload':
                    with recorder._lock:
                        (recorder.warmups if call['role'] == 'warmup' else recorder.calls).append(call)

        self._patch = patch.object(httpx.Client, 'send', send)
        self._patch.__enter__()
        return self

    def __exit__(self, *exc):
        self._patch.__exit__(*exc)


class InitCounter:
    """Counts expensive shared initializations (dataset hash verification, catalog and corpus loads)."""
    def __init__(self):
        import threading
        self.counts, self.seconds, self._lock, self._patches = {}, {}, threading.Lock(), []

    def _wrap(self, owner, name, key):
        original = getattr(owner, name)
        counter = self

        def wrapper(*args, **kwargs):
            start = time.perf_counter()
            try:
                return original(*args, **kwargs)
            finally:
                with counter._lock:
                    counter.counts[key] = counter.counts.get(key, 0) + 1
                    counter.seconds[key] = counter.seconds.get(key, 0) + time.perf_counter() - start
        self._patches.append(patch.object(owner, name, wrapper))

    def __enter__(self):
        from module3_interactions.official_ddinter.dataset import OfficialDataset
        from module1_intake.nlp.qa_pipeline import catalog as catalog_module
        from module1_intake.nlp.qa_pipeline.rag.documents import LocalDocumentRetriever
        self._wrap(OfficialDataset, '__init__', 'official_dataset_init')
        original_from_snapshot = catalog_module.CatalogIndex.from_snapshot
        counter = self

        def from_snapshot(*args, **kwargs):
            start = time.perf_counter()
            try:
                return original_from_snapshot(*args, **kwargs)
            finally:
                with counter._lock:
                    counter.counts['catalog_index_load'] = counter.counts.get('catalog_index_load', 0) + 1
                    counter.seconds['catalog_index_load'] = counter.seconds.get('catalog_index_load', 0) + time.perf_counter() - start
        self._patches.append(patch.object(catalog_module.CatalogIndex, 'from_snapshot', staticmethod(from_snapshot)))
        original_once = LocalDocumentRetriever._load_once

        def load_once(retriever):
            empty = retriever.passages is None
            start = time.perf_counter()
            try:
                return original_once(retriever)
            finally:
                if empty and retriever.passages is not None:
                    with counter._lock:
                        counter.counts['corpus_load'] = counter.counts.get('corpus_load', 0) + 1
                        counter.seconds['corpus_load'] = counter.seconds.get('corpus_load', 0) + time.perf_counter() - start
        self._patches.append(patch.object(LocalDocumentRetriever, '_load_once', load_once))
        for item in self._patches:
            item.__enter__()
        return self

    def __exit__(self, *exc):
        for item in reversed(self._patches):
            item.__exit__(*exc)

    def snapshot(self):
        with self._lock:
            return {'counts': dict(self.counts), 'seconds': {k: round(v, 3) for k, v in self.seconds.items()}}


def _warmup_status():
    try:
        from apps.backend.api.resources import warmup_status
    except ImportError:
        return None
    return warmup_status()


class _StackClient:
    """Real app (lifespan included) and real current_application; Auth session replaced only."""
    def __init__(self, lifespan=True):
        self.lifespan = lifespan

    def __enter__(self):
        import inspect
        import psycopg
        from apps.backend.api.routes import intake as routes
        from tests.db_cleanup import isolated_core_owner
        self._db = psycopg.connect(os.environ['CORE_DB_DSN'], autocommit=True)
        self._owner_cm = isolated_core_owner(self._db)
        self.owner = self._owner_cm.__enter__()
        dependency = inspect.signature(routes.current_application).parameters['session'].default.dependency
        session = {'account': {'id': str(self.owner)}, 'contextPermissions': ['patient.workspace'],
                   'activeContext': 'patient'}
        app.dependency_overrides[dependency] = lambda: session
        self.client = TestClient(app, raise_server_exceptions=False)
        started = time.perf_counter()
        if self.lifespan:
            self.client.__enter__()
        self.lifespan_s = time.perf_counter() - started
        self.lifespan_t = time.perf_counter() - _T0
        return self

    def turn(self, text, setup=()):
        workflow = self.client.post('/api/v1/intake/workflows', headers=ORIGIN, json={})
        body = workflow.json()
        for item in setup:
            body = self.client.post('/api/v1/intake/messages', headers=ORIGIN, json={
                'workflow_id': body['workflow_id'], 'revision': body['revision'], 'text': item}).json()
        started = time.perf_counter()
        reply = self.client.post('/api/v1/intake/messages', headers=ORIGIN, json={
            'workflow_id': body['workflow_id'], 'revision': body['revision'], 'text': text})
        elapsed = time.perf_counter() - started
        data = reply.json() if reply.headers.get('content-type', '').startswith('application/json') else {}
        return elapsed, reply.status_code, data

    def __exit__(self, *exc):
        try:
            if self.lifespan:
                self.client.__exit__(*exc)
            else:
                self.client.close()
        finally:
            app.dependency_overrides.clear()
            self._owner_cm.__exit__(None, None, None)
            self._db.close()


def _summary(values):
    values = sorted(values)
    if not values:
        return None
    pick = lambda q: values[min(len(values) - 1, int(round(q * (len(values) - 1))))]
    return {'n': len(values), 'median': round(pick(.5), 4), 'p95': round(pick(.95), 4),
            'min': round(values[0], 4), 'max': round(values[-1], 4)}


def _sample(group, state, repeat, elapsed, status, body, calls):
    return dict(group=group, state=state, repeat=repeat, e2e_s=elapsed, http_status=status,
                route=body.get('route'), error_code=body.get('error_code'), entries=len(body.get('entries', [])),
                llm_calls=len(calls), model_s=sum(c['wall_s'] for c in calls), calls=calls,
                qa=[{k: q.get(k) for k in ('status', 'coverage', 'composition')} for q in body.get('qa_results', [])])


def stack(label):
    """Warm latency through the real request path, including the per-request dependency."""
    model = os.environ.get('NLP_OLLAMA_MODEL', 'qwen3.5:9b')
    warm_det, warm_llm = int(os.environ.get('BENCH_WARM_DET', 20)), int(os.environ.get('BENCH_WARM', 5))
    _write(label, {'meta': {'mode': 'stack', 'label': label, 'tree': str(TREE), 'model': model,
                            'env': {k: os.environ.get(k) for k in ('NLP_WARMUP', 'NLP_OLLAMA_KEEP_ALIVE')},
                            'baseline_resources': dict(zip(('vram_mib', 'ollama_mib', 'self_mib'), ResourceSampler.snapshot()))}},
           reset=True)
    with CallRecorder() as recorder, InitCounter() as counter, _StackClient() as stack_client:
        for group, setup, text in STACK:  # Untimed priming: model loaded, caches populated.
            stack_client.turn(text, setup)
        _write(label, {'primed': counter.snapshot(), 'models': _loaded_models()})
        for group, setup, text in STACK:
            for repeat in range(warm_det if group in DETERMINISTIC else warm_llm):
                with ResourceSampler() as sampler:
                    mark = recorder.mark()
                    elapsed, status, body = stack_client.turn(text, setup)
                record = _sample(group, 'warm', repeat + 1, elapsed, status, body, recorder.since(mark))
                record.update(peak_vram_mib=sampler.peak_vram, peak_ollama_mib=sampler.peak_ollama,
                              peak_self_mib=sampler.peak_self)
                _write(label, record)
                print(group, 'warm', repeat + 1, round(elapsed, 3), 'calls', record['llm_calls'], flush=True)
        _write(label, {'final': counter.snapshot(), 'models': _loaded_models(),
                       'resources': dict(zip(('vram_mib', 'ollama_mib', 'self_mib'), ResourceSampler.snapshot()))})


def startup(label):
    """Fresh process per trial, model unloaded first: import, lifespan, first and warm requests."""
    import subprocess
    model = os.environ.get('NLP_OLLAMA_MODEL', 'qwen3.5:9b')
    trials = int(os.environ.get('BENCH_TRIALS', 3))
    variant = os.environ.get('BENCH_VARIANT', 'immediate')
    _write(label, {'meta': {'mode': 'startup', 'label': label, 'tree': str(TREE), 'model': model, 'variant': variant,
                            'env': {k: os.environ.get(k) for k in ('NLP_WARMUP', 'NLP_OLLAMA_KEEP_ALIVE')}}}, reset=True)
    for trial in range(trials):
        _unload_model(model)
        started = time.perf_counter()
        child = subprocess.run([sys.executable, __file__, 'startup-child', label], capture_output=True, text=True,
                               encoding='utf-8', env=os.environ.copy(), timeout=900)
        wall = time.perf_counter() - started
        line = next((l for l in reversed(child.stdout.splitlines()) if l.startswith('{')), None)
        record = json.loads(line) if line else {'error': child.stderr[-1500:]}
        record.update(trial=trial + 1, process_wall_s=round(wall, 3), returncode=child.returncode)
        _write(label, record)
        print('trial', trial + 1, json.dumps({k: record.get(k) for k in (
            'import_s', 'lifespan_s', 'ready_s', 'first_det_s', 'first_llm_s', 'warm_llm_s')}), flush=True)


def startup_child(label):
    variant = os.environ.get('BENCH_VARIANT', 'immediate')
    record = {'variant': variant, 'import_s': round(_T_IMPORTED - _T0, 3)}
    greeting = next(text for group, _, text in MATRIX if group == 'greeting')
    extraction = next(text for group, _, text in MATRIX if group == 'extraction')
    with CallRecorder() as recorder, InitCounter() as counter, ResourceSampler() as sampler, _StackClient() as stack_client:
        record['lifespan_s'] = round(stack_client.lifespan_s, 3)
        record['after_startup_self_mib'] = ResourceSampler.snapshot()[2]
        if variant == 'ready':
            status, deadline = _warmup_status(), time.perf_counter() + 300
            while status is not None and status.get('state') in ('pending', 'warming') and time.perf_counter() < deadline:
                time.sleep(0.1)
                status = _warmup_status()
            record['ready_s'] = round(time.perf_counter() - _T0 - stack_client.lifespan_t, 3) if status else None
            record['warmup'] = status
        for key, text in (('first_det', greeting), ('first_llm', extraction), ('warm_llm', extraction)):
            mark = recorder.mark()
            elapsed, status_code, body = stack_client.turn(text)
            calls = recorder.since(mark)
            record[key + '_s'] = round(elapsed, 3)
            record[key + '_detail'] = {'http_status': status_code, 'route': body.get('route'), 'error_code': body.get('error_code'),
                                       'entries': len(body.get('entries', [])), 'calls': calls}
        record['warmup_calls'] = recorder.warmups
        record['warmup_final'] = _warmup_status()
        record['init'] = counter.snapshot()
        record['peak_vram_mib'], record['peak_self_mib'] = sampler.peak_vram, sampler.peak_self
        record['models'] = _loaded_models()
    print(json.dumps(record, ensure_ascii=False, default=str), flush=True)


def concurrency(label):
    """Concurrent first requests (duplicate initialization), warm deterministic load, concurrent LLM turns."""
    from concurrent.futures import ThreadPoolExecutor
    model = os.environ.get('NLP_OLLAMA_MODEL', 'qwen3.5:9b')
    _write(label, {'meta': {'mode': 'concurrency', 'label': label, 'tree': str(TREE), 'model': model,
                            'env': {k: os.environ.get(k) for k in ('NLP_WARMUP', 'NLP_OLLAMA_KEEP_ALIVE')}}}, reset=True)
    lookup = next(text for group, _, text in MATRIX if group == 'lookup')
    extraction = next(text for group, _, text in MATRIX if group == 'extraction')
    with CallRecorder() as recorder, InitCounter() as counter, _StackClient() as stack_client:
        def run(text, n):
            started = time.perf_counter()
            with ThreadPoolExecutor(n) as pool:
                results = list(pool.map(lambda _: stack_client.turn(text), range(n)))
            return time.perf_counter() - started, results
        for phase, text, n in (('first_concurrent_lookup', lookup, 8), ('warm_concurrent_lookup', lookup, 16)):
            wall, results = run(text, n)
            _write(label, {'phase': phase, 'n': n, 'wall_s': round(wall, 3), 'latency': _summary([r[0] for r in results]),
                           'statuses': sorted({r[1] for r in results}), 'init': counter.snapshot()})
            print(phase, round(wall, 3), _summary([r[0] for r in results]), counter.snapshot(), flush=True)
        stack_client.turn(extraction)  # Model loaded before the concurrent LLM phase.
        mark = recorder.mark()
        wall, results = run(extraction, 3)
        calls = recorder.since(mark)
        _write(label, {'phase': 'warm_concurrent_extraction', 'n': 3, 'wall_s': round(wall, 3),
                       'latency': _summary([r[0] for r in results]), 'statuses': sorted({r[1] for r in results}),
                       'entries': [len(r[2].get('entries', [])) for r in results],
                       'load_duration_s': [round(c.get('load_duration', 0) / 1e9, 3) for c in calls], 'calls': len(calls),
                       'eval_tok_s': [round(c['eval_count'] / (c['eval_duration'] / 1e9), 1) for c in calls
                                      if c.get('eval_count') and c.get('eval_duration')],
                       'init': counter.snapshot(), 'models': _loaded_models()})
        print('warm_concurrent_extraction', round(wall, 3), flush=True)


def idle(label):
    """Keep-alive behaviour: one warm turn, an idle gap longer than Ollama's 5-minute default, another turn."""
    model = os.environ.get('NLP_OLLAMA_MODEL', 'qwen3.5:9b')
    gap = float(os.environ.get('BENCH_IDLE_S', 330))
    extraction = next(text for group, _, text in MATRIX if group == 'extraction')
    _write(label, {'meta': {'mode': 'idle', 'label': label, 'tree': str(TREE), 'model': model, 'gap_s': gap,
                            'env': {k: os.environ.get(k) for k in ('NLP_WARMUP', 'NLP_OLLAMA_KEEP_ALIVE')}}}, reset=True)
    with CallRecorder() as recorder, _StackClient() as stack_client:
        stack_client.turn(extraction)
        mark = recorder.mark()
        before, _, _ = stack_client.turn(extraction)
        _write(label, {'phase': 'before_idle', 'e2e_s': round(before, 3), 'calls': recorder.since(mark),
                       'models': _loaded_models()})
        time.sleep(gap)
        models_after_gap = _loaded_models()
        mark = recorder.mark()
        after, _, _ = stack_client.turn(extraction)
        _write(label, {'phase': 'after_idle', 'e2e_s': round(after, 3), 'calls': recorder.since(mark),
                       'models_after_gap': models_after_gap})
        print('idle', round(before, 3), '->', round(after, 3), models_after_gap, flush=True)


def _ollama_cpu_s():
    """Total CPU seconds of the local Ollama processes (server and runner), via PowerShell."""
    import subprocess
    try:
        out = subprocess.run(['powershell', '-NoProfile', '-Command',
                              '(Get-Process ollama*,llama* -ErrorAction SilentlyContinue | Measure-Object CPU -Sum).Sum'],
                             capture_output=True, text=True, timeout=30).stdout.strip()
        return float(out.replace(',', '.')) if out else 0.0
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def cpu(label):
    """CPU per warm turn: this process (all threads, includes the ASGI app) and the Ollama processes."""
    warm_det, warm_llm = int(os.environ.get('BENCH_CPU_DET', 20)), int(os.environ.get('BENCH_CPU_LLM', 5))
    _write(label, {'meta': {'mode': 'cpu', 'label': label, 'tree': str(TREE), 'cpu_count': os.cpu_count()}}, reset=True)
    with CallRecorder() as recorder, _StackClient() as stack_client:
        for group, setup, text in STACK:
            stack_client.turn(text, setup)  # Untimed priming.
        for group, setup, text in STACK:
            n = warm_det if group in DETERMINISTIC else warm_llm
            mark, ollama0, cpu0, wall0 = recorder.mark(), _ollama_cpu_s(), time.process_time(), time.perf_counter()
            for _ in range(n):
                stack_client.turn(text, setup)  # Includes the workflow/setup requests of each turn.
            wall, own, ollama1 = time.perf_counter() - wall0, time.process_time() - cpu0, _ollama_cpu_s()
            record = {'group': group, 'n': n, 'wall_s': round(wall, 3), 'python_cpu_s_per_turn': round(own / n, 4),
                      'python_cpu_util': round(own / wall, 3),
                      'ollama_cpu_s_per_turn': round((ollama1 - ollama0) / n, 4) if None not in (ollama0, ollama1) else None,
                      'llm_calls': len(recorder.since(mark))}
            _write(label, record)
            print(json.dumps(record), flush=True)


def provider_down(label):
    """Ollama unreachable (closed loopback port): per-turn latency and connection attempts, in order."""
    port = os.environ.get('BENCH_DOWN_PORT', '11499')
    os.environ['NLP_OLLAMA_URL'] = f'http://127.0.0.1:{port}'
    turns = int(os.environ.get('BENCH_DOWN_TURNS', 6))
    gap = float(os.environ.get('BENCH_DOWN_GAP_S', 0))
    extraction = next(text for group, _, text in MATRIX if group == 'extraction')
    greeting = next(text for group, _, text in MATRIX if group == 'greeting')
    attempts, original = [], httpx.Client.send
    def send(client, request, *args, **kwargs):
        if request.url.port == int(port):
            attempts.append(time.perf_counter())
        return original(client, request, *args, **kwargs)
    _write(label, {'meta': {'mode': 'provider-down', 'label': label, 'tree': str(TREE), 'port': port, 'gap_s': gap}},
           reset=True)
    with patch.object(httpx.Client, 'send', send), _StackClient() as stack_client:
        for i in range(turns):
            for group, text in (('extraction', extraction), ('greeting', greeting)):
                before = len(attempts)
                elapsed, status, body = stack_client.turn(text)
                record = {'turn': i + 1, 'group': group, 'e2e_s': round(elapsed, 3), 'http_status': status,
                          'route': body.get('route'), 'error_code': body.get('error_code'),
                          'connection_attempts': len(attempts) - before}
                _write(label, record)
                print(json.dumps(record), flush=True)
            time.sleep(gap)


def _gpu_state():
    import subprocess
    try:
        out = subprocess.run(['nvidia-smi', '--query-gpu=temperature.gpu,clocks.sm,clocks.mem,power.draw,clocks_throttle_reasons.active',
                              '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=5).stdout.strip()
        temp, sm, mem, power, reasons = [x.strip() for x in out.split(',')]
        return {'temp_c': int(temp), 'sm_mhz': int(sm), 'mem_mhz': int(mem), 'power_w': float(power), 'throttle': reasons}
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def paired(label):
    """Paired G3/G4 extraction latency: two live servers (BENCH_ROOT_A/BENCH_ROOT_B), one turn each in ABBA order.

    Both processes share Ollama, GPU temperature and DB server state at every pair, so a per-pair
    difference isolates the implementation. Each sample is split into model generation (Ollama's own
    durations), HTTP to Ollama, database time and the remaining application time.
    """
    import subprocess
    pairs = int(os.environ.get('BENCH_PAIRS', 20))
    roots = {'A': os.environ['BENCH_ROOT_A'], 'B': os.environ['BENCH_ROOT_B']}
    _write(label, {'meta': {'mode': 'paired', 'label': label, 'roots': roots, 'pairs': pairs}}, reset=True)
    children = {}
    for name, root in roots.items():
        env = dict(os.environ, BENCH_ROOT=root)
        children[name] = subprocess.Popen([sys.executable, __file__, 'paired-child', f'{label}-{name}'], env=env,
                                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding='utf-8')
    def ask(name, command):
        child = children[name]
        child.stdin.write(command + '\n'); child.stdin.flush()
        while True:
            line = child.stdout.readline()
            if not line:
                raise RuntimeError(f'child {name} exited')
            if line.startswith('{'):
                return json.loads(line)
    try:
        for name in children:
            print(name, ask(name, 'prime'), flush=True)
        for pair in range(pairs):
            order = ('A', 'B') if pair % 4 in (0, 3) else ('B', 'A')  # ABBA blocks.
            for position, name in enumerate(order):
                gpu = _gpu_state()
                record = ask(name, 'turn')
                record.update(tree=name, pair=pair, position=position, gpu_before=gpu)
                _write(label, record)
                print(pair, name, record['e2e_s'], record['breakdown'], flush=True)
    finally:
        for child in children.values():
            try:
                child.stdin.write('quit\n'); child.stdin.flush(); child.wait(60)
            except (OSError, subprocess.SubprocessError):
                child.kill()


def paired_child(label):
    import threading
    import psycopg
    extraction = next(text for group, _, text in MATRIX if group == 'extraction')
    lock, db = threading.Lock(), {'s': 0.0, 'n': 0, 'connect_s': 0.0}
    calls, original_send = [], httpx.Client.send
    original_execute = psycopg.Cursor.execute

    def execute(cursor, *args, **kwargs):
        started = time.perf_counter()
        try:
            return original_execute(cursor, *args, **kwargs)
        finally:
            with lock:
                db['s'] += time.perf_counter() - started; db['n'] += 1

    def send(client, request, *args, **kwargs):
        if request.url.port != 11434 or not request.url.path.endswith('/api/chat'):
            return original_send(client, request, *args, **kwargs)
        started = time.perf_counter()
        response = original_send(client, request, *args, **kwargs)
        ended = time.perf_counter()
        try:
            body = response.json()
        except ValueError:
            body = {}
        calls.append({'start': started, 'end': ended, **{k: body.get(k) for k in (
            'total_duration', 'load_duration', 'prompt_eval_count', 'prompt_eval_duration', 'eval_count', 'eval_duration')}})
        return response

    original_module_connect = psycopg.connect

    def module_connect(*args, **kwargs):  # psycopg.connect is bound at import; the app calls this name.
        started = time.perf_counter()
        try:
            return original_module_connect(*args, **kwargs)
        finally:
            with lock:
                db['connect_s'] += time.perf_counter() - started

    with patch.object(psycopg.Cursor, 'execute', execute), patch.object(psycopg, 'connect', module_connect), \
            patch.object(httpx.Client, 'send', send), _StackClient() as client:
        for line in sys.stdin:
            command = line.strip()
            if command == 'quit':
                break
            if command == 'prime':
                for _ in range(2):
                    client.turn(extraction)
                print(json.dumps({'primed': True}), flush=True)
                continue
            workflow = client.client.post('/api/v1/intake/workflows', headers=ORIGIN, json={}).json()
            with lock:
                db.update(s=0.0, n=0, connect_s=0.0)
            calls.clear()
            started = time.perf_counter()
            reply = client.client.post('/api/v1/intake/messages', headers=ORIGIN, json={
                'workflow_id': workflow['workflow_id'], 'revision': workflow['revision'], 'text': extraction})
            ended = time.perf_counter()
            e2e = ended - started
            ns = lambda key: sum((c.get(key) or 0) for c in calls) / 1e9
            llm_wall = sum(c['end'] - c['start'] for c in calls)
            with lock:
                db_s, db_n, connect_s = db['s'], db['n'], db['connect_s']
            pre = (calls[0]['start'] - started) if calls else e2e
            post = (ended - calls[-1]['end']) if calls else 0.0
            breakdown = {
                'model_load_s': round(ns('load_duration'), 4), 'prompt_eval_s': round(ns('prompt_eval_duration'), 4),
                'generation_s': round(ns('eval_duration'), 4), 'ollama_total_s': round(ns('total_duration'), 4),
                'http_overhead_s': round(llm_wall - ns('total_duration'), 4), 'llm_wall_s': round(llm_wall, 4),
                'db_s': round(db_s + connect_s, 4), 'db_queries': db_n, 'db_connect_s': round(connect_s, 4),
                'app_s': round(e2e - llm_wall - db_s - connect_s, 4), 'pre_llm_s': round(pre, 4), 'post_llm_s': round(post, 4)}
            print(json.dumps({'e2e_s': round(e2e, 4), 'status': reply.status_code, 'calls': len(calls),
                              'eval_count': [c.get('eval_count') for c in calls],
                              'prompt_eval_count': [c.get('prompt_eval_count') for c in calls],
                              'breakdown': breakdown}), flush=True)


if __name__ == '__main__':
    if sys.argv[1] == 'matrix':
        matrix(sys.argv[2], int(os.environ.get('BENCH_COLD', 3)), int(os.environ.get('BENCH_WARM', 5)))
    elif sys.argv[1] in G4_MODES:
        {'stack': stack, 'startup': startup, 'startup-child': startup_child, 'concurrency': concurrency,
         'idle': idle, 'cpu': cpu, 'provider-down': provider_down, 'paired': paired,
         'paired-child': paired_child}[sys.argv[1]](sys.argv[2])
    else:
        run(sys.argv[1])
