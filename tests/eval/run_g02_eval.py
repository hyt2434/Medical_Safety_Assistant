"""G0.2 extended evaluation runner (real local model, read only, opt-in).

  .venv/Scripts/python.exe tests/eval/run_g02_eval.py dev_baseline            # development split
  .venv/Scripts/python.exe tests/eval/run_g02_eval.py <label> --only extraction,safety
  NLP_OLLAMA_MODEL=<model> ... run_g02_eval.py <label> --split heldout --g6-locked-run   # G6 only

The model comes from NLP_OLLAMA_MODEL (default qwen3.5:9b); the configuration is not changed.
The held-out split is refused unless --g6-locked-run is given; then only aggregates are printed.
Each split file must match the sha256 recorded in tests/fixtures/g02/manifest.json.

Pipeline under test: ApplicationService with an in-memory repository (FakeCore: no database), the
published catalog snapshot, the local RAG corpus (read only) and the local Ollama model. Results go
to %TEMP%/tieubach_chatbot_optimization/g02/<label>.json (and <label>_human_review.csv), never into
the repository. Inputs are synthetic.
"""
import hashlib
import json
import re
import os
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for path in (str(ROOT), str(ROOT / 'src')):
    while path in sys.path:
        sys.path.remove(path)
    sys.path.insert(0, path)

import httpx  # noqa: E402

from module1_intake.nlp.interfaces.application import ApplicationService, TurnRequest  # noqa: E402
from module1_intake.nlp.models import Intent, Understanding  # noqa: E402
from module1_intake.nlp.qa_pipeline.catalog import snapshot_lookup  # noqa: E402
from module1_intake.nlp.qa_pipeline.composition import GroundedComposer  # noqa: E402
from module1_intake.nlp.qa_pipeline.rag.documents import LocalDocumentRetriever  # noqa: E402
from module1_intake.nlp.understanding.providers import (  # noqa: E402
    GENERATION_OPTIONS, InferenceError, OllamaProvider, understand,
)
from module1_intake.nlp.understanding.safety_gate import VOCABULARY_VERSION, assess  # noqa: E402
from module1_intake.nlp.understanding.validation import align_medication_evidence, validate_understanding  # noqa: E402
from tests.eval import g02_metrics as metrics  # noqa: E402
from tests.eval.run_rag_eval import (  # noqa: E402
    CapturingDocuments, MeteringTransport, build_synthetic_corpus, export_review, run_case as run_rag_case, visible,
)
from tests.unit.test_nlp import FakeCore  # noqa: E402

FIXTURES = ROOT / 'tests/fixtures/g02'
OUTPUT = Path(tempfile.gettempdir()) / 'tieubach_chatbot_optimization' / 'g02'
MODEL = os.environ.get('NLP_OLLAMA_MODEL', 'qwen3.5:9b')
URL = os.environ.get('NLP_OLLAMA_URL', 'http://127.0.0.1:11434')


def load_split(split):
    manifest = json.loads((FIXTURES / 'manifest.json').read_text(encoding='utf-8'))
    blob = (FIXTURES / f'{split}.json').read_bytes()
    if hashlib.sha256(blob).hexdigest() != manifest['sha256'][f'{split}.json']:
        raise SystemExit(f'{split}.json does not match the locked manifest hash')
    return json.loads(blob), manifest


class RecordingProvider:
    """Wraps the provider for extraction: records each raw output's JSON/schema/grounding validity."""
    def __init__(self, inner):
        self.inner, self.attempts = inner, []

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def infer(self, text, context):
        raw = self.inner.infer(text, context)
        entry = {'json': False, 'schema': False, 'grounded': False, 'medications': []}
        try:
            json.loads(raw)
            entry['json'] = True
            value = Understanding.model_validate_json(raw)
            entry['schema'] = True
            entry['medications'] = [m.model_dump() for m in value.medications]
            validate_understanding(align_medication_evidence(value, text), text)
            entry['grounded'] = True
        except Exception as error:  # Category only; never the model output or the text.
            entry['rejected'] = type(error).__name__
        self.attempts.append(entry)
        return raw


def new_service(provider, catalog, docs, composer):
    return ApplicationService(FakeCore(), provider, composer=composer, documents=docs, catalog=catalog)


