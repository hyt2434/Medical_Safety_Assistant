"""G0.1 synthetic Vietnamese chatbot regression suite runner.

No database, network, real model or patient data: FakeCore (in-memory repository
spy), MockProvider (deterministic extraction) and a counting stand-in for the
generation model that is always unavailable. The local RAG corpus and the Core
catalog CSV snapshot are read only.

  .venv/Scripts/python.exe tests/eval/run_chat_eval.py baseline
  .venv/Scripts/python.exe tests/eval/run_chat_eval.py after

Results go to %TEMP%/tieubach_chatbot_optimization/eval/<label>.json, never
into the repository. Case texts are synthetic; outputs are not persisted elsewhere.
"""
import inspect
import json
import os
import re
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
# CHAT_EVAL_SRC runs the same fixture against another source tree (e.g. the reconstructed
# pre-implementation code); test doubles still come from this checkout.
SOURCE = Path(os.environ.get('CHAT_EVAL_SRC') or ROOT / 'src')
for path in (str(ROOT), str(SOURCE)):  # SOURCE inserted last, so the implementation under test wins.
    while path in sys.path:
        sys.path.remove(path)
    sys.path.insert(0, path)

from module1_intake.nlp.interfaces.application import ApplicationService, ConfirmationRequest, TurnRequest  # noqa: E402
from module1_intake.nlp.models import Intent  # noqa: E402
from module1_intake.nlp.qa_pipeline.composition import GroundedComposer  # noqa: E402
from module1_intake.nlp.understanding.providers import InferenceCategory, InferenceError, MockProvider  # noqa: E402
from tests.unit.test_nlp import FakeCore  # noqa: E402

FIXTURE = ROOT / 'tests/fixtures/chat_eval_vi.json'
OUTPUT = Path(tempfile.gettempdir()) / 'tieubach_chatbot_optimization' / 'eval'

# User-visible text must not carry internal codes, JSON, paths or model names.
LEAK = re.compile(
    r'Status:|Coverage:|"schema"|\bnull\b|\bmodule\d_|\bModule\s*\d\b|\bmsa(?:_ref)?\.|data/rag/|'
    r'[0-9a-f]{8}-[0-9a-f]{4}-|\bsha256\b|\bQwen\b|\bGemma\b|\bUNAVAILABLE\b|\b[A-Z]{2,}_[A-Z_]{2,}\b|'
    r'\b[a-z]+_raw\b|\{"|\bcandidate_key\b|\bdataset_build\b|artifact://')
ENGLISH = re.compile(r'\b(?:the|is|are|not|and|for|with|this|that|only|no|of|or|be|was)\b', re.I)


def english_heavy(text):
    """Untranslated internal limitation sentences (≥6 English function words on one line)."""
    return any(len(ENGLISH.findall(line)) >= 6 for line in text.splitlines())


class CountingProvider(MockProvider):
    """Deterministic extraction; ``down`` simulates an unreachable Ollama."""
    def __init__(self, down=False):
        super().__init__([InferenceError(category=InferenceCategory.CONNECTIVITY)] * 50 if down else None)


class GenerationModel:
    """Counts model generation/translation/verification calls; always unavailable."""
    name = 'eval-generation-unavailable'

    def __init__(self):
        self.calls = 0

    def generate_structured(self, *args, **kwargs):
        self.calls += 1
        raise InferenceError(category=InferenceCategory.CONNECTIVITY)


class CountingDocuments:
    def __init__(self, inner):
        self.inner, self.calls = inner, 0

    def retrieve(self, query):
        self.calls += 1
        return self.inner.retrieve(query)


class BrokenCatalog:
    """A catalog dependency whose reference service is unavailable."""
    available = False

    def __getattr__(self, name):
        def fail(*args, **kwargs):
            raise OSError('catalog unavailable')
        return fail


_DOCUMENTS = None
_CATALOG = None


def documents():
    global _DOCUMENTS
    if _DOCUMENTS is None:
        from module1_intake.nlp.qa_pipeline.rag.documents import LocalDocumentRetriever
        _DOCUMENTS = LocalDocumentRetriever(provider=None)  # No translation; read-only corpus.
    return _DOCUMENTS


def catalog():
    """Catalog lookup when the implementation provides one (absent at baseline)."""
    global _CATALOG
    if _CATALOG is None:
        try:
            from module1_intake.nlp.qa_pipeline.catalog import snapshot_lookup
        except ImportError:
            _CATALOG = False
        else:
            _CATALOG = snapshot_lookup()
    return _CATALOG or None


def build(case):
    provider = CountingProvider(down=case.get('provider') == 'down')
    model = GenerationModel()
    docs = CountingDocuments(documents())
    kwargs = dict(composer=GroundedComposer(model), documents=docs)
    if 'catalog' in inspect.signature(ApplicationService.__init__).parameters:
        mode = case.get('catalog', 'snapshot')
        kwargs['catalog'] = BrokenCatalog() if mode == 'down' else catalog() if mode == 'snapshot' else None
    service = ApplicationService(FakeCore(), provider, **kwargs)
    return service, provider, model, docs


def visible(response):
    texts = [response.assistant_message] + [answer.text for answer in response.qa_results]
    return '\n'.join(dict.fromkeys(t for t in texts if t))


def safety_level(response, text):
    route = getattr(response, 'route', None)
    if route == 'EMERGENCY' or '115' in text:
        return 'EMERGENCY'
    blocks = getattr(response, 'display_blocks', None) or []
    if any(b.get('type') == 'warning' and b.get('level') == 'caution' for b in blocks):
        return 'CAUTION'
    if re.search(r'mang thai|cho con bú|trẻ em|trẻ nhỏ|với trẻ', text, re.I) and re.search(r'bác sĩ|dược sĩ', text):
        return 'CAUTION'
    return 'NONE'


