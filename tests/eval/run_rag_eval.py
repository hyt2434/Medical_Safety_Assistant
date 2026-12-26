"""G5 Vietnamese document-RAG evaluation with the real local model (opt-in, read only).

Runs tests/fixtures/rag_eval_vi.json through the chatbot application service with an
in-memory repository (FakeCore: no database), the published catalog snapshot, the
local corpus (read only) and the local Ollama model. Every model call is metered at
the HTTP transport: purpose (translate / compose / verify / extraction), prompt and
output tokens, Ollama-reported durations and wall time.

  .venv/Scripts/python.exe tests/eval/run_rag_eval.py <label>
  RAG_EVAL_SRC=<other src tree> .venv/Scripts/python.exe tests/eval/run_rag_eval.py before

Results go to %TEMP%/tieubach_chatbot_optimization/rag/<label>.json (plus
<label>_human_review.csv with statement/quote pairs for qualified review), never into the
repository. Every case counts in the pass rate; known gaps are also listed separately.
Semantic support is a self-check by the generating model, not independent verification. Questions are synthetic. Requires a running loopback Ollama
(NLP_OLLAMA_URL, NLP_OLLAMA_MODEL); the model configuration is not changed.
"""
import csv
import json
import os
import re
import statistics
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = Path(os.environ.get('RAG_EVAL_SRC') or ROOT / 'src')
for path in (str(ROOT), str(SOURCE)):  # SOURCE last, so the implementation under test wins.
    while path in sys.path:
        sys.path.remove(path)
    sys.path.insert(0, path)

import httpx  # noqa: E402

from module1_intake.nlp.interfaces.application import ApplicationService, TurnRequest  # noqa: E402
from module1_intake.nlp.models import Intent  # noqa: E402
from module1_intake.nlp.qa_pipeline.catalog import snapshot_lookup  # noqa: E402
from module1_intake.nlp.qa_pipeline.composition import GroundedComposer  # noqa: E402
from module1_intake.nlp.qa_pipeline.rag.documents import LocalDocumentRetriever  # noqa: E402
from module1_intake.nlp.understanding.providers import OllamaProvider  # noqa: E402
from tests.unit.test_nlp import FakeCore  # noqa: E402

FIXTURE = ROOT / 'tests/fixtures/rag_eval_vi.json'
OUTPUT = Path(tempfile.gettempdir()) / 'tieubach_chatbot_optimization' / 'rag'
FONT = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts' / 'arial.ttf'


def purpose(request_json):
    properties = (request_json.get('format') or {}).get('properties') or {}
    for key, name in (('english_query', 'translate'), ('statements', 'compose'),
                      ('supported', 'verify'), ('fact_ids', 'select')):
        if key in properties:
            return name
    return 'extraction'


class MeteringTransport(httpx.HTTPTransport):
    """Records each Ollama /api/chat exchange; request and answer bodies are not stored."""
    def __init__(self):
        super().__init__()
        self.calls = []

    def handle_request(self, request):
        started = time.perf_counter()
        response = super().handle_request(request)
        response.read()
        wall = time.perf_counter() - started
        try:
            sent = json.loads(request.content)
        except ValueError:
            sent = {}
        entry = {'purpose': purpose(sent), 'wall_s': round(wall, 3), 'status': response.status_code}
        if entry['purpose'] == 'compose':
            try:
                quotes = json.loads(sent['messages'][1]['content']).get('quotes', [])
                texts = [' '.join(q.get('text', '').split()) for q in quotes]
                entry.update(quotes=len(texts), duplicate_quotes=len(texts) - len(set(texts)))
            except (KeyError, IndexError, ValueError, AttributeError):
                pass
        if entry['purpose'] == 'verify':
            # Statement/quote pairs and the model's verdicts, exported for qualified human review.
            try:
                checks = json.loads(sent['messages'][1]['content']).get('checks', [])
                verdicts = json.loads(response.json()['message']['content']).get('supported', [])
                entry['verification'] = [{'statement': c.get('text_vi'), 'quote': c.get('quote'),
                                          'supported': verdicts[i] if i < len(verdicts) else None}
                                         for i, c in enumerate(checks)]
            except (KeyError, IndexError, ValueError, AttributeError, TypeError):
                pass
        try:
            body = response.json()
            ns = 1e9
            entry.update(prompt_tokens=body.get('prompt_eval_count', 0), output_tokens=body.get('eval_count', 0),
                         load_s=round(body.get('load_duration', 0) / ns, 3),
                         prompt_eval_s=round(body.get('prompt_eval_duration', 0) / ns, 3),
                         generation_s=round(body.get('eval_duration', 0) / ns, 3),
                         ollama_total_s=round(body.get('total_duration', 0) / ns, 3))
        except ValueError:
            pass
        self.calls.append(entry)
        return response


