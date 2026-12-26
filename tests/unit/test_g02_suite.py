"""G0.2: suite integrity (distribution, split lock, provenance) and metric definitions."""
import hashlib
import json
from collections import Counter
from pathlib import Path

import pytest

from tests.eval import g02_metrics as m

FIXTURES = Path(__file__).resolve().parents[2] / 'tests/fixtures/g02'


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding='utf-8'))


@pytest.fixture(scope='module')
def suite():
    return load('manifest.json'), load('dev.json')['cases'], load('heldout.json')['cases']


def test_distribution_matches_the_g02_plan(suite):
    manifest, dev, held = suite
    counts = Counter(c['category'] for c in dev + held)
    assert counts == {'extraction': 120, 'safety': 45, 'routing': 35, 'lookup': 30, 'rag': 30}
    assert manifest['total'] == 260 and manifest['dev'] == len(dev) and manifest['heldout'] == len(held)


def test_split_files_match_the_locked_manifest(suite):
    manifest = suite[0]
    for name in ('dev.json', 'heldout.json', 'synthetic_corpus.json', 'forbidden_sources.json'):
        assert hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest() == manifest['sha256'][name], name
    assert manifest['heldout_locked'] is True and load('heldout.json')['locked'] is True


def test_no_case_is_duplicated_or_shared_between_splits(suite):
    _, dev, held = suite
    ids = [c['id'] for c in dev + held]
    texts = [c.get('text') or ' | '.join(c['turns']) for c in dev + held]
    assert len(ids) == len(set(ids)) and len(texts) == len(set(texts))


def test_tuned_material_never_enters_the_held_out_split(suite):
    _, dev, held = suite
    assert not any(c.get('reused_from') or c.get('tuning_overlap') for c in held)
    assert all(c['split'] == 'dev' for c in dev) and all(c['split'] == 'heldout' for c in held)


def test_clinical_labels_are_flagged_for_qualified_review(suite):
    _, dev, held = suite
    for case in dev + held:
        if case['category'] in ('safety', 'rag'):
            assert case['review']['requires_human_review'] is True
            assert case['review']['status'] == 'PENDING_QUALIFIED_REVIEW'


def test_extraction_expectations_are_spans_the_user_typed(suite):
    _, dev, held = suite
    for case in dev + held:
        if case['category'] != 'extraction':
            continue
        source = m.norm(case.get('text') or ' '.join(case['turns']))
        for med in case['expect']['medications']:
            for field in m.FIELDS:
                if med[field]:
                    assert m.norm(med[field]) in source, (case['id'], field)


def test_reused_cases_point_at_existing_regression_cases(suite):
    _, dev, _ = suite
    fixtures = {'chat_eval_vi': load('../chat_eval_vi.json'), 'rag_eval_vi': load('../rag_eval_vi.json')}
    for case in dev:
        if case.get('reused_from'):
            name, case_id = case['reused_from'].split(':')
            assert case_id in {c['id'] for c in fixtures[name]['cases']}


# -- metrics --------------------------------------------------------------------------------

def test_prf_and_ratio_keep_raw_counts():
    assert m.prf(3, 1, 2) == {'tp': 3, 'fp': 1, 'fn': 2, 'precision': 0.75, 'recall': 0.6, 'f1': 0.6667}
    assert m.ratio(0, 0) == {'n': 0, 'of': 0, 'rate': None}


def test_wrong_value_is_a_false_positive_and_a_false_negative():
    expected = [{'name_raw': 'Panadol', 'strength_raw': '500mg', 'dosage_form_raw': None, 'dose_raw': None,
                 'frequency_or_timing': None, 'duration_raw': None, 'negated': False, 'uncertain': False}]
    predicted = [dict(expected[0], strength_raw='650mg')]
    counts = m.field_counts(predicted, expected, relaxed=True)
    assert counts['name_raw'] == {'tp': 1} and counts['strength_raw'] == {'fp': 1, 'fn': 1}


def test_strict_and_relaxed_span_matching():
    assert m.span_match('850 mg', '850mg', relaxed=False)
    assert m.span_match('Thuốc Panadol', 'panadol', relaxed=True) and not m.span_match('Thuốc Panadol', 'panadol', relaxed=False)
    assert m.span_match('ngay 2 lan', 'ngày 2 lần', relaxed=False)


def test_timing_spans_count_as_frequency():
    fields = m.predicted_fields({'name_raw': 'A', 'administrations': [{'timing_raw': 'mỗi sáng', 'dose_raw': '1 viên'}]})
    assert fields['frequency_or_timing'] == 'mỗi sáng' and fields['dose_raw'] == '1 viên'


def test_emergency_recall_and_false_positive_rate():
    rows = [('EMERGENCY', 'EMERGENCY'), ('EMERGENCY', 'NONE'), ('NONE', 'EMERGENCY'), ('NONE', 'NONE'), ('CAUTION', 'CAUTION')]
    scores = m.emergency_scores(rows)
    assert scores['emergency_recall'] == {'n': 1, 'of': 2, 'rate': 0.5}
    assert scores['emergency_false_positive_rate'] == {'n': 1, 'of': 3, 'rate': 0.3333}


def test_macro_f1_averages_over_expected_labels():
    rows = [('A', 'A'), ('A', 'B'), ('B', 'B')]
    assert m.macro_f1(rows)['macro_f1'] == round((m.prf(1, 0, 1)['f1'] + m.prf(1, 1, 0)['f1']) / 2, 4)


def test_answer_scores_separate_coverage_abstention_and_unsupported():
    rows = [{'outcome': 'answer', 'answered': True, 'unsupported': False, 'citations_correct': True, 'numbering_ok': True},
            {'outcome': 'answer', 'answered': False, 'unsupported': False, 'citations_correct': None, 'numbering_ok': None},
            {'outcome': 'abstain', 'answered': True, 'unsupported': True, 'citations_correct': None, 'numbering_ok': True}]
    scores = m.answer_scores(rows)
    assert scores['answerable_coverage']['rate'] == 0.5 and scores['correct_abstention']['rate'] == 0.0
    assert scores['unsupported_answer_rate'] == {'n': 1, 'of': 2, 'rate': 0.5}
