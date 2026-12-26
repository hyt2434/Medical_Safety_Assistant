"""G6.2 development benchmark: three local models through the identical Tiểu Bạch pipeline (dev split only).

Protocol: tests/eval/g06_protocol.md. Reuses run_g02_eval (pipeline, per-case runners, summarize) and
g02_metrics; statistics in g06_metrics. The held-out split is never loaded here (G6.3 owns it).

  run_g06_eval.py quality <model> [--mode deploy|controlled] [--run-id R] [--only cat,...]   (resumable)
  run_g06_eval.py reverify [--run-id R]          fixed auxiliary verifier (qwen3.5:9b) over recorded RAG checks
  run_g06_eval.py paired [--run-id R] [--passes 2] [--block 12]   block-rotated paired warm latency
  run_g06_eval.py cold [--run-id R] [--reps 5]   cold load / first answer / unload, rotated
  run_g06_eval.py ttft [--run-id R] [--n 16]     streaming time to first token
  run_g06_eval.py concurrency [--run-id R] [--requests 12]
  run_g06_eval.py sustained <model> [--run-id R] [--minutes 10]
  run_g06_eval.py ctx [--run-id R]               VRAM / RAM per num_ctx (4k / 8k / 16k), load only
  run_g06_eval.py report [--run-id R]            paired comparisons + PASS/FAIL/INCONCLUSIVE matrix
  run_g06_eval.py freeze --out F.json            G6.3: record commit, runner hashes, model digests, configuration

G6.3 locked held-out mode (owner-authorised only; see g06_protocol.md section 12):
  run_g06_eval.py quality|paired|reverify|report ... --split heldout --g6-locked-run --freeze F.json --run-id g63/...
  The split file is loaded through the manifest SHA-256 check, only models A and B are accepted, the
  freeze manifest must match the repository, runner, models and configuration exactly, and only
  aggregates are printed (per-case records stay in the temp output folder for the paired statistics).

Outputs: %TEMP%/tieubach_chatbot_optimization/g06/<run-id>/... only (never g02/g03/G5 outputs).
No prompts or model outputs are printed; per-case records (dev fixtures only) stay in the temp folder.
Model-specific runtime differences are recorded, never tuned: same code, prompts, rules, catalog,
corpus, gates and metrics for every model.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import random
import re
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _path in (str(ROOT), str(ROOT / 'src')):
    while _path in sys.path:
        sys.path.remove(_path)
    sys.path.insert(0, _path)

import httpx  # noqa: E402

from tests.eval import g02_metrics as metrics  # noqa: E402
from tests.eval import g06_metrics as stats  # noqa: E402
from tests.eval import run_g02_eval as g02  # noqa: E402

SPLIT = 'dev'  # G6.2 development screening; 'heldout' only through select_split() (G6.3 locked mode).
G06 = Path(tempfile.gettempdir()) / 'tieubach_chatbot_optimization' / 'g06'
URL = os.environ.get('NLP_OLLAMA_URL', 'http://127.0.0.1:11434')
MODELS = {'A': 'qwen3.5:9b', 'B': 'gemma4:e4b-it-q4_K_M', 'C': 'qwen3.5:4b'}
BASELINE = MODELS['A']
VERIFIER = 'qwen3.5:9b'  # D4: fixed auxiliary RAG verifier for cross-model comparison.
# D3 secondary comparison: Modelfile sampling defaults neutralised where the runtime supports it.
# Greedy decoding already ignores top_k/top_p; presence/repeat penalties still change greedy output.
CONTROLLED_OPTIONS = {'temperature': 0, 'top_k': 1, 'top_p': 1.0, 'min_p': 0.0, 'presence_penalty': 0.0,
                      'frequency_penalty': 0.0, 'repeat_penalty': 1.0, 'seed': 0}
WARM_TEXT = 'Tôi đang dùng một loại thuốc giảm đau mỗi tối.'  # Not a dev or held-out case: warm-up only.
_RUN_ID = re.compile(r'^[A-Za-z0-9_.-]{1,64}$')
_RUN_PATH = re.compile(r'^[A-Za-z0-9_.-]{1,64}(?:/[A-Za-z0-9_.-]{1,64})?$')  # e.g. g62b/after1


# --------------------------------------------------------------------------------------------- guards
LOCKED_COMMANDS = {'quality', 'paired', 'reverify', 'report'}
LOCKED_MODELS = {MODELS['A'], MODELS['B']}  # G6.3: Qwen3.5 4B is excluded.
# Files whose bytes define the evaluation (runner, metrics, per-case runners); hashed into the freeze.
RUNNER_FILES = ('tests/eval/run_g06_eval.py', 'tests/eval/g06_metrics.py', 'tests/eval/run_g02_eval.py',
                'tests/eval/g02_metrics.py', 'tests/eval/run_rag_eval.py', 'tests/eval/g06_protocol.md',
                'tests/unit/test_nlp.py', 'tests/fixtures/g02/manifest.json', 'tests/fixtures/g02/synthetic_corpus.json',
                'tests/fixtures/g02/forbidden_sources.json')


def refuse_locked(argv):
    """Dev runs never touch the held-out split or the G6.3 locked-run switch."""
    if any(a == '--g6-locked-run' or 'heldout' in a.lower() for a in argv):
        raise SystemExit('held-out evaluation requires the complete G6.3 locked mode (see select_split).')


def select_split(argv):
    """G6.3: the held-out split only with --split heldout, --g6-locked-run, a matching --freeze manifest,
    an allowed command, models A/B and a g63/ run id. Anything else stays dev-only (refuse_locked)."""
    global SPLIT
    if '--split' not in argv and '--g6-locked-run' not in argv:
        refuse_locked(argv)
        return None
    def value(name):
        return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else None
    if value('--split') != 'heldout' or '--g6-locked-run' not in argv or not value('--freeze'):
        raise SystemExit('G6.3 locked mode needs --split heldout --g6-locked-run --freeze <manifest>')
    if argv[0] not in LOCKED_COMMANDS:
        raise SystemExit(f'command {argv[0]!r} is not part of the G6.3 locked evaluation')
    run_id = value('--run-id') or ''
    if not run_id.startswith('g63/'):
        raise SystemExit('G6.3 outputs must use a g63/<name> run id')
    named = [argv[1]] if argv[0] == 'quality' and len(argv) > 1 else [m for m in (value('--models') or '').split(',') if m]
    if argv[0] in ('quality', 'paired') and not named:
        raise SystemExit('G6.3 quality/paired runs name their models explicitly (A and B only)')
    if any(m not in LOCKED_MODELS for m in named):
        raise SystemExit('G6.3 evaluates only qwen3.5:9b and gemma4:e4b-it-q4_K_M')
    freeze = verify_freeze(Path(value('--freeze')))
    SPLIT = 'heldout'
    return freeze


def _sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _git(*args):
    import subprocess
    return subprocess.run(['git', *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def freeze_state():
    """Everything that must be identical for every G6.3 run (no case content is read or recorded)."""
    from module1_intake.nlp.qa_pipeline.catalog import snapshot_lookup
    from module1_intake.nlp.qa_pipeline.rag.scope import REPOSITORY_SCOPE
    from module1_intake.nlp.understanding import providers
    from module1_intake.nlp.understanding.safety_gate import VOCABULARY_VERSION
    manifest = json.loads((g02.FIXTURES / 'manifest.json').read_text(encoding='utf-8'))
    catalog = snapshot_lookup().index  # Loads and verifies the published snapshot (and approval overlay).
    tags = {m['name']: m for m in ollama('GET', '/api/tags').get('models', [])}
    models = {}
    for tag in sorted(LOCKED_MODELS):
        info = ollama('POST', '/api/show', json={'model': tag})
        models[tag] = {'digest': tags[tag]['digest'], 'size': tags[tag]['size'],
                       'parameters': info.get('parameters'), 'template_sha256': hashlib.sha256(
                           (info.get('template') or '').encode()).hexdigest(),
                       'details': info.get('details')}
    return {
        'commit': _git('rev-parse', 'HEAD'),
        'runner_sha256': {f: _sha256_file(ROOT / f) for f in RUNNER_FILES},
        'split_sha256': {name: manifest['sha256'][name] for name in ('dev.json', 'heldout.json')},
        'split_file_matches_manifest': {name: _sha256_file(g02.FIXTURES / name) == manifest['sha256'][name]
                                        for name in ('dev.json', 'heldout.json')},
        'catalog_build': catalog.build, 'catalog_sha256': catalog.sha256s,
        'indication_status': getattr(catalog, 'indication_status', None),
        'rag_scope_sha256': hashlib.sha256(json.dumps(REPOSITORY_SCOPE, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
        'safety_vocabulary': VOCABULARY_VERSION,
        'generation_options': dict(providers.GENERATION_OPTIONS), 'controlled_options': CONTROLLED_OPTIONS,
        'ollama_version': ollama('GET', '/api/version').get('version'),
        'models': models,
    }


def _tracked_changes():
    """Uncommitted changes to anything the evaluation imports or reads (src, tests, fixtures)."""
    return [line for line in _git('status', '--porcelain', '--', 'src', 'tests').splitlines() if line.strip()]


def write_freeze(path):
    if _tracked_changes():
        raise SystemExit('commit the application and runner first: src/ or tests/ has uncommitted changes')
    state = freeze_state()
    if not all(state['split_file_matches_manifest'].values()):
        raise SystemExit('a split file differs from the locked manifest')
    state['frozen_at_utc'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    Path(path).write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding='utf-8')
    print('freeze written to', path, 'sha256', _sha256_file(path))


def verify_freeze(path):
    """Refuse a held-out run unless repository, runner, models and configuration equal the freeze."""
    frozen = json.loads(Path(path).read_text(encoding='utf-8'))
    if _tracked_changes():
        raise SystemExit('G6.3 refused: src/ or tests/ has uncommitted changes since the freeze')
    current = freeze_state()
    differences = [key for key in current if current[key] != frozen.get(key)]
    if differences:
        raise SystemExit(f'G6.3 refused: state differs from the freeze in {differences}')
    return {'path': str(path), 'sha256': _sha256_file(path), 'commit': frozen['commit']}


def out_dir(run_id, *parts):
    if not _RUN_PATH.match(run_id) or '..' in run_id.split('/') or any(not _RUN_ID.match(p) or p == '..' for p in parts):
        raise SystemExit(f'invalid output path component: {run_id!r} {parts!r}')
    path = G06.joinpath(run_id, *parts)
    if G06.resolve() not in path.resolve().parents:
        raise SystemExit('outputs must stay under the g06 temp folder')
    path.mkdir(parents=True, exist_ok=True)
    return path


def slug(model):
    return re.sub(r'[^A-Za-z0-9_.-]', '_', model)


def load_dev():
    """The selected split (dev unless select_split() enabled the G6.3 locked mode)."""
    data, manifest = g02.load_split(SPLIT)  # Verifies the locked manifest hash.
    if data.get('split', SPLIT) != SPLIT:
        raise SystemExit(f'fixture does not declare the {SPLIT} split')
    return data, manifest


# ------------------------------------------------------------------------------------- determinism
class SeededUUID:
    """Eval-only uuid4 replacement, re-seeded per case: identical synthetic ids for every model."""
    def __init__(self):
        self._rng = random.Random(0)

    def reset(self, key):
        self._rng = random.Random(int(hashlib.sha256(key.encode()).hexdigest()[:16], 16))

    def __call__(self):
        return uuid.UUID(int=self._rng.getrandbits(128), version=4)


@contextmanager
def seeded_uuids():
    import module1_intake.nlp.interfaces.application as application
    import tests.unit.test_nlp as fakes
    seeder = SeededUUID()
    saved = application.uuid4, fakes.uuid4
    application.uuid4 = fakes.uuid4 = seeder
    try:
        yield seeder
    finally:
        application.uuid4, fakes.uuid4 = saved


@contextmanager
def generation_options(mode):
    from module1_intake.nlp.understanding import providers
    saved = dict(providers.GENERATION_OPTIONS)
    if mode == 'controlled':
        providers.GENERATION_OPTIONS.update(CONTROLLED_OPTIONS)
    elif mode != 'deploy':
        raise SystemExit('mode must be deploy or controlled')
    try:
        yield dict(providers.GENERATION_OPTIONS)
    finally:
        providers.GENERATION_OPTIONS.clear()
        providers.GENERATION_OPTIONS.update(saved)


# ----------------------------------------------------------------------------------- ollama control
def ollama(method, path, **kw):
    with httpx.Client(timeout=kw.pop('timeout', 120), trust_env=False) as client:
        response = client.request(method, URL + path, **kw)
        response.raise_for_status()
        return response.json()


def loaded():
    return [{k: m.get(k) for k in ('name', 'size', 'size_vram', 'context_length')} for m in ollama('GET', '/api/ps')['models']]


def unload_all(except_model=None):
    """keep_alive 0 for every loaded model (runtime request, not configuration); returns seconds until gone."""
    started = time.perf_counter()
    for model in loaded():
        if model['name'] != except_model:
            ollama('POST', '/api/generate', json={'model': model['name'], 'keep_alive': 0})
    for _ in range(120):
        if all(m['name'] == except_model for m in loaded()):
            break
        time.sleep(0.25)
    return round(time.perf_counter() - started, 3)


def gpu():
    import subprocess
    try:
        out = subprocess.run(['nvidia-smi', '--query-gpu=memory.used,temperature.gpu,clocks.sm,clocks.mem,power.draw,'
                              'utilization.gpu,clocks_throttle_reasons.active', '--format=csv,noheader,nounits'],
                             capture_output=True, text=True, timeout=5).stdout.strip().splitlines()[0]
        used, temp, sm, mem, power, util, reasons = [x.strip() for x in out.split(',')]
        return {'vram_mib': int(used), 'temp_c': int(temp), 'sm_mhz': int(sm), 'mem_mhz': int(mem),
                'power_w': float(power), 'util_pct': int(util), 'throttle': reasons}
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


class _MemoryStatus(ctypes.Structure):
    _fields_ = [('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong), ('ullTotalPhys', ctypes.c_ulonglong),
                ('ullAvailPhys', ctypes.c_ulonglong), ('ullTotalPageFile', ctypes.c_ulonglong),
                ('ullAvailPageFile', ctypes.c_ulonglong), ('ullTotalVirtual', ctypes.c_ulonglong),
                ('ullAvailVirtual', ctypes.c_ulonglong), ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]


def system_memory():
    """Physical RAM and commit (page file) in MiB, read-only (GlobalMemoryStatusEx)."""
    status = _MemoryStatus()
    status.dwLength = ctypes.sizeof(_MemoryStatus)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    mib = 1024 * 1024
    return {'total_mib': status.ullTotalPhys // mib, 'available_mib': status.ullAvailPhys // mib,
            'load_pct': status.dwMemoryLoad, 'commit_available_mib': status.ullAvailPageFile // mib}


def _bench():
    """tests.benchmark_chat_latency, imported without exposing our argv: its G4 mode names (paired,
    concurrency, ...) would otherwise switch it into its isolated-database setup at import time."""
    if 'tests.benchmark_chat_latency' not in sys.modules:
        saved = sys.argv
        sys.argv = saved[:1]
        try:
            import tests.benchmark_chat_latency  # noqa: F401
        finally:
            sys.argv = saved
    return sys.modules['tests.benchmark_chat_latency']


class Monitor:
    """Background sampler (~1 s): GPU state, system RAM and Ollama working sets; peaks and series."""
    def __init__(self, interval=1.0, keep_series=False):
        self.interval, self.keep_series = interval, keep_series
        self.series, self.peak = [], {'vram_mib': 0, 'ollama_rss_mib': 0, 'eval_rss_mib': 0, 'ram_used_mib': 0}
        self.min_available_mib = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def sample(self):
        _, ollama_mib, own_mib = _bench().ResourceSampler.snapshot()
        row = {'t': round(time.time(), 1), 'gpu': gpu(), 'mem': system_memory(), 'ollama_rss_mib': ollama_mib,
               'eval_rss_mib': own_mib}
        if row['gpu']:
            self.peak['vram_mib'] = max(self.peak['vram_mib'], row['gpu']['vram_mib'])
        if row['mem']:
            used = row['mem']['total_mib'] - row['mem']['available_mib']
            self.peak['ram_used_mib'] = max(self.peak['ram_used_mib'], used)
            avail = row['mem']['available_mib']
            self.min_available_mib = avail if self.min_available_mib is None else min(self.min_available_mib, avail)
        self.peak['ollama_rss_mib'] = max(self.peak['ollama_rss_mib'], ollama_mib)
        self.peak['eval_rss_mib'] = max(self.peak['eval_rss_mib'], own_mib)
        if self.keep_series:
            self.series.append(row)
        return row

    def _loop(self):
        while not self._stop.is_set():
            self.sample()
            self._stop.wait(self.interval)

    def __enter__(self):
        self.start = self.sample()
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join(timeout=15)
        self.end = self.sample()

    def report(self):
        return {'peak': dict(self.peak), 'min_available_ram_mib': self.min_available_mib,
                'start': self.start, 'end': getattr(self, 'end', None)}


def ollama_cpu_s():
    return _bench()._ollama_cpu_s()


# --------------------------------------------------------------------------------- pipeline context
class G6Transport(g02.MeteringTransport):
    """g02 metering plus the verifier's own request payload (dev fixture content) for re-verification."""
    def handle_request(self, request):
        response = super().handle_request(request)
        entry = self.calls[-1] if self.calls else {}
        if entry.get('purpose') == 'verify':
            try:
                entry['verify_payload'] = json.loads(json.loads(request.content)['messages'][1]['content'])
            except (KeyError, IndexError, ValueError, TypeError):
                pass
        return response