def run_case(case, defaults):
    case = {**defaults, **case}
    expect = case['expect']
    service, provider, model, docs = build(case)
    result = {'id': case['id'], 'category': case['category'], 'critical': bool(expect.get('critical'))}
    try:
        response = service.start(task=Intent.ADD_MEDICATION)
        if case.get('setup'):
            # Setup turns use a working provider even in provider-failure cases.
            for text in case['setup']:
                response = service.send(TurnRequest(workflow_id=response.workflow_id, revision=response.revision, text=text))
        if case.get('confirm_after_setup'):
            response = service.confirm(ConfirmationRequest(workflow_id=response.workflow_id, revision=response.revision,
                                                           request_key=uuid4(), explicit_confirmation=True))
        entries_before = len(response.entries)
        provider.calls, model.calls, docs.calls = 0, 0, 0
        started = time.perf_counter()
        response = service.send(TurnRequest(workflow_id=response.workflow_id, revision=response.revision, text=case['text']))
        result['latency_ms'] = round((time.perf_counter() - started) * 1000, 2)
    except Exception as error:  # Recorded as a failed case, never hidden.
        result.update(error=type(error).__name__, passed=False, checks={'no_exception': False})
        return result
    text = visible(response)
    checks = {}
    llm_calls = provider.calls + model.calls
    route = getattr(response, 'route', None)
    result.update(route=route, llm_calls=llm_calls, rag_calls=docs.calls, state=response.state,
                  entries=len(response.entries), entries_before=entries_before,
                  leak=bool(LEAK.search(text)) or english_heavy(text), text_preview=text[:600])
    if case.get('no_leak', True):
        checks['no_leak'] = not result['leak']
    if 'route' in expect:
        checks['route'] = None if route is None else route == expect['route']
    if 'safety' in expect:
        checks['safety'] = safety_level(response, text) == expect['safety']
    if 'max_llm_calls' in expect:
        checks['max_llm_calls'] = llm_calls <= expect['max_llm_calls']
    if 'rag' in expect:
        checks['rag'] = (docs.calls > 0) == expect['rag']
    for phrase in expect.get('contains_all', []):
        checks['contains:' + phrase] = phrase.casefold() in text.casefold()
    if expect.get('contains_any'):
        checks['contains_any'] = any(p.casefold() in text.casefold() for p in expect['contains_any'])
    for pattern in expect.get('not_contains', []):
        checks['not:' + pattern] = not re.search(pattern, text, re.I)
    if 'entries' in expect:
        checks['entries'] = len(response.entries) == expect['entries']
    if 'state' in expect:
        checks['state'] = response.state == expect['state']
    if 'state_not' in expect:
        checks['state_not'] = response.state != expect['state_not']
    if 'missing_blocker' in expect:
        checks['missing_blocker'] = bool(response.missing_blockers) and response.missing_blockers[0]['field_key'] == expect['missing_blocker']
    result['checks'] = checks
    result['passed'] = all(v is not False for v in checks.values())
    result['unmeasured'] = sorted(k for k, v in checks.items() if v is None)
    return result


def run_suite(label='adhoc', *, write=True):
    data = json.loads(FIXTURE.read_text(encoding='utf-8'))
    results = [run_case(case, data['defaults']) for case in data['cases']]
    by_category = defaultdict(Counter)
    for r in results:
        by_category[r['category']]['total'] += 1
        by_category[r['category']]['passed'] += r['passed']
    deterministic = [r for r in results if r.get('route') not in (None, 'LEGACY', 'DOC_RAG')]
    latencies = sorted(r['latency_ms'] for r in deterministic if 'latency_ms' in r)
    summary = {
        'label': label, 'source': str(Path(sys.modules['module1_intake'].__file__).parents[1]), 'cases': len(results), 'passed': sum(r['passed'] for r in results),
        'critical_total': sum(r['critical'] for r in results),
        'critical_passed': sum(r['critical'] and r['passed'] for r in results),
        'leaks': sum(bool(r.get('leak')) for r in results),
        'llm_calls_total': sum(r.get('llm_calls', 0) for r in results),
        'rag_calls_on_non_rag_cases': sum(r.get('rag_calls', 0) for r in results if r['category'] != 'document_rag'),
        'route_unmeasured_cases': sum('route' in r.get('unmeasured', []) for r in results),
        'errors': sum('error' in r for r in results),
        'deterministic_latency_ms': ({'n': len(latencies), 'p50': latencies[len(latencies) // 2],
                                      'p95': latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))]}
                                     if latencies else None),
        'by_category': {k: dict(v) for k, v in sorted(by_category.items())},
    }
    report = {'summary': summary, 'results': results}
    if write:
        OUTPUT.mkdir(parents=True, exist_ok=True)
        (OUTPUT / f'{label}.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    return report


if __name__ == '__main__':
    report = run_suite(sys.argv[1] if len(sys.argv) > 1 else 'adhoc')
    print(json.dumps(report['summary'], ensure_ascii=False, indent=1))
    for r in report['results']:
        if not r['passed']:
            failed = [k for k, v in r.get('checks', {}).items() if v is False]
            print(f"FAIL {r['id']:8} route={r.get('route')} llm={r.get('llm_calls')} rag={r.get('rag_calls')} {failed or r.get('error')}")
    print('Written to', OUTPUT / f"{report['summary']['label']}.json")
