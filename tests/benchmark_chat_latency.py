"""Real Ollama/ASGI benchmark without writing application DB or corpus data.

Run before on baseline source, after on modified source (do not run concurrently):
  .venv/Scripts/python.exe tests/benchmark_chat_latency.py before
  .venv/Scripts/python.exe tests/benchmark_chat_latency.py after [group]
  .venv/Scripts/python.exe tests/benchmark_chat_latency.py matrix <label>   (BENCH_ROOT=<tree> for another tree)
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
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
# BENCH_ROOT selects the implementation tree (e.g. the reconstructed pre-implementation code);
# test doubles (tests.unit.test_nlp.FakeCore) always come from this checkout.
TREE = Path(os.environ.get('BENCH_ROOT') or ROOT)
sys.path[:0] = [str(TREE), str(TREE / 'src'), str(ROOT)]
from fastapi.testclient import TestClient
import httpx
from apps.backend.api.app import app
from apps.backend.api.routes.intake import current_application
from module1_intake.nlp.interfaces.application import ApplicationService
from module1_intake.nlp.understanding.providers import OllamaProvider
from module1_intake.nlp.qa_pipeline.composition import GroundedComposer
from tests.unit.test_nlp import FakeCore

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


if __name__ == '__main__':
    if sys.argv[1] == 'matrix':
        matrix(sys.argv[2], int(os.environ.get('BENCH_COLD', 3)), int(os.environ.get('BENCH_WARM', 5)))
    else:
        run(sys.argv[1])