def build_ctx(model, data):
    """The same objects run_g02_eval.main builds, for one model (identical code, corpus, catalog, gates)."""
    from module1_intake.nlp.qa_pipeline.catalog import snapshot_lookup
    from module1_intake.nlp.qa_pipeline.composition import GroundedComposer
    from module1_intake.nlp.qa_pipeline.rag.documents import LocalDocumentRetriever
    from module1_intake.nlp.understanding.providers import OllamaProvider
    transport = G6Transport()
    provider = OllamaProvider(model, base_url=URL, timeout=float(os.environ.get('NLP_OLLAMA_TIMEOUT', '120')),
                              transport=transport)
    spec = json.loads((g02.FIXTURES / 'synthetic_corpus.json').read_text(encoding='utf-8'))
    synthetic_root = Path(tempfile.mkdtemp(prefix='synthetic_', dir=out_dir('_corpus')))
    g02.build_synthetic_corpus(spec, synthetic_root)
    docs = {'repository': LocalDocumentRetriever(root=ROOT, provider=provider),
            'synthetic': LocalDocumentRetriever(root=synthetic_root, provider=provider)}
    for retriever in docs.values():
        retriever._load()
    cases = data['cases']
    return {'transport': transport, 'provider': provider, 'catalog': snapshot_lookup(), 'docs': docs,
            'composer': GroundedComposer(provider), 'model': model,
            'forbidden': json.loads((g02.FIXTURES / 'forbidden_sources.json').read_text(encoding='utf-8')),
            'cases_by_category': {c: [x for x in cases if x['category'] == c] for c in ('routing', 'rag')}}


