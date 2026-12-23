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
    with pytest.raises(SystemExit, match='dev-only'):
        g06.main(argv)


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
    for bad in (('..',), ('run/../../g02',), ('ok', '..')):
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