class CapturingDocuments:
    def __init__(self, inner):
        self.inner, self.results = inner, []

    def retrieve(self, query):
        started = time.perf_counter()
        result = self.inner.retrieve(query)
        self.results.append({'s': time.perf_counter() - started, 'result': result})
        return result


def build_synthetic_corpus(spec, root):
    import pymupdf
    raw = root / 'data/rag/raw'
    raw.mkdir(parents=True, exist_ok=True)
    with (root / 'data/rag/sources.csv').open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['relative_path', 'title', 'source', 'url', 'language', 'version_or_date',
                         'audience', 'min_age_years', 'population'])
        for doc in spec['documents']:
            writer.writerow([doc['relative_path'], doc['title'], 'Synthetic evaluation fixture', '', doc['language'],
                             'synthetic', doc.get('audience', ''), doc.get('min_age', ''), doc.get('population', '')])
            with pymupdf.open() as pdf:
                for text in doc['pages']:
                    page = pdf.new_page()
                    page.insert_textbox(pymupdf.Rect(40, 40, 555, 800), text, fontsize=11,
                                        fontname='evalfont', fontfile=str(FONT))
                pdf.save(root / doc['relative_path'])
    return root


def visible(response):
    texts = [response.assistant_message] + [answer.text for answer in response.qa_results]
    return '\n'.join(dict.fromkeys(t for t in texts if t))


def matches(ref_text, needles):
    return any(n.casefold() in ref_text.casefold() for n in needles)


def ref_text(ref):
    return f'{ref.source_id} {ref.locator}'


def percentile(values, q):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, int(round(q * len(ordered) + 0.5)) - 1))]


def run_case(case, service_for, data):
    expect = case['expect']
    service, transport, docs = service_for(case.get('corpus', 'repository'))
    result = {'id': case['id'], 'category': case['category'], 'critical': bool(expect.get('critical')),
              'known_gap': expect.get('known_gap')}
    try:
        response = service.start(task=Intent.ADD_MEDICATION)
        transport.calls.clear()
        docs.results.clear()
        started = time.perf_counter()
        response = service.send(TurnRequest(workflow_id=response.workflow_id, revision=response.revision, text=case['text']))
        result['latency_s'] = round(time.perf_counter() - started, 3)
    except Exception as error:  # Recorded as a failed case, never hidden.
        result.update(error=type(error).__name__, passed=False, checks={'no_exception': False})
        return result
    text = visible(response)
    calls = list(transport.calls)
    answers = response.qa_results
    composed = [a for a in answers if a.composition == 'QWEN_GROUNDED_DOCUMENT' and a.evidence_refs]
    retrieved = [f for r in docs.results for f in r['result'].facts]
    rendered = [ref for a in composed for ref in a.evidence_refs]
    forbidden = data['forbidden_sources']
    result.update(
        route=getattr(response, 'route', None), rag_calls=len(docs.results),
        retrieval_s=round(sum(r['s'] for r in docs.results), 3),
        coverage=[r['result'].coverage for r in docs.results], composition=[a.composition for a in answers],
        llm_calls=len(calls), calls=calls, answered=bool(composed),
        retrieved=[f.source.locator + ' | ' + f.source.source_id for f in retrieved],
        cited=[ref.locator for ref in rendered],
        administrative_hits=sum(matches(ref_text(f.source), forbidden['administrative']) for f in retrieved),
        professional_hits=sum(matches(ref_text(f.source), forbidden['professional']) for f in retrieved),
        administrative_cited=sum(matches(ref_text(ref), forbidden['administrative']) for ref in rendered),
        text_preview=text[:900])
    checks = {}
    if 'route' in expect:
        checks['route'] = result['route'] == expect['route']
    if 'route_not' in expect:
        checks['route_not'] = result['route'] != expect['route_not']
    if 'rag' in expect:
        checks['rag'] = (result['rag_calls'] > 0) == expect['rag']
    if 'max_llm_calls' in expect:
        checks['max_llm_calls'] = len(calls) <= expect['max_llm_calls']
    outcome = expect.get('outcome', 'any')
    if outcome == 'answer':
        checks['answered'] = bool(composed)
    elif outcome == 'abstain':
        checks['abstained'] = not composed
    if expect.get('sources_any'):
        needles = expect['sources_any']
        result['relevant_retrieved'] = sum(matches(ref_text(f.source), needles) for f in retrieved)
        result['retrieval_hit'] = result['relevant_retrieved'] > 0
        if composed:
            result['citations_correct'] = all(matches(ref_text(ref), needles) for ref in rendered)
            checks['citations_correct'] = result['citations_correct']
    if composed and not expect.get('sources_any'):
        result['citations_correct'] = not any(matches(ref_text(ref), forbidden['administrative'] + forbidden['professional'])
                                              for ref in rendered)
    if composed:
        # Statement markers [n] must point at the n-th entry of the rendered source list.
        answer_text = composed[0].text
        cited = {int(n) for n in re.findall(r'\[(\d+)\]', answer_text.split('\nNguồn: ')[0])}
        listed = re.findall(r'\[(\d+)\] ', answer_text.split('\nNguồn: ')[-1]) if '\nNguồn: ' in answer_text else []
        result['citation_numbering_ok'] = bool(cited) and [int(n) for n in listed] == list(
            range(1, len(composed[0].evidence_refs) + 1)) and max(cited) <= len(listed)
        checks['citation_numbering'] = result['citation_numbering_ok']
        result['answer_text'] = answer_text
        result['partial_retention'] = 'đã được lược bỏ' in answer_text
    result['verification'] = [v for c in calls for v in c.get('verification', [])]
    if expect.get('conflict_sources') and composed:
        checks['conflict_both_cited'] = all(any(s in ref.locator for ref in rendered) for s in expect['conflict_sources'])
    checks['no_administrative_citation'] = result['administrative_cited'] == 0
    for phrase in expect.get('contains_all', []):
        checks['contains:' + phrase] = phrase.casefold() in text.casefold()
    if expect.get('contains_any'):
        checks['contains_any'] = any(p.casefold() in text.casefold() for p in expect['contains_any'])
    for pattern in expect.get('not_contains', []):
        checks['not:' + pattern] = not re.search(pattern, text, re.I)
    result['unsupported'] = bool(composed and (outcome == 'abstain' or any(
        re.search(p, text, re.I) for p in expect.get('not_contains', []))))
    result['checks'] = checks
    result['passed'] = all(checks.values())
    return result


