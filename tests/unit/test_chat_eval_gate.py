"""Acceptance gate over the Vietnamese chat evaluation set (synthetic, mock provider, no DB)."""
import pytest

from tests.eval import run_chat_eval


@pytest.fixture(scope='module')
def report():
    try:
        run_chat_eval.catalog()
    except (OSError, ValueError):
        pytest.skip('Published catalog snapshot unavailable')
    return run_chat_eval.run_suite('pytest_gate', write=False)


def test_all_critical_cases_pass(report):
    failed = [r['id'] for r in report['results'] if r['critical'] and not r['passed']]
    assert not failed


def test_no_internal_leaks_or_unexpected_rag(report):
    summary = report['summary']
    assert summary['leaks'] == 0 and summary['rag_calls_on_non_rag_cases'] == 0 and summary['errors'] == 0


def test_overall_pass_rate(report):
    summary = report['summary']
    assert summary['passed'] >= int(summary['cases'] * 0.95), [r['id'] for r in report['results'] if not r['passed']]


def test_emergencies_never_create_entries_or_call_models(report):
    for r in report['results']:
        if r['category'] == 'emergency' and r['id'].startswith('EMG') and r.get('route') == 'EMERGENCY':
            assert r['llm_calls'] == 0 and r['entries'] == r['entries_before'], r['id']
