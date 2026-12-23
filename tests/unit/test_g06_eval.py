"""G6 evaluation infrastructure: statistics, acceptance classification and integrity guards (no Ollama)."""
import math
from collections import Counter

import pytest

from tests.eval import g06_metrics as stats
from tests.eval import run_g06_eval as g06


def test_wilson_interval_known_values():
    assert stats.wilson(0, 0) == (None, None)
    lo, hi = stats.wilson(14, 14)
    assert hi == 1.0 and 0.78 < lo < 0.79
    lo, hi = stats.wilson(50, 100)
    assert math.isclose(lo, 0.4038, abs_tol=1e-3) and math.isclose(hi, 0.5962, abs_tol=1e-3)


def test_wilcoxon_exact_and_degenerate():
    assert stats.wilcoxon([0, 0, 0])['p_value'] == 1.0
    exact = stats.wilcoxon([1, 2, 3, 4, 5])
    assert exact['method'] == 'exact' and math.isclose(exact['p_value'], 2 / 32)
    symmetric = stats.wilcoxon([1, -2, 3, -4, 5, -6])
    assert symmetric['p_value'] > 0.5
    large = stats.wilcoxon([0.5] * 30 + [-0.1] * 5)  # ties -> normal approximation
    assert large['method'].startswith('normal') and large['p_value'] < 0.001


def test_hodges_lehmann():
    assert stats.hodges_lehmann([1, 2, 3]) == 2.0
    assert stats.hodges_lehmann([]) is None


def test_paired_latency_exact_halving():
    base = {f'c{i}': 1.0 + i / 10 for i in range(20)}
    cand = {k: v / 2 for k, v in base.items()}
    result = stats.paired_latency(base, cand, resamples=300)
    assert result['n_pairs'] == 20
    assert math.isclose(result['median_reduction'], 0.5)
    assert all(math.isclose(x, 0.5) for x in result['median_reduction_ci95'])
    assert math.isclose(result['p95_change'], -0.5)
    assert result['faster_cases'] == 20 and result['wilcoxon']['p_value'] < 0.001
    assert stats.classify_benefit(result['median_reduction'], result['median_reduction_ci95'], 0.15) == stats.PASS
    assert stats.classify_ceiling(result['p95_change'], result['p95_change_ci95'], 0.10) == stats.PASS


def test_paired_latency_only_pairs_shared_cases():
    assert stats.paired_latency({'a': 1.0}, {'b': 1.0}) == {'n_pairs': 0}
    assert stats.paired_latency({'a': 1.0, 'b': 2.0}, {'b': 2.0})['n_pairs'] == 1


def _case(name, strength=None):
    return {'name_raw': name, 'strength_raw': strength}


def test_paired_extraction_identical_and_worse():
    base = {f'c{i}': {'predicted': [_case('Panadol', '500mg')], 'expected': [_case('Panadol', '500mg')]} for i in range(10)}
    same = stats.paired_extraction(base, base, resamples=200)
    assert same['diff'] == 0 and same['diff_ci95'] == [0, 0] and same['cases_changed'] == 0
    assert stats.classify_noninferiority(same['diff'], same['diff_ci95'], 0.02) == stats.PASS
    worse = {k: {'predicted': [], 'expected': v['expected']} for k, v in base.items()}
    drop = stats.paired_extraction(base, worse, resamples=200)
    assert drop['diff'] == -1.0 and drop['cand_f1'] == 0.0
    assert stats.classify_noninferiority(drop['diff'], drop['diff_ci95'], 0.02) == stats.FAIL
    name_only = stats.paired_extraction(base, base, field='name_raw', resamples=50)
    assert name_only['field'] == 'name_raw' and name_only['base_f1'] == 1.0


def test_paired_proportion_discordance():
    base = {'a': True, 'b': True, 'c': False}
    cand = {'a': True, 'b': False, 'c': True}
    result = stats.paired_proportion(base, cand, resamples=100)
    assert result['only_base_ok'] == 1 and result['only_cand_ok'] == 1 and result['diff'] == 0