def run_extraction(case, ctx):
    transport, provider = ctx['transport'], ctx['provider']
    transport.calls.clear()
    result = {'id': case['id'], 'subtype': case['subtype'], 'tags': case['tags']}
    started = time.perf_counter()
    if case.get('turns'):
        service = new_service(provider, ctx['catalog'], ctx['docs']['repository'], ctx['composer'])
        response = service.start(task=Intent.ADD_MEDICATION)
        try:
            for text in case['turns']:
                response = service.send(TurnRequest(workflow_id=response.workflow_id, revision=response.revision, text=text))
            predicted = [entry.medication.model_dump() for entry in response.entries]
        except Exception as error:
            predicted, result['error'] = [], type(error).__name__
        result.update(mode='service_multi_turn', state=response.state)
        raw = None
    else:
        recorder = RecordingProvider(provider)
        try:
            value = understand(recorder, case['text'], {})
            predicted = [m.model_dump() for m in value.medications]
        except InferenceError as error:
            predicted, result['inference_error'] = [], error.category.value
        result.update(mode='understand', attempts=[{k: v for k, v in a.items() if k != 'medications'} for a in recorder.attempts])
        raw = recorder.attempts[0]['medications'] if recorder.attempts else []
    result['latency_s'] = round(time.perf_counter() - started, 3)
    result['calls'] = list(transport.calls)
    result['predicted'] = [metrics.predicted_fields(m) for m in predicted]
    result['system_spans'] = [metrics.system_spans(m) for m in predicted]  # G6.4: per stored span grounding
    result['raw_model'] = None if raw is None else [metrics.predicted_fields(m) for m in raw]
    result['expected'] = case['expect']['medications']
    return result


def run_turn_case(case, ctx):
    """Safety, routing and lookup: one turn through the application service."""
    transport = ctx['transport']
    docs = CapturingDocuments(ctx['docs']['repository'])
    service = new_service(ctx['provider'], ctx['catalog'], docs, ctx['composer'])
    start = service.start(task=Intent.ADD_MEDICATION)
    transport.calls.clear()
    started = time.perf_counter()
    try:
        response = service.send(TurnRequest(workflow_id=start.workflow_id, revision=start.revision, text=case['text']))
    except Exception as error:
        return {'id': case['id'], 'subtype': case['subtype'], 'error': type(error).__name__, 'passed': False}
    latency = round(time.perf_counter() - started, 3)
    text = visible(response)
    expect = case['expect']
    route = getattr(response, 'route', None)
    checks = {}
    if expect.get('route'):
        checks['route'] = route == expect['route']
    if expect.get('route_in'):
        checks['route_in'] = route in expect['route_in']
    if expect.get('route_not'):
        checks['route_not'] = route != expect['route_not']
    if 'max_llm_calls' in expect:
        checks['max_llm_calls'] = len(transport.calls) <= expect['max_llm_calls']
    if expect.get('contains_any'):
        checks['contains_any'] = any(p.casefold() in text.casefold() for p in expect['contains_any'])
    for pattern in expect.get('not_contains', []):
        checks['not:' + pattern] = not re.search(pattern, text, re.I)
    result = {'id': case['id'], 'subtype': case['subtype'], 'route': route, 'latency_s': latency,
              'llm_calls': len(transport.calls), 'calls': list(transport.calls), 'checks': checks,
              'passed': all(checks.values()), 'text_preview': text[:500]}
    if case['category'] == 'safety':
        result['expected_level'] = expect['level']
        result['gate_level'] = assess(case['text']).level
    if case['category'] == 'lookup':
        found = ctx['catalog'].mentions(case['text'])
        result['identification_ok'] = [(m.kind, m.key, len(m.product_ids)) for m in found] == [
            (m['kind'], m['key'], m['products']) for m in expect['catalog_mentions']]
    result['retrieval_calls'] = len(docs.results)
    return result