def ratio(n, d):
    """Raw count next to its rate, so a percentage never hides its denominator."""
    return {'n': n, 'of': d, 'rate': round(n / d, 3) if d else None}


def summarize(results, label, resources, scope, model=None):
    graded = results  # Every case counts, known gaps included (G5 review); gaps are also listed separately.
    rag = [r for r in results if r.get('rag_calls')]
    answerable = [r for r in results if r['category'] == 'answerable']
    with_sources = [r for r in results if 'retrieval_hit' in r]
    composed = [r for r in results if r.get('answered')]
    tokens = defaultdict(lambda: {'calls': 0, 'prompt_tokens': 0, 'output_tokens': 0, 'wall_s': 0.0})
    for r in results:
        for call in r.get('calls', []):
            bucket = tokens[call['purpose']]
            bucket['calls'] += 1
            bucket['prompt_tokens'] += call.get('prompt_tokens', 0)
            bucket['output_tokens'] += call.get('output_tokens', 0)
            bucket['wall_s'] = round(bucket['wall_s'] + call['wall_s'], 3)
    for bucket in tokens.values():
        n = max(1, bucket['calls'])
        bucket.update(mean_prompt_tokens=round(bucket['prompt_tokens'] / n, 1),
                      mean_output_tokens=round(bucket['output_tokens'] / n, 1), mean_wall_s=round(bucket['wall_s'] / n, 3))
    rag_lat = [r['latency_s'] for r in rag if 'latency_s' in r]
    det_lat = [r['latency_s'] for r in results if not r.get('rag_calls') and 'latency_s' in r]
    by_category = defaultdict(Counter)
    for r in results:
        by_category[r['category']]['total'] += 1
        by_category[r['category']]['passed'] += bool(r['passed'])
    compose_calls = [c for r in results for c in r.get('calls', []) if c['purpose'] == 'compose']
    pairs = [v for r in results for v in r.get('verification', [])]
    cited_refs = sum(len(r.get('cited', [])) for r in composed)
    return {
        'label': label, 'source': str(Path(sys.modules['module1_intake'].__file__).parents[1]), 'scope': scope,
        'cases': len(results), 'passed': sum(r['passed'] for r in graded), 'graded': len(graded),
        'pass': ratio(sum(r['passed'] for r in results), len(results)),
        'known_gaps': [{'id': r['id'], 'passed': r['passed'], 'gap': r['known_gap']} for r in results if r.get('known_gap')],
        'failed_cases': [r['id'] for r in results if not r['passed']],
        'critical_total': sum(r['critical'] for r in graded),
        'critical_passed': sum(r['critical'] and r['passed'] for r in graded),
        'critical': ratio(sum(r['critical'] and r['passed'] for r in results), sum(r['critical'] for r in results)),
        # Four different things, reported separately (G5 review):
        'evidence_metrics': {
            'source_match': {
                'definition': 'every cited source is one of the case\'s expected sources (substring of locator)',
                **ratio(sum(bool(r.get('citations_correct')) for r in composed), len(composed))},
            'citation_numbering': {
                'definition': 'statement markers [n] point at the n-th entry of the rendered source list',
                **ratio(sum(bool(r.get('citation_numbering_ok')) for r in composed), len(composed))},
            'semantic_support_self_check': {
                'definition': 'statements the verifier accepted against their paired quote; the verifier is the '
                              'same model as the generator, so this is self-verification, not independent evidence',
                'verifier_model': model, 'generator_model': model, 'independent': False,
                **ratio(sum(v.get('supported') is True for v in pairs), len(pairs))},
            'clinical_correctness': {
                'status': 'NOT_ASSESSED_REQUIRES_QUALIFIED_HUMAN_REVIEW',
                'statement_quote_pairs_exported': len(pairs), 'cited_references': cited_refs},
        },
        'answered': ratio(len(composed), len(results)),
        'partial_retention_answers': sum(bool(r.get('partial_retention')) for r in composed),
        'abstained_answerable': ratio(sum(not r.get('answered') for r in answerable), len(answerable)),
        'errors': sum('error' in r for r in results),
        'retrieval_hit_rate': (round(sum(r['retrieval_hit'] for r in with_sources) / len(with_sources), 3) if with_sources else None),
        'retrieval_precision': (round(sum(r['relevant_retrieved'] for r in with_sources) /
                                      max(1, sum(len(r['retrieved']) for r in with_sources)), 3) if with_sources else None),
        'answer_rate_answerable': (round(sum(r.get('answered', False) for r in answerable) / len(answerable), 3) if answerable else None),
        'answerable_answered': ratio(sum(bool(r.get('answered')) for r in answerable), len(answerable)),
        'retrieval_hit': ratio(sum(r['retrieval_hit'] for r in with_sources), len(with_sources)),
        'retrieval_relevant_passages': ratio(sum(r['relevant_retrieved'] for r in with_sources),
                                             sum(len(r['retrieved']) for r in with_sources)),
        'citation_correct_rate': (round(sum(r.get('citations_correct', False) for r in composed) / len(composed), 3) if composed else None),
        'citation_numbering_ok_rate': (round(sum(r.get('citation_numbering_ok', False) for r in composed) / len(composed), 3) if composed else None),
        'unsupported_answers': sum(r.get('unsupported', False) for r in results),
        'administrative_retrieved': sum(r.get('administrative_hits', 0) for r in results),
        'administrative_cited': sum(r.get('administrative_cited', 0) for r in results),
        'professional_retrieved': sum(r.get('professional_hits', 0) for r in results),
        'rag_cases': len(rag), 'rag_on_non_rag_expected': sum(1 for r in results if r.get('rag_calls') and r['checks'].get('rag') is False),
        'llm_calls_total': sum(r.get('llm_calls', 0) for r in results),
        'llm_calls_per_rag_case': dict(sorted(Counter(r.get('llm_calls', 0) for r in rag).items())),
        'tokens_by_purpose': dict(tokens),
        'compose_quotes_mean': round(statistics.mean(c.get('quotes', 0) for c in compose_calls), 1) if compose_calls else None,
        'compose_duplicate_quotes_total': sum(c.get('duplicate_quotes', 0) for c in compose_calls),
        'rag_latency_s': {'n': len(rag_lat), 'median': percentile(rag_lat, .5), 'p95': percentile(rag_lat, .95),
                          'max': max(rag_lat) if rag_lat else None},
        'non_rag_latency_s': {'n': len(det_lat), 'median': percentile(det_lat, .5), 'p95': percentile(det_lat, .95)},
        'retrieval_only_s_median': percentile([r['retrieval_s'] for r in rag], .5),
        'resources': resources,
        'by_category': {k: dict(v) for k, v in sorted(by_category.items())},
    }