@pytest.mark.parametrize('diff,ci,expected', [
    (0.0, (-0.01, 0.01), stats.PASS),
    (-0.01, (-0.04, 0.0), stats.INCONCLUSIVE),
    (-0.05, (-0.08, -0.03), stats.FAIL),
    (None, (None, None), stats.INCONCLUSIVE),
])
def test_noninferiority_classification(diff, ci, expected):
    assert stats.classify_noninferiority(diff, ci, 0.02) == expected


def test_absolute_benefit_ceiling_and_overall():
    assert stats.classify_absolute(1.0, minimum=1.0) == stats.PASS
    assert stats.classify_absolute(0.93, minimum=1.0) == stats.FAIL
    assert stats.classify_absolute(1, maximum=0) == stats.FAIL
    assert stats.classify_absolute(None, maximum=0) == stats.INCONCLUSIVE
    assert stats.classify_benefit(0.2, (0.1, 0.3), 0.15) == stats.INCONCLUSIVE
    assert stats.classify_benefit(0.05, (0.0, 0.1), 0.15) == stats.FAIL
    assert stats.classify_ceiling(0.05, (-0.02, 0.15), 0.10) == stats.INCONCLUSIVE
    assert stats.classify_ceiling(0.2, (0.15, 0.3), 0.10) == stats.FAIL
    assert stats.overall([stats.PASS, stats.INCONCLUSIVE]) == stats.INCONCLUSIVE
    assert stats.overall([stats.PASS, stats.FAIL, stats.INCONCLUSIVE]) == stats.FAIL
    assert stats.overall([stats.PASS]) == stats.PASS


@pytest.mark.parametrize('argv', [['quality', 'qwen3.5:9b', '--g6-locked-run'], ['quality', 'x', '--split', 'heldout'],
                                  ['report', '--run-id', 'heldout_run']])
def test_heldout_is_refused(argv):
    with pytest.raises(SystemExit, match='locked mode'):
        g06.main(argv)
    assert g06.SPLIT == 'dev'


LOCKED = ['--split', 'heldout', '--g6-locked-run', '--freeze', 'f.json', '--run-id', 'g63/x']


@pytest.mark.parametrize('argv, message', [
    (['quality', 'qwen3.5:4b', *LOCKED], 'only qwen3.5:9b'),                       # C is excluded
    (['paired', *LOCKED], 'name their models'),                                     # models must be explicit
    (['paired', '--models', 'qwen3.5:9b,qwen3.5:4b', *LOCKED], 'only qwen3.5:9b'),
    (['cold', *LOCKED], 'not part of the G6.3'),                                     # only quality/paired/reverify/report
    (['quality', 'qwen3.5:9b', '--split', 'heldout', '--g6-locked-run', '--run-id', 'g63/x'], 'needs --split'),  # no freeze
    (['quality', 'qwen3.5:9b', '--split', 'heldout', '--g6-locked-run', '--freeze', 'f.json', '--run-id', 'x'], 'g63/'),
    (['quality', 'qwen3.5:9b', '--split', 'dev', '--g6-locked-run', '--freeze', 'f.json', '--run-id', 'g63/x'], 'needs --split'),
])
def test_locked_mode_guards_refuse_before_any_data_access(argv, message, monkeypatch):
    monkeypatch.setattr(g06, 'verify_freeze', lambda path: pytest.fail('freeze must not be checked'))
    monkeypatch.setattr(g06.g02, 'load_split', lambda split: pytest.fail('no split may be loaded'))
    with pytest.raises(SystemExit, match=message):
        g06.select_split(argv)
    assert g06.SPLIT == 'dev'


