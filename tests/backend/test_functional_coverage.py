"""Functional coverage counts only passing scenarios with valid tags."""
import json

import pytest

from scripts import functional_coverage as fc


def report(*tests):
    return {'suites': [{'title': 'a.spec.ts', 'specs': [], 'suites': [{'title': 'group', 'specs': [
        {'file': 'a.spec.ts', 'title': f't{n}', 'tags': list(tags), 'tests': [{'status': status}]} for n, (status, *tags) in enumerate(tests)]}]}]}


def test_the_feature_list_has_every_use_case():
    _, model = fc.features()
    assert list(model) == [f'UC-{n:02}' for n in range(1, 21)]
    assert all(item['name'] and all(item['flows'].values()) for item in model.values())


def test_only_passed_scenarios_cover_a_feature():
    _, model = fc.features()
    found = list(fc.scenarios(report(('expected', 'UC-01', 'F-01.0', 'real-api'), ('unexpected', 'UC-01', 'F-01.1'), ('skipped', 'UC-01', 'F-01.2'),
                                     ('flaky', 'UC-01', 'F-01.3'))))
    rows = {r['feature']: r for r in fc.measure(model, found)}
    assert [rows[f'F-01.{n}']['covered'] for n in range(4)] == [True, False, False, True]
    assert rows['F-01.0']['real_api'] and not rows['F-01.3']['real_api']
    assert rows['F-01.1']['scenarios'] == ['a.spec.ts: group > t1 (failed)']


@pytest.mark.parametrize('tags,message', [((), 'no @UC tag'), (('UC-99',), 'unknown tag @UC-99'), (('UC-01', 'F-01.9'), 'unknown tag @F-01.9'), (('UC-01', 'F-02.0'), '@F-02.0 needs @UC-02')])
def test_a_wrong_tag_is_reported(tags, message):
    [problem] = fc.tag_problems(fc.features()[1], list(fc.scenarios(report(('expected', *tags)))))
    assert message in problem


def test_the_command_writes_the_matrix(tmp_path, monkeypatch, capsys):
    source = tmp_path / 'run.json'
    source.write_text(json.dumps(report(('expected', 'UC-01', 'F-01.0'), ('expected', 'UI'))), encoding='utf-8')
    monkeypatch.setattr(fc, 'OUTPUT', tmp_path / 'out')
    fc.main([source])
    assert '| F-01.0 | Sign in and open the workspace of the role | yes | no |' in (tmp_path / 'out/functional.md').read_text(encoding='utf-8')
    assert 'F-01.1 Incorrect credentials' in capsys.readouterr().out