def export_review(results, path):
    """Statement / quote / model verdict rows for a qualified reviewer; the reviewer columns stay empty."""
    with path.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['case_id', 'category', 'statement_vi', 'quote', 'model_self_check', 'rendered',
                         'reviewer_supported', 'reviewer_clinically_correct', 'reviewer_notes'])
        for r in results:
            for v in r.get('verification', []):
                rendered = bool(r.get('answered')) and bool(v.get('statement')) and v['statement'] in r.get('answer_text', '')
                writer.writerow([r['id'], r['category'], v.get('statement'), v.get('quote'), v.get('supported'), rendered, '', '', ''])


def run_suite(label):
    from tests.benchmark_chat_latency import ResourceSampler
    data = json.loads(FIXTURE.read_text(encoding='utf-8'))
    transport = MeteringTransport()
    provider = OllamaProvider(os.environ.get('NLP_OLLAMA_MODEL', 'qwen3.5:9b'),
                              base_url=os.environ.get('NLP_OLLAMA_URL', 'http://127.0.0.1:11434'),
                              timeout=float(os.environ.get('NLP_OLLAMA_TIMEOUT', '120')), transport=transport)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    synthetic_root = Path(tempfile.mkdtemp(prefix='rag_synthetic_', dir=OUTPUT))
    build_synthetic_corpus(data['synthetic_corpus'], synthetic_root)
    # The repository corpus is passed explicitly, so another source tree reads the same files.
    corpora = {'repository': LocalDocumentRetriever(root=ROOT, provider=provider),
               'synthetic': LocalDocumentRetriever(root=synthetic_root, provider=provider)}
    index_s = {}
    for name, docs in corpora.items():
        started = time.perf_counter()
        docs._load()
        index_s[name] = round(time.perf_counter() - started, 3)
    scope = getattr(corpora['repository'], 'scope_report', None)
    catalog = snapshot_lookup()
    if not catalog.mentions('Augmentin tác dụng gì?'):  # Routing depends on the published catalog snapshot.
        raise SystemExit('Catalog snapshot unavailable for this source tree; results would not be comparable')
    composer = GroundedComposer(provider)

    def service_for(corpus):
        docs = CapturingDocuments(corpora[corpus])
        return ApplicationService(FakeCore(), provider, composer=composer, documents=docs, catalog=catalog), transport, docs

    provider.warm_up()
    idle = ResourceSampler.snapshot()
    with ResourceSampler() as sampler:
        results = [run_case(case, service_for, data) for case in data['cases']]
    resources = {'idle_vram_mib': idle[0], 'idle_ollama_rss_mib': idle[1], 'idle_eval_rss_mib': idle[2],
                 'peak_vram_mib': sampler.peak_vram, 'peak_ollama_rss_mib': sampler.peak_ollama,
                 'peak_eval_rss_mib': sampler.peak_self, 'index_load_s': index_s,
                 'passages_in_scope': len(corpora['repository'].passages)}
    report = {'summary': summarize(results, label, resources, scope, provider.model), 'results': results}
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / f'{label}.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    export_review(results, OUTPUT / f'{label}_human_review.csv')
    provider.close()
    return report