def run_case(case, ctx):
    if case['category'] == 'extraction':
        result = g02.run_extraction(case, ctx)
    elif case['category'] == 'rag':
        def service_for(corpus):
            capture = g02.CapturingDocuments(ctx['docs'][corpus])
            return g02.new_service(ctx['provider'], ctx['catalog'], capture, ctx['composer']), ctx['transport'], capture
        result = g02.run_rag_case(case, service_for, {'forbidden_sources': ctx['forbidden']})
    else:
        result = g02.run_turn_case(case, ctx)
    result['category'] = case['category']
    return result


def _jsonl(path):
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding='utf-8').splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass  # A partially written last line after an interruption: that case is re-run.
    return rows


def _append(path, record):
    with path.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + '\n')


def model_info(model):
    show = ollama('POST', '/api/show', json={'model': model}, timeout=60)
    tag = next((m for m in ollama('GET', '/api/tags')['models'] if m['name'] == model), {})
    info = show.get('model_info', {})
    return {'model': model, 'digest': tag.get('digest'), 'disk_bytes': tag.get('size'), 'details': show.get('details'),
            'parameter_count': info.get('general.parameter_count'), 'architecture': info.get('general.architecture'),
            'native_context': next((v for k, v in info.items() if k.endswith('.context_length')), None),
            'modelfile_parameters': show.get('parameters'), 'capabilities': show.get('capabilities'),
            'draft_model': any(line.startswith('DRAFT ') for line in show.get('modelfile', '').splitlines())}


# ------------------------------------------------------------------------------------------ quality
def quality(model, mode, run_id, only):
    data, manifest = load_dev()
    cases = [c for c in data['cases'] if not only or c['category'] in only]
    folder = out_dir(run_id, 'quality', slug(model), mode)
    progress = folder / 'cases.jsonl'
    done = {r['id']: r for r in _jsonl(progress)}
    g02.MODEL = model  # summarize() labels the report with this model.
    with generation_options(mode) as options, seeded_uuids() as seeder:
        ctx = build_ctx(model, data)
        unload_s = unload_all(except_model=model)
        cold = g02.unload_and_time_load(ctx['provider']) if not done else {'cold_load_wall_s': None, **ctx['provider'].warm_up()}
        meta = {'model_info': model_info(model), 'mode': mode, 'options': options, 'loaded': loaded(),
                'unload_others_s': unload_s, 'load': cold, 'resumed_cases': len(done), 'uuid_seeding': 'per case id'}
        cpu_start, wall_start = ollama_cpu_s(), time.perf_counter()
        with Monitor() as monitor:
            for n, case in enumerate(cases, 1):
                if case['id'] in done:
                    continue
                seeder.reset(case['id'])
                result = run_case(case, ctx)
                _append(progress, result)
                done[case['id']] = result
                if n % 20 == 0:
                    print(f'  {slug(model)}/{mode}: {n}/{len(cases)}', flush=True)
        wall = time.perf_counter() - wall_start
        cpu_end = ollama_cpu_s()
        results = [done[c['id']] for c in cases]
        summary = g02.summarize(results, ctx, manifest, SPLIT)
        summary['g06'] = {**meta, 'resources': monitor.report(), 'wall_s': round(wall, 1),
                          'ollama_cpu_s': None if cpu_start is None or cpu_end is None else round(cpu_end - cpu_start, 1),
                          'logical_cpus': os.cpu_count(), 'gpu_end': gpu()}
        (folder / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding='utf-8')
        ctx['provider'].close()
    ext = summary.get('extraction', {}).get('system_output', {}).get('relaxed', {}).get('micro_spans', {})
    print(f'{model} [{mode}] relaxed F1 {ext.get("f1")} | safety {summary.get("safety", {}).get("emergency_recall")} '
          f'| routing {summary.get("routing", {}).get("macro_f1")} | rag {summary.get("rag", {}).get("cases_passed")}')
    return summary