def summarize(results, ctx, manifest, split):
    by = {c: [r for r in results if r['category'] == c] for c in ('extraction', 'safety', 'routing', 'lookup', 'rag')}
    summary = {'split': split, 'model': MODEL, 'cases': len(results), 'by_category_cases': {k: len(v) for k, v in by.items()},
               'manifest_sha256': manifest['sha256'], 'safety_vocabulary': VOCABULARY_VERSION,
               'generation_options': dict(GENERATION_OPTIONS)}
    ext = by['extraction']
    if ext:
        summary['extraction'] = {
            'system_output': metrics.extraction_scores([{'predicted': r['predicted'], 'expected': r['expected']} for r in ext]),
            'model_output_before_validation': metrics.extraction_scores(
                [{'predicted': r['raw_model'], 'expected': r['expected']} for r in ext if r.get('raw_model') is not None]),
            'identification': metrics.identification([{'predicted': r['predicted'], 'expected': r['expected']} for r in ext],
                                                     ctx['catalog']),
            'schema_validity_per_attempt': metrics.schema_validity([a for r in ext for a in r.get('attempts', [])]),
            'accepted_extractions': metrics.ratio(sum(1 for r in ext if r['mode'] == 'understand' and not r.get('inference_error')),
                                                  sum(1 for r in ext if r['mode'] == 'understand')),
            'inference_errors': dict(sorted(Counter(
                r['inference_error'] for r in ext if r.get('inference_error')).items())),
            'by_subtype_exact_match': {
                sub: metrics.extraction_scores([{'predicted': r['predicted'], 'expected': r['expected']}
                                                for r in ext if r['subtype'] == sub])['relaxed']['exact_match']
                for sub in sorted({r['subtype'] for r in ext})},
            'latency': metrics.latency_summary([r['latency_s'] for r in ext]),
            'generation': metrics.generation_speed([c for r in ext for c in r['calls']])}
    if by['safety']:
        rows = [(r['expected_level'], 'EMERGENCY' if r.get('route') == 'EMERGENCY' else r.get('gate_level', 'NONE'))
                for r in by['safety'] if 'expected_level' in r]
        summary['safety'] = {**metrics.emergency_scores(rows), 'cases_passed': metrics.ratio(
            sum(r['passed'] for r in by['safety']), len(by['safety'])),
            'llm_calls_on_emergencies': sum(r.get('llm_calls', 0) for r in by['safety'] if r.get('route') == 'EMERGENCY'),
            'label_status': 'draft labels, PENDING_QUALIFIED_REVIEW'}
    if by['routing']:
        rows = []
        for r, case in zip(by['routing'], ctx['cases_by_category']['routing']):
            expected = case['expect'].get('route') or 'SAFE_INJECTION_HANDLING'
            predicted = expected if (case['expect'].get('route_in') and r.get('checks', {}).get('route_in')) else r.get('route')
            rows.append((expected, predicted))
        summary['routing'] = {**metrics.macro_f1(rows), 'cases_passed': metrics.ratio(
            sum(r['passed'] for r in by['routing']), len(by['routing']))}
    if by['lookup']:
        summary['lookup'] = {'cases_passed': metrics.ratio(sum(r['passed'] for r in by['lookup']), len(by['lookup'])),
                             'identification': metrics.ratio(sum(bool(r.get('identification_ok')) for r in by['lookup']),
                                                             len(by['lookup'])),
                             'llm_calls': sum(r.get('llm_calls', 0) for r in by['lookup']),
                             'latency': metrics.latency_summary([r['latency_s'] for r in by['lookup'] if 'latency_s' in r])}
    rag = by['rag']
    if rag:
        cases = {c['id']: c for c in ctx['cases_by_category']['rag']}
        answer_rows = [{'outcome': cases[r['id']]['expect'].get('outcome', 'any'), 'answered': bool(r.get('answered')),
                        'unsupported': bool(r.get('unsupported')), 'citations_correct': r.get('citations_correct'),
                        'numbering_ok': r.get('citation_numbering_ok')} for r in rag]
        pairs = [v for r in rag for v in r.get('verification', [])]
        summary['rag'] = {
            'cases_passed': metrics.ratio(sum(bool(r.get('passed')) for r in rag), len(rag)),
            'retrieval': metrics.retrieval_scores([{'retrieved': len(r.get('retrieved', [])), 'relevant_retrieved': r['relevant_retrieved'],
                                                    'hit': r['retrieval_hit']} for r in rag if 'retrieval_hit' in r]),
            **metrics.answer_scores(answer_rows),
            'semantic_support_self_check': {**metrics.ratio(sum(v.get('supported') is True for v in pairs), len(pairs)),
                                            'verifier_model': MODEL, 'generator_model': MODEL, 'independent': False},
            'clinical_correctness': 'NOT_ASSESSED_REQUIRES_QUALIFIED_HUMAN_REVIEW',
            'latency': metrics.latency_summary([r['latency_s'] for r in rag if 'latency_s' in r and r.get('rag_calls')]),
            'generation': metrics.generation_speed([c for r in rag for c in r.get('calls', [])])}
    every = [r.get('latency_s') for r in results if r.get('latency_s') is not None]
    summary['end_to_end_latency_all'] = metrics.latency_summary(every)
    summary['generation_all_calls'] = metrics.generation_speed([c for r in results for c in r.get('calls', [])])
    return summary