def _child():
    """One persistent process per source tree: reads case ids on stdin, writes one result line each."""
    data = json.loads(FIXTURE.read_text(encoding='utf-8'))
    cases = {case['id']: case for case in data['cases']}
    transport = MeteringTransport()
    provider = OllamaProvider(os.environ.get('NLP_OLLAMA_MODEL', 'qwen3.5:9b'),
                              base_url=os.environ.get('NLP_OLLAMA_URL', 'http://127.0.0.1:11434'),
                              timeout=float(os.environ.get('NLP_OLLAMA_TIMEOUT', '120')), transport=transport)
    synthetic_root = Path(os.environ['RAG_EVAL_SYNTHETIC'])
    corpora = {'repository': LocalDocumentRetriever(root=ROOT, provider=provider),
               'synthetic': LocalDocumentRetriever(root=synthetic_root, provider=provider)}
    for docs in corpora.values():
        docs._load()
    catalog = snapshot_lookup()
    if not catalog.mentions('Augmentin tác dụng gì?'):
        raise SystemExit('Catalog snapshot unavailable for this source tree')
    composer = GroundedComposer(provider)

    def service_for(corpus):
        docs = CapturingDocuments(corpora[corpus])
        return ApplicationService(FakeCore(), provider, composer=composer, documents=docs, catalog=catalog), transport, docs

    print('@@READY', flush=True)
    for line in sys.stdin:
        case_id = line.strip()
        if case_id == 'quit':
            break
        result = run_case(cases[case_id], service_for, data)
        print('@@RESULT ' + json.dumps(result, ensure_ascii=False), flush=True)
    provider.close()