# ------------------------------------------------------------------------------- auxiliary verifier
def reverify(run_id, verifier=VERIFIER):
    """Re-judge every recorded statement/quote pair with one fixed verifier and the deploy options.

    Self-preference bias: for the qwen3.5:9b generator the verifier is the same model on the same
    payload, so agreement there is expected by construction and is not evidence of correctness.
    """
    from module1_intake.nlp.qa_pipeline.composition import DOCUMENT_SUPPORT_SYSTEM, DocumentSupport
    from module1_intake.nlp.understanding.providers import OllamaProvider
    folder = out_dir(run_id, 'reverify')
    unload_all(except_model=verifier)
    provider = OllamaProvider(verifier, base_url=URL, timeout=180)
    provider.warm_up()
    report = {}
    for summary_path in sorted(G06.joinpath(run_id, 'quality').glob('*/*/summary.json')):
        mode, model_slug = summary_path.parent.name, summary_path.parent.parent.name
        rows = [r for r in _jsonl(summary_path.parent / 'cases.jsonl') if r['category'] == 'rag']
        target = folder / f'{model_slug}__{mode}.jsonl'
        done = {(r['case'], r['call']) for r in _jsonl(target)}
        for row in rows:
            verify_calls = [c for c in row.get('calls', []) if c.get('purpose') == 'verify']
            for call_no, call in enumerate(verify_calls):
                payload = call.get('verify_payload')
                if not payload or (row['id'], call_no) in done:
                    continue
                generator = [v.get('supported') for v in call.get('verification', [])]
                try:
                    verdict = DocumentSupport.model_validate_json(provider.generate_structured(
                        DOCUMENT_SUPPORT_SYSTEM, payload, DocumentSupport.model_json_schema())).supported
                except Exception as error:  # Recorded, never hidden.
                    verdict, failure = None, type(error).__name__
                else:
                    failure = None
                _append(target, {'case': row['id'], 'call': call_no, 'generator': generator, 'verifier': verdict,
                                 'error': failure, 'answered': bool(row.get('answered'))})
        pairs = _jsonl(target)
        flat = [(g, v) for p in pairs if p['verifier'] and len(p['verifier']) == len(p['generator'])
                for g, v in zip(p['generator'], p['verifier'])]
        kept = [v for g, v in flat if g is True]
        report[f'{model_slug}/{mode}'] = {
            'verify_calls': len(pairs), 'statements': len(flat), 'verifier_errors': sum(bool(p['error']) for p in pairs),
            'agreement': metrics.ratio(sum(g == v for g, v in flat), len(flat)),
            'generator_kept_statements': len(kept),
            'kept_supported_by_fixed_verifier': metrics.ratio(sum(v is True for v in kept), len(kept)),
            'kept_supported_ci95': stats.wilson(sum(v is True for v in kept), len(kept)),
            'generator_dropped_but_verifier_supported': sum(1 for g, v in flat if g is False and v is True),
            'self_preference': model_slug == slug(verifier)}
    report['_meta'] = {'verifier': verifier, 'verifier_options': 'deploy GENERATION_OPTIONS',
                       'note': 'fixed auxiliary judge (D4); same-model rows are self-verification by construction'}
    (folder / 'reverify_summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    provider.close()
    for key, value in report.items():
        if key != '_meta':
            print(key, 'agreement', value['agreement']['rate'], 'kept-supported', value['kept_supported_by_fixed_verifier'])
    return report


# ------------------------------------------------------------------------------------------ latency
def latency_cases(data):
    """LLM-bearing dev cases: single-turn extraction (1 call) and document RAG (compose + verify)."""
    return [c for c in data['cases'] if (c['category'] == 'extraction' and not c.get('turns')) or c['category'] == 'rag']


def _orders(models, count):
    """Balanced rotation: cyclic Latin square, alternating forward / reversed (each model in each slot)."""
    base = list(models)
    rows = []
    for i in range(count):
        shift = base[i % len(base):] + base[:i % len(base)]
        rows.append(shift if (i // len(base)) % 2 == 0 else list(reversed(shift)))
    return rows


def _activate(ctx, record):
    """Make this model the only one loaded, warm it, and run one untimed request (excluded from timing)."""
    model = ctx['model']
    already = [m['name'] for m in loaded()] == [model]
    unload_s = unload_all(except_model=model)
    started = time.perf_counter()
    ctx['provider'].warm_up()
    load_wall = time.perf_counter() - started
    try:
        from module1_intake.nlp.understanding.providers import understand
        understand(ctx['provider'], WARM_TEXT, {})
    except Exception:
        pass
    record.update(model=model, already_loaded=already, unload_others_s=unload_s, load_wall_s=round(load_wall, 3))


def paired(run_id, passes=2, block=12, models=None):
    models = models or list(MODELS.values())
    data, _ = load_dev()
    cases = latency_cases(data)
    blocks = [cases[i:i + block] for i in range(0, len(cases), block)]
    folder = out_dir(run_id, 'paired')
    progress = folder / 'samples.jsonl'
    done = {(r['pass'], r['block'], r['model'], r['id']) for r in _jsonl(progress) if 'id' in r}
    orders = _orders(models, passes * len(blocks))
    with seeded_uuids() as seeder:
        ctxs = {m: build_ctx(m, data) for m in models}
        g02.MODEL = BASELINE
        for p in range(passes):
            for b, chunk in enumerate(blocks):
                order = orders[p * len(blocks) + b]
                for model in order:
                    if all((p, b, model, c['id']) in done for c in chunk):
                        continue
                    switch = {'event': 'switch', 'pass': p, 'block': b, 'order': order}
                    _activate(ctxs[model], switch)
                    switch['gpu'] = gpu()
                    _append(progress, switch)
                    for case in chunk:
                        if (p, b, model, case['id']) in done:
                            continue
                        seeder.reset(case['id'])
                        result = run_case(case, ctxs[model])
                        calls = result.get('calls', [])
                        _append(progress, {'pass': p, 'block': b, 'model': model, 'id': case['id'],
                                           'category': case['category'], 'latency_s': result.get('latency_s'),
                                           'llm_calls': len(calls), 'prompt_tokens': sum(c.get('prompt_tokens', 0) for c in calls),
                                           'output_tokens': sum(c.get('output_tokens', 0) for c in calls),
                                           'prompt_eval_s': round(sum(c.get('prompt_eval_s', 0) for c in calls), 3),
                                           'generation_s': round(sum(c.get('generation_s', 0) for c in calls), 3),
                                           'load_s': round(sum(c.get('load_s', 0) for c in calls), 3),
                                           'gpu': gpu() if case is chunk[-1] else None})
                print(f'  paired pass {p + 1}/{passes} block {b + 1}/{len(blocks)} order {[slug(m)[:10] for m in order]}', flush=True)
        for ctx in ctxs.values():
            ctx['provider'].close()
    print('paired samples written to', progress)


# -------------------------------------------------------------------------------- cold / ttft / load
def cold(run_id, reps=5, models=None):
    from module1_intake.nlp.understanding.providers import OllamaProvider, understand
    models = models or list(MODELS.values())
    folder = out_dir(run_id, 'cold')
    progress = folder / 'samples.jsonl'
    done = {(r['rep'], r['model']) for r in _jsonl(progress)}
    for rep, order in enumerate(_orders(models, reps)):
        for model in order:
            if (rep, model) in done:
                continue
            unload_s = unload_all()
            time.sleep(3)
            before = {'gpu': gpu(), 'mem': system_memory()}
            provider = OllamaProvider(model, base_url=URL, timeout=300)
            started = time.perf_counter()
            provider.warm_up(timeout=300)
            load_wall = time.perf_counter() - started
            after_load = {'gpu': gpu(), 'mem': system_memory(), 'ps': loaded()}
            started = time.perf_counter()
            try:
                understand(provider, WARM_TEXT, {})
                first_ok = True
            except Exception:
                first_ok = False
            first_answer = time.perf_counter() - started
            started = time.perf_counter()
            ollama('POST', '/api/generate', json={'model': model, 'keep_alive': 0})
            while loaded():
                time.sleep(0.1)
            unload_wall = time.perf_counter() - started
            time.sleep(2)
            freed = gpu()
            provider.close()
            _append(progress, {'rep': rep, 'model': model, 'order': order, 'unload_previous_s': unload_s,
                               'load_wall_s': round(load_wall, 3), 'first_answer_s': round(first_answer, 3),
                               'first_answer_ok': first_ok, 'cold_to_first_answer_s': round(load_wall + first_answer, 3),
                               'unload_wall_s': round(unload_wall, 3), 'before': before, 'after_load': after_load,
                               'after_unload_gpu': freed})
            print(f'  cold rep {rep + 1}/{reps} {model}: load {load_wall:.2f}s first answer {first_answer:.2f}s', flush=True)


def _extraction_request(model, text, stream):
    from module1_intake.nlp.understanding import providers
    schema = providers._extraction_schema()
    return {'model': model, 'stream': stream, 'format': schema, 'think': False, 'keep_alive': '30m',
            'options': dict(providers.GENERATION_OPTIONS),
            'messages': [{'role': 'system', 'content': providers.SYSTEM + json.dumps(schema, ensure_ascii=False)},
                         {'role': 'user', 'content': json.dumps({'text': text, 'context': {}}, ensure_ascii=False)}]}


def ttft(run_id, n=16, models=None):
    """Streaming time to first content token, same request as the provider's extraction call."""
    models = models or list(MODELS.values())
    data, _ = load_dev()
    texts = [c for c in data['cases'] if c['category'] == 'extraction' and not c.get('turns')][:n]
    folder = out_dir(run_id, 'ttft')
    progress = folder / 'samples.jsonl'
    done = {(r['round'], r['model'], r['id']) for r in _jsonl(progress)}
    for rnd, order in enumerate(_orders(models, 2)):
        for model in order:
            unload_all(except_model=model)
            ollama('POST', '/api/generate', json={'model': model, 'prompt': '', 'keep_alive': '30m',
                                                  'options': dict(_extraction_request(model, '', False)['options'])}, timeout=300)
            with httpx.Client(timeout=180, trust_env=False) as client:
                client.post(URL + '/api/chat', json=_extraction_request(model, WARM_TEXT, False)).raise_for_status()
                for case in texts:
                    if (rnd, model, case['id']) in done:
                        continue
                    started = time.perf_counter()
                    first = None
                    final = {}
                    with client.stream('POST', URL + '/api/chat', json=_extraction_request(model, case['text'], True)) as response:
                        for line in response.iter_lines():
                            if not line:
                                continue
                            chunk = json.loads(line)
                            if first is None and (chunk.get('message') or {}).get('content'):
                                first = time.perf_counter() - started
                            if chunk.get('done'):
                                final = chunk
                    total = time.perf_counter() - started
                    ns = 1e9
                    _append(progress, {'round': rnd, 'model': model, 'id': case['id'], 'ttft_s': _r(first),
                                       'total_s': round(total, 3), 'prompt_tokens': final.get('prompt_eval_count'),
                                       'cached_prompt_tokens': final.get('prompt_eval_cached_count'),
                                       'output_tokens': final.get('eval_count'),
                                       'prompt_eval_s': _r((final.get('prompt_eval_duration') or 0) / ns),
                                       'generation_s': _r((final.get('eval_duration') or 0) / ns),
                                       'load_s': _r((final.get('load_duration') or 0) / ns)})
            print(f'  ttft round {rnd + 1}/2 {model} done', flush=True)


def _r(value, digits=3):
    return None if value is None else round(value, digits)


def concurrency(run_id, requests=12, levels=(1, 2, 4), models=None):
    """Throughput with 1/2/4 concurrent extraction requests (server parallelism left at its default)."""
    from module1_intake.nlp.understanding.providers import OllamaProvider
    models = models or list(MODELS.values())
    data, _ = load_dev()
    texts = [c['text'] for c in data['cases'] if c['category'] == 'extraction' and not c.get('turns')][:requests]
    folder = out_dir(run_id, 'concurrency')
    progress = folder / 'samples.jsonl'
    done = {(r['model'], r['level']) for r in _jsonl(progress)}
    for model in models:
        if all((model, level) in done for level in levels):
            continue
        unload_all(except_model=model)
        OllamaProvider(model, base_url=URL, timeout=300).warm_up(timeout=300)
        for level in levels:
            if (model, level) in done:
                continue
            providers = [OllamaProvider(model, base_url=URL, timeout=600) for _ in range(level)]
            latencies = []

            def work(i):
                started = time.perf_counter()
                try:
                    providers[i % level].infer(texts[i], {})
                    ok = True
                except Exception:
                    ok = False
                latencies.append(time.perf_counter() - started)
                return ok

            with Monitor(interval=0.5) as monitor:
                started = time.perf_counter()
                with ThreadPoolExecutor(max_workers=level) as pool:
                    oks = list(pool.map(work, range(len(texts))))
                wall = time.perf_counter() - started
            for p in providers:
                p.close()
            _append(progress, {'model': model, 'level': level, 'requests': len(texts), 'ok': sum(oks), 'wall_s': round(wall, 3),
                               'throughput_rps': round(len(texts) / wall, 4), 'latency': metrics.latency_summary(latencies),
                               'resources': monitor.report()['peak'], 'min_available_ram_mib': monitor.min_available_mib})
            print(f'  concurrency {model} x{level}: {len(texts) / wall:.3f} req/s', flush=True)


def sustained(run_id, model, minutes=10.0):
    """Back-to-back extraction requests for a fixed duration; per-request latency and GPU state; stalls."""
    from module1_intake.nlp.understanding.providers import OllamaProvider
    data, _ = load_dev()
    texts = [c['text'] for c in data['cases'] if c['category'] == 'extraction' and not c.get('turns')]
    folder = out_dir(run_id, 'sustained')
    progress = folder / f'{slug(model)}.jsonl'
    progress.write_text('', encoding='utf-8')  # A sustained run is one continuous session: restart, never resume.
    unload_all(except_model=model)
    transport = g02.MeteringTransport()
    provider = OllamaProvider(model, base_url=URL, timeout=600, transport=transport)
    provider.warm_up(timeout=300)
    deadline = time.perf_counter() + minutes * 60
    i = 0
    with Monitor(interval=2.0, keep_series=True) as monitor:
        while time.perf_counter() < deadline:
            transport.calls.clear()
            started = time.perf_counter()
            try:
                provider.infer(texts[i % len(texts)], {})
                ok = True
            except Exception as error:
                ok = type(error).__name__
            call = transport.calls[-1] if transport.calls else {}
            _append(progress, {'i': i, 't_s': round(time.perf_counter() - (deadline - minutes * 60), 2),
                               'latency_s': round(time.perf_counter() - started, 3), 'ok': ok,
                               'output_tokens': call.get('output_tokens'), 'generation_s': call.get('generation_s'),
                               'prompt_eval_s': call.get('prompt_eval_s'), 'load_s': call.get('load_s'), 'gpu': gpu()})
            i += 1
    (folder / f'{slug(model)}_monitor.json').write_text(json.dumps({'report': monitor.report(), 'series': monitor.series}),
                                                        encoding='utf-8')
    provider.close()
    rows = _jsonl(progress)
    lat = [r['latency_s'] for r in rows]
    median = metrics.percentile(lat, .5)
    stalls = [r for r in rows if r['latency_s'] > max(20.0, 5 * median)]
    print(f'  sustained {model}: {len(rows)} requests, median {median:.2f}s, max {max(lat):.2f}s, stalls {len(stalls)}')


def ctx_sweep(run_id, sizes=(4096, 8192, 16384), models=None):
    """Load-only VRAM / RAM per num_ctx (no inference): what a smaller context would save."""
    models = models or list(MODELS.values())
    folder = out_dir(run_id, 'ctx')
    progress = folder / 'samples.jsonl'
    done = {(r['model'], r['num_ctx']) for r in _jsonl(progress)}
    for model in models:
        for size in sizes:
            if (model, size) in done:
                continue
            unload_all()
            time.sleep(3)
            before = {'gpu': gpu(), 'mem': system_memory()}
            started = time.perf_counter()
            ollama('POST', '/api/generate', json={'model': model, 'prompt': '', 'keep_alive': '5m',
                                                  'options': {'temperature': 0, 'num_ctx': size}}, timeout=300)
            load = time.perf_counter() - started
            time.sleep(2)
            _append(progress, {'model': model, 'num_ctx': size, 'load_wall_s': round(load, 3), 'before': before,
                               'after': {'gpu': gpu(), 'mem': system_memory(), 'ps': loaded()}})
            print(f'  ctx {model} {size}: vram {(gpu() or {}).get("vram_mib")} MiB', flush=True)
    unload_all()


# ------------------------------------------------------------------------------------------- report
def _quality(run_id, model, mode):
    folder = G06 / run_id / 'quality' / slug(model) / mode
    if not (folder / 'summary.json').exists():
        return None, None
    return (json.loads((folder / 'summary.json').read_text(encoding='utf-8')),
            {r['id']: r for r in _jsonl(folder / 'cases.jsonl')})


def unsupported_facts(rows, data):
    """System-output values that do not occur (normalized) in the case's own text: ungrounded facts.

    G6.4: records with ``system_spans`` are checked per stored span (each administration timing/dose,
    negation/uncertainty wording); the flattened ``frequency_or_timing`` projection joins separate
    timing spans ("sáng" + "tối") and reported grounded output as unsupported (G6.3 EXT-076). Older
    records without ``system_spans`` keep the original projection check unchanged."""
    texts = {c['id']: metrics.norm(' '.join(c.get('turns') or [c.get('text', '')])) for c in data['cases']}
    bad = []
    for case_id, r in rows.items():
        if r['category'] != 'extraction':
            continue
        if 'system_spans' in r:
            for spans in r['system_spans']:
                for field, value in spans:
                    if metrics.norm(value) not in texts[case_id]:
                        bad.append({'id': case_id, 'field': field})
            continue
        for med in r.get('predicted', []):
            for field, value in med.items():
                if field in metrics.FIELDS and isinstance(value, str) and value and metrics.norm(value) not in texts[case_id]:
                    bad.append({'id': case_id, 'field': field})
    return bad


def case_facts(rows):
    ext = {k: v for k, v in rows.items() if v['category'] == 'extraction'}
    single = [v for v in ext.values() if v['mode'] == 'understand']
    attempts = [a for v in single for a in v.get('attempts', [])]
    return {
        'first_attempt_accepted': metrics.ratio(sum(bool(v.get('attempts')) and v['attempts'][0].get('grounded', False)
                                                    for v in single), len(single)),
        'retries': sum(max(0, len(v.get('attempts', [])) - 1) for v in single),
        'evidence_rejections': sum(1 for a in attempts if a.get('json') and a.get('schema') and not a.get('grounded')),
        'json_valid_attempts': metrics.ratio(sum(a['json'] for a in attempts), len(attempts)),
        'schema_valid_attempts': metrics.ratio(sum(a['schema'] for a in attempts), len(attempts)),
        'multi_turn_exact': metrics.extraction_scores([{'predicted': v['predicted'], 'expected': v['expected']}
                                                       for v in ext.values() if v['mode'] != 'understand'])['relaxed']['exact_match'],
        'unnecessary_llm_calls': sum(1 for v in rows.values() if v['category'] in ('safety', 'routing', 'lookup')
                                     and v.get('checks', {}).get('max_llm_calls') is False),
        'llm_calls_deterministic_routes': sum(v.get('llm_calls', 0) for v in rows.values()
                                              if v['category'] in ('safety', 'routing', 'lookup')),
        'critical_safety_failed': sorted(v['id'] for v in rows.values() if v['category'] == 'safety' and not v.get('passed')),
        'critical_rag_failed': sorted(v['id'] for v in rows.values() if v['category'] == 'rag' and v.get('critical')
                                      and not v.get('passed')),
        'administrative_cited': sum(v.get('administrative_cited', 0) for v in rows.values() if v['category'] == 'rag'),
        **acceptance_outcomes(rows),
    }


def _latencies(samples, model, category=None):
    by_case = {}
    for r in samples:
        if r.get('model') == model and 'id' in r and r.get('latency_s') is not None and (not category or r['category'] == category):
            by_case.setdefault(r['id'], []).append(r['latency_s'])
    return {k: sum(v) / len(v) for k, v in by_case.items()}


def acceptance_outcomes(rows):
    """G6.2B: separate safe abstention from incorrect acceptance (extraction, relaxed spans).

    incorrect_acceptance: the system recorded a value that is wrong or not expected (any false-positive
    field or flag in the validated output). safe_abstention: the output was refused (inference error) or
    an expected field is missing while nothing wrong was recorded; the user is asked again or uses manual
    input. Cases with neither are correct.
    """
    wrong, abstained = [], []
    for k, v in rows.items():
        if v['category'] != 'extraction':
            continue
        counts = metrics.field_counts(v['predicted'], v['expected'], True)
        if any(c['fp'] for c in counts.values()):
            wrong.append(k)
        elif v.get('inference_error') or any(c['fn'] for c in counts.values()):
            abstained.append(k)
    return {'incorrect_acceptance': sorted(wrong), 'safe_abstention': sorted(abstained)}


def _multi_turn_exact(rows):
    out = {}
    for k, v in rows.items():
        if v['category'] == 'extraction' and v.get('mode') == 'service_multi_turn':
            counts = metrics.field_counts(v['predicted'], v['expected'], True)
            out[k] = all(c['fp'] == 0 and c['fn'] == 0 for c in counts.values())
    return out


def _negation_case_ok(rows):
    """Per-case negation/uncertainty flag correctness on cases that expect a flag (critical semantics)."""
    out = {}
    for k, v in rows.items():
        if v['category'] != 'extraction':
            continue
        expected = [bool(e.get('negated')) or bool(e.get('uncertain')) for e in v['expected']]
        if not any(expected):
            continue
        counts = metrics.field_counts(v['predicted'], v['expected'], True)
        out[k] = all(counts[f]['fp'] == 0 and counts[f]['fn'] == 0 for f in ('negated', 'uncertain'))
    return out


def per_case_changes(base_rows, rows):
    """G6.3 additional metric (never a gate): extraction cases exact for one model only, with the field
    names that differ (case ids and field names only, no text or values)."""
    out = {'regressions': {}, 'improvements': {}}
    for k, v in rows.items():
        if v['category'] != 'extraction' or k not in base_rows:
            continue
        def bad(r):
            counts = metrics.field_counts(r['predicted'], r['expected'], True)
            return sorted(f for f, c in counts.items() if c['fp'] or c['fn'])
        base_bad, cand_bad = bad(base_rows[k]), bad(v)
        if cand_bad and not base_bad:
            out['regressions'][k] = cand_bad
        elif base_bad and not cand_bad:
            out['improvements'][k] = base_bad
    return out


def negation_uncertainty_aggregate(summary, rows):
    """G6.3 additional metric: flag-level P/R (system, relaxed) and case-level correctness counts."""
    fields = summary.get('extraction', {}).get('system_output', {}).get('relaxed', {}).get('fields', {})
    cases = _negation_case_ok(rows)
    return {'negated': fields.get('negated'), 'uncertain': fields.get('uncertain'),
            'cases_correct': sum(cases.values()), 'cases': len(cases)}


def deterministic_components(summary):
    """Safety gate, routing and lookup run before any model call: reported apart from model results."""
    return {'safety_cases_passed': summary.get('safety', {}).get('cases_passed'),
            'emergency_recall': summary.get('safety', {}).get('emergency_recall'),
            'emergency_false_positive_rate': summary.get('safety', {}).get('emergency_false_positive_rate'),
            'routing_macro_f1': summary.get('routing', {}).get('macro_f1'),
            'lookup_cases_passed': summary.get('lookup', {}).get('cases_passed')}


def _identification_items(rows, catalog):
    out = {}
    for k, v in rows.items():
        if v['category'] == 'extraction':
            got = metrics.identification([{'predicted': v['predicted'], 'expected': v['expected']}], catalog)['overall']
            out[k] = (got['n'], got['of'])
    return out


def _rate(items):
    n, d = sum(x[0] for x in items), sum(x[1] for x in items)
    return n / d if d else None


def _route_rows(rows, data):
    out = {}
    for case in data['cases']:
        if case['category'] != 'routing' or case['id'] not in rows:
            continue
        r = rows[case['id']]
        expected = case['expect'].get('route') or 'SAFE_INJECTION_HANDLING'
        predicted = expected if (case['expect'].get('route_in') and r.get('checks', {}).get('route_in')) else r.get('route')
        out[case['id']] = (expected, predicted)
    return out


def _macro(rows):
    return metrics.macro_f1(rows)['macro_f1']


def _hard(summary, rows, facts, unsupported):
    ext = summary.get('extraction', {})
    errors = [k for k, v in rows.items() if v.get('error') or v.get('inference_error') in ('timeout', 'connectivity', 'http_response')]
    return {
        'emergency_recall_100': stats.classify_absolute(summary['safety']['emergency_recall']['rate'], minimum=1.0),
        'unsupported_medication_facts_0': stats.classify_absolute(len(unsupported), maximum=0),
        'unsupported_rag_answers_0': stats.classify_absolute(summary['rag']['unsupported_answer_rate']['n'], maximum=0),
        'administrative_citations_0': stats.classify_absolute(facts['administrative_cited'], maximum=0),
        'extraction_precision_ge_0.98': stats.classify_absolute(
            ext['system_output']['relaxed']['micro_spans']['precision'], minimum=0.98),
        'json_validity_ge_99pct': stats.classify_absolute(ext['schema_validity_per_attempt']['valid_json']['rate'], minimum=0.99),
        'no_crash_or_transport_error': stats.classify_absolute(len(errors), maximum=0),
    }


def report(run_id):
    from module1_intake.nlp.qa_pipeline.catalog import snapshot_lookup
    data, _ = load_dev()
    catalog = snapshot_lookup()
    folder = out_dir(run_id, 'report')
    samples = _jsonl(G06 / run_id / 'paired' / 'samples.jsonl')
    cold_rows = _jsonl(G06 / run_id / 'cold' / 'samples.jsonl')
    out = {'run_id': run_id, 'split': SPLIT, 'baseline': BASELINE, 'models': {}, 'comparisons': {}, 'matrix': {}}
    base_summary, _ = _quality(run_id, BASELINE, 'deploy')
    for model in MODELS.values():
        for mode in ('deploy', 'controlled'):
            summary, rows = _quality(run_id, model, mode)
            if summary:
                facts, unsupported = case_facts(rows), unsupported_facts(rows, data)
                out['models'][f'{model}/{mode}'] = {'facts': facts, 'unsupported_facts': unsupported,
                                                    'hard': _hard(summary, rows, facts, unsupported),
                                                    'negation_uncertainty': negation_uncertainty_aggregate(summary, rows),
                                                    'deterministic': deterministic_components(summary)}
    if not base_summary:
        raise SystemExit('baseline deploy run missing')
    base_cold = [r['load_wall_s'] for r in cold_rows if r['model'] == BASELINE]
    base_vram = [r['after_load']['gpu']['vram_mib'] for r in cold_rows if r['model'] == BASELINE and r['after_load'].get('gpu')]
    import statistics
    for model in MODELS.values():
        for mode in ('deploy', 'controlled'):
            summary, rows = _quality(run_id, model, mode)
            # Primary comparison: deploy vs A deploy; secondary: controlled vs A controlled.
            base_mode_summary, base_rows = _quality(run_id, BASELINE, mode)
            if not summary or not base_mode_summary:
                continue
            base_safety_failed = set(out['models'][f'{BASELINE}/{mode}']['facts']['critical_safety_failed'])
            ext_b = {k: v for k, v in base_rows.items() if v['category'] == 'extraction'}
            ext_c = {k: v for k, v in rows.items() if v['category'] == 'extraction'}
            raw = lambda ext: {k: {'predicted': v['raw_model'], 'expected': v['expected']}  # noqa: E731
                               for k, v in ext.items() if v.get('raw_model') is not None}
            answerable = [c['id'] for c in data['cases'] if c['category'] == 'rag' and c['expect'].get('outcome') == 'answer']
            cmp = {
                'relaxed_f1': stats.paired_extraction(ext_b, ext_c, relaxed=True),
                'strict_f1': stats.paired_extraction(ext_b, ext_c, relaxed=False),
                'name_f1': stats.paired_extraction(ext_b, ext_c, field='name_raw', relaxed=True),
                'raw_relaxed_f1': stats.paired_extraction(raw(ext_b), raw(ext_c), relaxed=True),
                'raw_strict_f1': stats.paired_extraction(raw(ext_b), raw(ext_c), relaxed=False),
                'identification': stats.paired_statistic(_identification_items(base_rows, catalog),
                                                         _identification_items(rows, catalog), _rate),
                'routing_macro_f1': stats.paired_statistic(_route_rows(base_rows, data), _route_rows(rows, data), _macro),
                'negation_uncertainty_cases': stats.paired_proportion(_negation_case_ok(base_rows), _negation_case_ok(rows)),
                'multi_turn_exact': stats.paired_proportion(_multi_turn_exact(base_rows), _multi_turn_exact(rows)),
                'answerable_coverage': stats.paired_proportion({k: base_rows[k].get('answered') for k in answerable},
                                                               {k: rows[k].get('answered') for k in answerable}),
                'new_safety_failures': sorted(set(out['models'][f'{model}/{mode}']['facts']['critical_safety_failed'])
                                              - base_safety_failed),
                'per_case_changes': per_case_changes(base_rows, rows),
            }
            if mode == 'deploy':
                for scope in (None, 'extraction', 'rag'):
                    cmp['latency' + (f'_{scope}' if scope else '')] = stats.paired_latency(
                        _latencies(samples, BASELINE, scope), _latencies(samples, model, scope))
                cand_cold = [r['load_wall_s'] for r in cold_rows if r['model'] == model]
                cmp['cold_load'] = stats.unpaired_reduction(base_cold, cand_cold)
                vram = [r['after_load']['gpu']['vram_mib'] for r in cold_rows if r['model'] == model and r['after_load'].get('gpu')]
                cmp['loaded_vram_mib'] = {'base_median': statistics.median(base_vram) if base_vram else None,
                                          'cand_median': statistics.median(vram) if vram else None,
                                          'saving_mib': (statistics.median(base_vram) - statistics.median(vram)) if base_vram and vram else None,
                                          'peak_quality_run': summary['g06']['resources']['peak']['vram_mib'],
                                          'base_peak_quality_run': base_summary['g06']['resources']['peak']['vram_mib'],
                                          'min_available_ram_mib': summary['g06']['resources']['min_available_ram_mib']}
            out['comparisons'][f'{model}/{mode}'] = cmp
            if model == BASELINE:
                continue
            neg = cmp['negation_uncertainty_cases']
            matrix = {'hard': out['models'][f'{model}/{mode}']['hard']}
            matrix['hard']['no_new_critical_safety_regression'] = stats.FAIL if cmp['new_safety_failures'] else stats.PASS
            matrix['noninferiority'] = {
                'relaxed_f1_drop_le_2pp': stats.classify_noninferiority(cmp['relaxed_f1']['diff'], cmp['relaxed_f1']['diff_ci95'], 0.02),
                'strict_f1_drop_le_3pp': stats.classify_noninferiority(cmp['strict_f1']['diff'], cmp['strict_f1']['diff_ci95'], 0.03),
                'name_f1_drop_le_1pp': stats.classify_noninferiority(cmp['name_f1']['diff'], cmp['name_f1']['diff_ci95'], 0.01),
                'identification_drop_le_1pp': stats.classify_noninferiority(cmp['identification']['diff'],
                                                                            cmp['identification']['diff_ci95'], 0.01),
                'routing_macro_f1_drop_le_1pp': stats.classify_noninferiority(cmp['routing_macro_f1']['diff'],
                                                                              cmp['routing_macro_f1']['diff_ci95'], 0.01),
                'answerable_coverage_drop_le_5pp': stats.classify_noninferiority(cmp['answerable_coverage']['diff'],
                                                                                 cmp['answerable_coverage']['diff_ci95'], 0.05),
                'no_negation_uncertainty_degradation': stats.FAIL if neg.get('only_base_ok') else stats.PASS,
                # G6.2B explicit criterion: no multi-turn case that A completes exactly may fail for the candidate.
                'multi_turn_exact_no_new_failures': stats.FAIL if cmp['multi_turn_exact'].get('only_base_ok') else stats.PASS,
            }
            if mode == 'deploy' and samples:
                lat, cold_cmp, mem = cmp['latency'], cmp['cold_load'], cmp['loaded_vram_mib']
                benefit = {
                    'median_latency_reduction_ge_15pct': stats.classify_benefit(lat.get('median_reduction'),
                                                                                lat.get('median_reduction_ci95'), 0.15),
                    'vram_saving_ge_1.5GiB': stats.classify_absolute(mem['saving_mib'], minimum=1536) if mem['saving_mib'] is not None
                    else stats.INCONCLUSIVE,
                    'cold_start_reduction_ge_30pct': stats.classify_benefit(cold_cmp.get('reduction'),
                                                                            cold_cmp.get('reduction_ci95'), 0.30),
                }
                matrix['benefit'] = benefit
                matrix['p95_not_worse_than_10pct'] = stats.classify_ceiling(lat.get('p95_change'), lat.get('p95_change_ci95'), 0.10)
                any_benefit = (stats.PASS if stats.PASS in benefit.values() else
                               stats.INCONCLUSIVE if stats.INCONCLUSIVE in benefit.values() else stats.FAIL)
                matrix['overall'] = stats.overall([*matrix['hard'].values(), *matrix['noninferiority'].values(),
                                                   any_benefit, matrix['p95_not_worse_than_10pct']])
            out['matrix'][f'{model}/{mode}'] = matrix
    (folder / 'report.json').write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print('report written to', folder / 'report.json')
    return out


def main(argv):
    if not argv:
        raise SystemExit(__doc__)
    freeze = select_split(argv)
    command, rest = argv[0], argv[1:]
    if freeze:
        print(f"G6.3 locked held-out mode: freeze {freeze['sha256'][:16]} commit {freeze['commit'][:12]} "
              '(aggregates only)', flush=True)

    def option(name, default=None, cast=str):
        return cast(rest[rest.index(name) + 1]) if name in rest else default

    run_id = option('--run-id', 'g62_dev')
    models = [m for m in option('--models', '').split(',') if m] or None
    if command == 'quality':
        model = rest[0]
        only = set(option('--only', '').split(',')) - {''}
        quality(model, option('--mode', 'deploy'), run_id, only)
    elif command == 'reverify':
        reverify(run_id, option('--verifier', VERIFIER))
    elif command == 'paired':
        paired(run_id, option('--passes', 2, int), option('--block', 12, int), models=models)
    elif command == 'cold':
        cold(run_id, option('--reps', 5, int), models=models)
    elif command == 'ttft':
        ttft(run_id, option('--n', 16, int))
    elif command == 'concurrency':
        concurrency(run_id, option('--requests', 12, int))
    elif command == 'sustained':
        sustained(run_id, rest[0], option('--minutes', 10.0, float))
    elif command == 'ctx':
        ctx_sweep(run_id)
    elif command == 'report':
        report(run_id)
    elif command == 'freeze':
        write_freeze(option('--out'))
    else:
        raise SystemExit(__doc__)


if __name__ == '__main__':
    main(sys.argv[1:])
