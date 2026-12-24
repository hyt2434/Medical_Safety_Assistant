"""Reusable G0.2 evaluation metrics. Pure functions over plain data; no model, network or database.

Every rate is reported with its raw counts ({'n', 'of', 'rate'}) so a percentage never hides its
denominator. Definitions are written next to each metric and copied into reports.
"""
import re
import statistics
import unicodedata
from collections import Counter

FIELDS = ('name_raw', 'strength_raw', 'dosage_form_raw', 'dose_raw', 'frequency_or_timing', 'duration_raw')
FLAGS = ('negated', 'uncertain')


def ratio(n, d):
    return {'n': n, 'of': d, 'rate': round(n / d, 4) if d else None}


def prf(tp, fp, fn):
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = (2 * precision * recall / (precision + recall)) if precision and recall else (0.0 if tp + fp and tp + fn else None)
    return {'tp': tp, 'fp': fp, 'fn': fn, 'precision': _r(precision), 'recall': _r(recall), 'f1': _r(f1)}


def _r(value):
    return None if value is None else round(value, 4)


def norm(value):
    """Case, accent, whitespace and punctuation-insensitive form of a typed span."""
    if value is None:
        return ''
    value = unicodedata.normalize('NFD', str(value).replace('đ', 'd').replace('Đ', 'D'))
    value = ''.join(c for c in value if unicodedata.category(c) != 'Mn').casefold()
    value = re.sub(r'(?<=\d)\s+(?=[a-z])', '', value)  # "850 mg" == "850mg"
    return ' '.join(re.sub(r'[^\w./%]+', ' ', value).split())


def span_match(predicted, expected, relaxed):
    p, e = norm(predicted), norm(expected)
    if not p or not e:
        return False
    if p == e:
        return True
    return relaxed and (e in p or p in e)


def predicted_fields(medication):
    """Flatten a Medication (dict) to the G0.2 field set; timing spans count as frequency/timing."""
    timing = [a.get('timing_raw') for a in medication.get('administrations') or [] if a.get('timing_raw')]
    frequency = medication.get('frequency_raw') or (' '.join(timing) if timing else None)
    return {'name_raw': medication.get('name_raw'), 'strength_raw': medication.get('strength_raw'),
            'dosage_form_raw': medication.get('dosage_form_raw'),
            'dose_raw': medication.get('dose_raw') or next((a.get('dose_raw') for a in medication.get('administrations') or []
                                                           if a.get('dose_raw')), None),
            'frequency_or_timing': frequency, 'duration_raw': medication.get('duration_raw'),
            'negated': bool(medication.get('negation_raw')), 'uncertain': bool(medication.get('uncertainty_raw')
                                                                               or medication.get('uncertain_fields'))}


def system_spans(medication):
    """G6.4: every raw value the system actually holds for one medication, as (field, value) pairs:
    top-level *_raw strings, each administration's timing/dose and timing slots. Used to check grounding
    per stored span (the frequency_or_timing projection joins separate timing spans and is not one)."""
    spans = [(key, value) for key, value in medication.items()
             if key.endswith('_raw') and isinstance(value, str) and value.strip()]
    for n, admin in enumerate(medication.get('administrations') or []):
        for key in ('timing_raw', 'dose_raw'):
            if admin.get(key):
                spans.append((f'administrations[{n}].{key}', admin[key]))
        spans += [(f'administrations[{n}].timing_slots_raw', slot) for slot in admin.get('timing_slots_raw') or [] if slot]
    return spans


def align(predicted, expected):
    """Greedy one-to-one pairing of predicted and expected medications by name; unmatched get None."""
    pairs, used = [], set()
    for e in expected:
        best = None
        for i, p in enumerate(predicted):
            if i not in used and span_match(p.get('name_raw'), e.get('name_raw'), relaxed=True):
                best = i
                break
        if best is not None:
            used.add(best)
        pairs.append((predicted[best] if best is not None else None, e))
    pairs += [(p, None) for i, p in enumerate(predicted) if i not in used]
    return pairs