def test_locked_mode_requires_a_matching_freeze(monkeypatch, tmp_path):
    frozen = {'commit': 'abc', 'models': {'qwen3.5:9b': {'digest': 'd1'}}}
    path = tmp_path / 'freeze.json'
    path.write_text(__import__('json').dumps(frozen), encoding='utf-8')
    monkeypatch.setattr(g06, '_tracked_changes', lambda: [])
    monkeypatch.setattr(g06, 'freeze_state', lambda: {**frozen, 'models': {'qwen3.5:9b': {'digest': 'CHANGED'}}})
    with pytest.raises(SystemExit, match="differs from the freeze in \\['models'\\]"):
        g06.verify_freeze(path)
    monkeypatch.setattr(g06, 'freeze_state', lambda: dict(frozen))
    assert g06.verify_freeze(path)['commit'] == 'abc'
    monkeypatch.setattr(g06, '_tracked_changes', lambda: [' M src/x.py'])
    with pytest.raises(SystemExit, match='uncommitted'):
        g06.verify_freeze(path)


def test_locked_mode_selects_heldout_only_after_all_checks(monkeypatch):
    monkeypatch.setattr(g06, 'verify_freeze', lambda path: {'path': str(path), 'sha256': '0' * 64, 'commit': 'abc'})
    try:
        assert g06.select_split(['quality', 'gemma4:e4b-it-q4_K_M', *LOCKED])['commit'] == 'abc'
        assert g06.SPLIT == 'heldout'
    finally:
        g06.SPLIT = 'dev'


def test_split_is_fixed_to_dev_and_hash_verified():
    assert g06.SPLIT == 'dev'
    data, manifest = g06.load_dev()
    assert data['split'] == 'dev'
    assert Counter(c['category'] for c in data['cases']) == {
        'extraction': 72, 'safety': 27, 'routing': 21, 'lookup': 18, 'rag': 18}
    assert 'dev.json' in manifest['sha256']


def test_outputs_stay_under_g06(tmp_path, monkeypatch):
    monkeypatch.setattr(g06, 'G06', tmp_path / 'g06')
    path = g06.out_dir('run1', 'quality', 'qwen3.5_9b', 'deploy')
    assert path.is_dir() and (tmp_path / 'g06') in path.parents
    nested = g06.out_dir('g62b/after1', 'paired')
    assert nested.is_dir() and (tmp_path / 'g06' / 'g62b') in nested.parents
    for bad in (('..',), ('run/../../g02',), ('ok', '..'), ('../g02',), ('g62b/..',), ('a/b/c',)):
        with pytest.raises(SystemExit):
            g06.out_dir(*bad)
    assert g06.slug('gemma4:e4b-it-q4_K_M') == 'gemma4_e4b-it-q4_K_M'


def test_seeded_uuids_are_reproducible_per_case_and_restored():
    import module1_intake.nlp.interfaces.application as application
    import tests.unit.test_nlp as fakes
    original = application.uuid4
    with g06.seeded_uuids() as seeder:
        seeder.reset('EXT-001')
        first = [fakes.uuid4(), application.uuid4()]
        seeder.reset('EXT-001')
        assert [fakes.uuid4(), application.uuid4()] == first
        seeder.reset('EXT-002')
        assert fakes.uuid4() != first[0]
        assert first[0].version == 4
    assert application.uuid4 is original and fakes.uuid4 is not seeder


def test_controlled_options_are_scoped():
    from module1_intake.nlp.understanding import providers
    before = dict(providers.GENERATION_OPTIONS)
    with g06.generation_options('controlled') as options:
        assert options['presence_penalty'] == 0.0 and options['temperature'] == 0
        assert options['num_ctx'] == before['num_ctx']  # load-affecting option unchanged
    assert providers.GENERATION_OPTIONS == before
    with g06.generation_options('deploy') as options:
        assert options == before
    with pytest.raises(SystemExit):
        with g06.generation_options('tuned'):
            pass


def test_rotation_is_balanced():
    models = ['a', 'b', 'c']
    rows = g06._orders(models, 6)
    for slot in range(3):
        assert Counter(row[slot] for row in rows) == {'a': 2, 'b': 2, 'c': 2}
    assert all(sorted(row) == models for row in rows)
    assert rows[0] != rows[3]  # forward and reversed halves differ


def test_unsupported_facts_detects_ungrounded_values():
    data = {'cases': [{'id': 'X1', 'text': 'Tôi uống Panadol 500mg mỗi sáng.'}]}
    rows = {'X1': {'category': 'extraction', 'predicted': [{'name_raw': 'Panadol', 'strength_raw': '650mg',
                                                           'frequency_or_timing': 'mỗi sáng', 'negated': False}]}}
    assert g06.unsupported_facts(rows, data) == [{'id': 'X1', 'field': 'strength_raw'}]