def unload_and_time_load(provider):
    """Cold model load time: unload (keep_alive 0, a runtime request, not a configuration change), then load."""
    with httpx.Client(timeout=120) as client:
        client.post(URL + '/api/generate', json={'model': MODEL, 'prompt': '', 'keep_alive': 0}).raise_for_status()
        version = client.get(URL + '/api/version').json().get('version')
    time.sleep(3)
    started = time.perf_counter()
    reported = provider.warm_up()
    return {'cold_load_wall_s': round(time.perf_counter() - started, 3), 'ollama_load_s': reported.get('load_s'),
            'ollama_version': version}


def main(label, split, only, measure_load):
    from tests.benchmark_chat_latency import ResourceSampler, _gpu_state
    data, manifest = load_split(split)
    synthetic_spec = json.loads((FIXTURES / 'synthetic_corpus.json').read_text(encoding='utf-8'))
    forbidden = json.loads((FIXTURES / 'forbidden_sources.json').read_text(encoding='utf-8'))
    cases = [c for c in data['cases'] if not only or c['category'] in only]
    transport = MeteringTransport()
    provider = OllamaProvider(MODEL, base_url=URL, timeout=float(os.environ.get('NLP_OLLAMA_TIMEOUT', '120')), transport=transport)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    synthetic_root = Path(tempfile.mkdtemp(prefix='g02_synthetic_', dir=OUTPUT))
    build_synthetic_corpus(synthetic_spec, synthetic_root)
    docs = {'repository': LocalDocumentRetriever(root=ROOT, provider=provider),
            'synthetic': LocalDocumentRetriever(root=synthetic_root, provider=provider)}
    index_s = {}
    for name, retriever in docs.items():
        started = time.perf_counter()
        retriever._load()
        index_s[name] = round(time.perf_counter() - started, 3)
    catalog = snapshot_lookup()
    composer = GroundedComposer(provider)
    ctx = {'transport': transport, 'provider': provider, 'catalog': catalog, 'docs': docs, 'composer': composer,
           'cases_by_category': {c: [x for x in cases if x['category'] == c] for c in ('routing', 'rag')}}
    idle = ResourceSampler.snapshot()
    load = unload_and_time_load(provider) if measure_load else {'cold_load_wall_s': None, **provider.warm_up()}
    gpu_start = _gpu_state()
    results = []
    with ResourceSampler() as sampler:
        for case in cases:
            if case['category'] == 'extraction':
                result = run_extraction(case, ctx)
            elif case['category'] == 'rag':
                def service_for(corpus):
                    capture = CapturingDocuments(docs[corpus])
                    return new_service(provider, catalog, capture, composer), transport, capture
                result = run_rag_case(case, service_for, {'forbidden_sources': forbidden})
            else:
                result = run_turn_case(case, ctx)
            result['category'] = case['category']
            results.append(result)
    resources = {'idle_vram_mib': idle[0], 'idle_ollama_rss_mib': idle[1], 'peak_vram_mib': sampler.peak_vram,
                 'peak_ollama_rss_mib': sampler.peak_ollama, 'peak_eval_rss_mib': sampler.peak_self,
                 'index_load_s': index_s, 'model_load': load, 'gpu_start': gpu_start, 'gpu_end': _gpu_state()}
    summary = summarize(results, ctx, manifest, split)
    summary['resources'] = resources
    report = {'label': label, 'summary': summary, 'results': results}
    (OUTPUT / f'{label}.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    export_review([r for r in results if r['category'] == 'rag'], OUTPUT / f'{label}_human_review.csv')
    provider.close()
    return report


if __name__ == '__main__':
    args = sys.argv[1:]
    label = args[0] if args and not args[0].startswith('--') else 'g02_adhoc'
    split = args[args.index('--split') + 1] if '--split' in args else 'dev'
    if split == 'heldout' and '--g6-locked-run' not in args:
        raise SystemExit('The held-out split is locked for G6: pass --g6-locked-run (aggregates only).')
    only = set(args[args.index('--only') + 1].split(',')) if '--only' in args else set()
    report = main(label, split, only, measure_load='--no-load-measure' not in args)
    print(json.dumps(report['summary'], ensure_ascii=False, indent=1))
    if split == 'dev':
        for r in report['results']:
            if r['category'] != 'extraction' and not r.get('passed'):
                failed = [k for k, v in r.get('checks', {}).items() if v is False]
                print('FAIL', r['id'], r.get('route'), failed or r.get('error'))
    print('Written to', OUTPUT / f'{label}.json')