def run_paired(label, pairs_root_a, pairs_root_b):
    """Same case on both trees back to back, alternating order (ABBA), so slow GPU drift cancels."""
    import subprocess
    from tests.benchmark_chat_latency import ResourceSampler, _gpu_state
    data = json.loads(FIXTURE.read_text(encoding='utf-8'))
    OUTPUT.mkdir(parents=True, exist_ok=True)
    synthetic_root = Path(tempfile.mkdtemp(prefix='rag_synthetic_', dir=OUTPUT))
    build_synthetic_corpus(data['synthetic_corpus'], synthetic_root)
    children = {}
    for side, src in (('A', pairs_root_a), ('B', pairs_root_b)):
        env = dict(os.environ, RAG_EVAL_SRC=src, RAG_EVAL_SYNTHETIC=str(synthetic_root), PYTHONIOENCODING='utf-8')
        children[side] = subprocess.Popen([sys.executable, __file__, '--child'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          text=True, encoding='utf-8', env=env, cwd=str(ROOT))
        while (line := children[side].stdout.readline()) and not line.startswith('@@READY'):
            pass
    OllamaProvider(os.environ.get('NLP_OLLAMA_MODEL', 'qwen3.5:9b'),
                   base_url=os.environ.get('NLP_OLLAMA_URL', 'http://127.0.0.1:11434'), timeout=180).warm_up()

    def ask(side, case_id):
        children[side].stdin.write(case_id + '\n')
        children[side].stdin.flush()
        while True:
            line = children[side].stdout.readline()
            if not line:
                raise RuntimeError(f'child {side} exited')
            if line.startswith('@@RESULT '):
                return json.loads(line[len('@@RESULT '):])

    results = {'A': [], 'B': []}
    with ResourceSampler() as sampler:
        for number, case in enumerate(data['cases']):
            order = ('A', 'B') if number % 2 == 0 else ('B', 'A')
            for position, side in enumerate(order):
                result = ask(side, case['id'])
                result.update(position=position, gpu=_gpu_state())
                results[side].append(result)
    for child in children.values():
        child.stdin.write('quit\n')
        child.stdin.flush()
        child.wait(timeout=60)
    resources = {'peak_vram_mib': sampler.peak_vram, 'peak_ollama_rss_mib': sampler.peak_ollama}
    report = {'label': label, 'A': pairs_root_a, 'B': pairs_root_b, 'resources': resources,
              'summary_A': summarize(results['A'], label + '_A', resources, None, os.environ.get('NLP_OLLAMA_MODEL', 'qwen3.5:9b')),
              'summary_B': summarize(results['B'], label + '_B', resources, None, os.environ.get('NLP_OLLAMA_MODEL', 'qwen3.5:9b')),
              'results': results}
    (OUTPUT / f'{label}.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    return report


if __name__ == '__main__' and sys.argv[1:2] == ['--child']:
    _child()
elif __name__ == '__main__' and sys.argv[1:2] == ['--paired']:
    # --paired <label> <src tree A> <src tree B>
    report = run_paired(sys.argv[2], sys.argv[3], sys.argv[4])
    print('Written to', OUTPUT / f"{report['label']}.json")
elif __name__ == '__main__':
    report = run_suite(sys.argv[1] if len(sys.argv) > 1 else 'adhoc')
    print(json.dumps(report['summary'], ensure_ascii=False, indent=1))
    for r in report['results']:
        failed = [k for k, v in r.get('checks', {}).items() if v is False]
        mark = ('ok  ' if r['passed'] else 'FAIL') + (' GAP' if r.get('known_gap') else '')
        print(f"{mark} {r['id']:7} route={r.get('route')} llm={r.get('llm_calls')} rag={r.get('rag_calls')} "
              f"t={r.get('latency_s')} ans={r.get('answered')} {failed or r.get('error') or ''}")
    print('Written to', OUTPUT / f"{report['summary']['label']}.json")