def test_benchmark_helpers_import_without_g4_side_effects(monkeypatch):
    import sys
    monkeypatch.setattr(sys, 'argv', ['run_g06_eval.py', 'concurrency'])
    monkeypatch.delitem(sys.modules, 'tests.benchmark_chat_latency', raising=False)
    bench = g06._bench()
    assert hasattr(bench, 'ResourceSampler') and sys.argv == ['run_g06_eval.py', 'concurrency']


def test_acceptance_outcomes_separate_abstention_from_wrong_values():
    exp = [{'name_raw': 'Panadol', 'strength_raw': '500mg'}]
    rows = {
        'ok': {'category': 'extraction', 'predicted': exp, 'expected': exp},
        'refused': {'category': 'extraction', 'predicted': [], 'expected': exp, 'inference_error': 'evidence'},
        'partial': {'category': 'extraction', 'predicted': [{'name_raw': 'Panadol'}], 'expected': exp},
        'wrong': {'category': 'extraction', 'predicted': [{'name_raw': 'Panadol', 'strength_raw': '650mg'}], 'expected': exp},
        'rag': {'category': 'rag'},
    }
    out = g06.acceptance_outcomes(rows)
    assert out == {'incorrect_acceptance': ['wrong'], 'safe_abstention': ['partial', 'refused']}


def test_multi_turn_exact_counts_only_service_multi_turn_cases():
    exp = [{'name_raw': 'Panadol'}]
    rows = {'m1': {'category': 'extraction', 'mode': 'service_multi_turn', 'predicted': exp, 'expected': exp},
            'm2': {'category': 'extraction', 'mode': 'service_multi_turn', 'predicted': [], 'expected': exp},
            's1': {'category': 'extraction', 'mode': 'understand', 'predicted': exp, 'expected': exp}}
    assert g06._multi_turn_exact(rows) == {'m1': True, 'm2': False}


def test_per_case_changes_report_ids_and_field_names_only():
    med = {'name_raw': 'A', 'strength_raw': '5mg', 'negated': False, 'uncertain': False}
    wrong = {**med, 'strength_raw': '10mg'}
    base = {'E1': {'category': 'extraction', 'predicted': [med], 'expected': [med]},
            'E2': {'category': 'extraction', 'predicted': [wrong], 'expected': [med]},
            'S1': {'category': 'safety'}}
    cand = {'E1': {'category': 'extraction', 'predicted': [wrong], 'expected': [med]},
            'E2': {'category': 'extraction', 'predicted': [med], 'expected': [med]},
            'S1': {'category': 'safety'}}
    changes = g06.per_case_changes(base, cand)
    assert changes == {'regressions': {'E1': ['strength_raw']}, 'improvements': {'E2': ['strength_raw']}}


def test_freeze_state_records_models_configuration_and_hashes(monkeypatch):
    def fake(method, path, **kw):
        if path == '/api/tags':
            return {'models': [{'name': m, 'digest': 'sha-' + m, 'size': 1} for m in g06.LOCKED_MODELS]}
        if path == '/api/show':
            return {'parameters': 'temperature 1', 'template': '{{ .Prompt }}', 'details': {'quantization_level': 'Q4'}}
        return {'version': '0.0.test'}
    monkeypatch.setattr(g06, 'ollama', fake)
    state = g06.freeze_state()
    assert set(state['models']) == g06.LOCKED_MODELS and 'qwen3.5:4b' not in state['models']
    assert state['models']['qwen3.5:9b']['digest'] == 'sha-qwen3.5:9b'
    assert state['split_file_matches_manifest'] == {'dev.json': True, 'heldout.json': True}  # hashes only
    assert state['generation_options']['num_ctx'] == 16384 and state['ollama_version'] == '0.0.test'
    assert set(state['runner_sha256']) == set(g06.RUNNER_FILES) and len(state['commit']) == 40