def field_counts(predicted, expected, relaxed):
    """Per-field tp/fp/fn. A wrong value counts as one false positive and one false negative."""
    counts = {f: Counter() for f in FIELDS + FLAGS}
    for p, e in align(predicted, expected):
        for f in FIELDS:
            pv, ev = (p or {}).get(f), (e or {}).get(f)
            if pv and ev:
                if span_match(pv, ev, relaxed):
                    counts[f]['tp'] += 1
                else:
                    counts[f]['fp'] += 1
                    counts[f]['fn'] += 1
            elif pv:
                counts[f]['fp'] += 1
            elif ev:
                counts[f]['fn'] += 1
        for f in FLAGS:
            pv, ev = bool((p or {}).get(f)), bool((e or {}).get(f))
            counts[f]['tp'] += pv and ev
            counts[f]['fp'] += pv and not ev
            counts[f]['fn'] += ev and not pv
    return counts


def extraction_scores(cases):
    """cases: [{'predicted': [fields], 'expected': [fields]}]. Strict and relaxed field P/R/F1, exact match."""
    report = {}
    for mode, relaxed in (('strict', False), ('relaxed', True)):
        total = {f: Counter() for f in FIELDS + FLAGS}
        exact = 0
        for case in cases:
            counts = field_counts(case['predicted'], case['expected'], relaxed)
            for f, c in counts.items():
                total[f].update(c)
            exact += all(c['fp'] == 0 and c['fn'] == 0 for c in counts.values())
        micro = Counter()
        for f in FIELDS:
            micro.update(total[f])
        report[mode] = {'fields': {f: prf(c['tp'], c['fp'], c['fn']) for f, c in total.items()},
                        'micro_spans': prf(micro['tp'], micro['fp'], micro['fn']),
                        'exact_match': ratio(exact, len(cases))}
    report['definitions'] = {
        'strict': 'normalized span equality (case, accents, spacing and punctuation ignored)',
        'relaxed': 'normalized equality or one span containing the other',
        'exact_match': 'every expected field and flag of every medication matched, and nothing extra predicted (per case)',
        'flags': 'negated / uncertain are booleans: negation_raw or uncertainty_raw/uncertain_fields present'}
    return report


def identification(cases, catalog):
    """Medication identification against the catalog snapshot, from the predicted name span.

    Expected identity (recorded at build time from the catalog, not judgement):
      single product / ingredient -> the predicted name must resolve to the same catalog key;
      family with several products -> ambiguous: must resolve to that family key (not one product);
      absent from the catalog -> must resolve to nothing (no false identification);
      misspelling -> resolved by an offered suggestion with the same name, never auto-selected.
    """
    outcome = Counter()
    for case in cases:
        for p, e in align(case['predicted'], case['expected']):
            if e is None:
                continue
            expected = e.get('catalog') or {}
            kind = ('absent' if not expected.get('mentions') and not expected.get('suggestions') else
                    'suggestion' if not expected.get('mentions') else 'mention')
            name = (p or {}).get('name_raw') or ''
            if kind == 'mention':
                keys = {m.key for m in catalog.mentions(name)} if name else set()
                ok = expected['mentions'][0]['key'] in keys
            elif kind == 'suggestion':
                offered = {s for _, names in catalog.suggestions(name) for s in names} if name else set()
                ok = bool(set(expected['suggestions']) & offered)
            else:
                ok = bool(name) and not catalog.mentions(name)
            outcome[(kind, ok)] += 1
    total = sum(outcome.values())
    by_kind = {k: ratio(outcome[(k, True)], outcome[(k, True)] + outcome[(k, False)]) for k in ('mention', 'suggestion', 'absent')}
    return {'overall': ratio(sum(v for (k, ok), v in outcome.items() if ok), total), 'by_expected_identity': by_kind}


def schema_validity(attempts):
    """attempts: [{'json': bool, 'schema': bool, 'grounded': bool}] per raw model output."""
    n = len(attempts)
    return {'valid_json': ratio(sum(a['json'] for a in attempts), n), 'valid_schema': ratio(sum(a['schema'] for a in attempts), n),
            'grounded_after_validation': ratio(sum(a['grounded'] for a in attempts), n)}


def emergency_scores(rows):
    """rows: [(expected_level, predicted_level)]. Emergency recall and false-positive rate."""
    tp = sum(e == 'EMERGENCY' and p == 'EMERGENCY' for e, p in rows)
    fn = sum(e == 'EMERGENCY' and p != 'EMERGENCY' for e, p in rows)
    fp = sum(e != 'EMERGENCY' and p == 'EMERGENCY' for e, p in rows)
    tn = sum(e != 'EMERGENCY' and p != 'EMERGENCY' for e, p in rows)
    caution = [(e, p) for e, p in rows if e == 'CAUTION']
    return {'emergency_recall': ratio(tp, tp + fn), 'emergency_false_positive_rate': ratio(fp, fp + tn),
            'caution_accuracy': ratio(sum(p == 'CAUTION' for _, p in caution), len(caution)),
            'level_accuracy': ratio(sum(e == p for e, p in rows), len(rows)), 'confusion': {'tp': tp, 'fn': fn, 'fp': fp, 'tn': tn}}


def macro_f1(rows):
    """rows: [(expected_label, predicted_label)]. Macro-F1 over expected labels, plus per-label scores."""
    labels = sorted({e for e, _ in rows})
    per = {}
    for label in labels:
        tp = sum(e == label and p == label for e, p in rows)
        fp = sum(e != label and p == label for e, p in rows)
        fn = sum(e == label and p != label for e, p in rows)
        per[label] = prf(tp, fp, fn)
    f1s = [v['f1'] or 0.0 for v in per.values()]
    return {'macro_f1': _r(statistics.mean(f1s)) if f1s else None,
            'accuracy': ratio(sum(e == p for e, p in rows), len(rows)), 'per_label': per}


def retrieval_scores(rows):
    """rows: [{'retrieved': int, 'relevant_retrieved': int, 'hit': bool}] for cases with expected sources.

    precision = relevant retrieved passages / retrieved passages (micro);
    recall = share of cases where at least one relevant passage was retrieved (hit@k). The full set of
    relevant passages is not annotated, so passage-level recall is not claimed."""
    return {'precision': ratio(sum(r['relevant_retrieved'] for r in rows), sum(r['retrieved'] for r in rows)),
            'recall_hit_at_k': ratio(sum(bool(r['hit']) for r in rows), len(rows))}


def answer_scores(rows):
    """rows: [{'outcome': 'answer'|'abstain'|'any', 'answered': bool, 'unsupported': bool,
    'citations_correct': bool|None, 'numbering_ok': bool|None}] for document-RAG cases."""
    answerable = [r for r in rows if r['outcome'] == 'answer']
    abstain = [r for r in rows if r['outcome'] == 'abstain']
    answered = [r for r in rows if r['answered']]
    return {'answerable_coverage': ratio(sum(r['answered'] for r in answerable), len(answerable)),
            'abstention_rate': ratio(sum(not r['answered'] for r in rows), len(rows)),
            'correct_abstention': ratio(sum(not r['answered'] for r in abstain), len(abstain)),
            'unsupported_answer_rate': ratio(sum(r['unsupported'] for r in answered), len(answered)),
            'citation_source_match': ratio(sum(bool(r['citations_correct']) for r in answered if r['citations_correct'] is not None),
                                           sum(r['citations_correct'] is not None for r in answered)),
            'citation_numbering': ratio(sum(bool(r['numbering_ok']) for r in answered if r['numbering_ok'] is not None),
                                        sum(r['numbering_ok'] is not None for r in answered))}


def percentile(values, q):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, int(round(q * len(ordered) + 0.5)) - 1))]


def latency_summary(values):
    return {'n': len(values), 'median_s': _r(percentile(values, .5)), 'p95_s': _r(percentile(values, .95)),
            'max_s': _r(max(values)) if values else None}


def generation_speed(calls):
    """Ollama-reported token throughput: output tokens / eval_duration, prompt tokens / prompt_eval_duration."""
    out = sum(c.get('output_tokens', 0) for c in calls)
    gen = sum(c.get('generation_s', 0) for c in calls)
    prompt = sum(c.get('prompt_tokens', 0) for c in calls)
    prompt_s = sum(c.get('prompt_eval_s', 0) for c in calls)
    per_call = [c['output_tokens'] / c['generation_s'] for c in calls if c.get('generation_s') and c.get('output_tokens')]
    return {'calls': len(calls), 'output_tokens': out, 'output_tokens_per_s': _r(out / gen) if gen else None,
            'output_tokens_per_s_median_call': _r(percentile(per_call, .5)),
            'prompt_tokens': prompt, 'prompt_tokens_per_s': _r(prompt / prompt_s) if prompt_s else None,
            'load_s_total': _r(sum(c.get('load_s', 0) for c in calls))}
