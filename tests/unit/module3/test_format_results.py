"""Terminal view of saved assessment runs: it repeats the saved result and never adds a safety claim."""
import io
import json
import os
import sys

import pytest

from module3_interactions import format_results as view


def modules(**assessment):
    record = {'raw_source_row': {'Drug_A': 'Alpha', 'Drug_B': 'Beta'}, 'evidence': {'filename': 'a.csv', 'csv_record_1_based': 7}}
    m3 = {'matched_interactions': [{'original_level': 'Major', 'drug_id_pair': ['DDInter1', 'DDInter2'], 'source_records': [record, record]}],
          'requires_hcp_review': True, 'safe_to_take': None, **assessment}
    return [{'status': 'PASS', 'actual_output': {'medications': [{'name_raw': 'Thuốc\x1b A', 'strength_raw': None}]}},
            {'status': 'PASS', 'actual_output': [{'ingredients': [
                {'normalized_ingredient': 'Alpha', 'ddinter_generic_name': 'Alphaine', 'ddinter_id': 'DDInter1', 'mapping_status': 'VERIFIED'},
                {'original_ingredient': 'Beta', 'mapping_status': 'UNRESOLVED'}]}]},
            {'status': 'PASS', 'actual_output': m3}]


CASE = {'id': 'case_1', 'module1': 'PASS', 'module2': 'PASS', 'module3': 'PASS', 'e2e': 'PASS', 'provider': 'saved'}


def text(case=CASE, parts=None, confirmation=None, **options):
    return '\n'.join(view.format_case_summary(case, *(parts or modules()), confirmation, **options))


def test_warning_shows_level_names_and_source_once():
    shown = text()
    assert 'Severity (DDInter): MAJOR' in shown and 'giữa Alpha và Beta' in shown
    assert shown.count('a.csv #7') == 1
    assert 'Alpha -> Alphaine (DDInter1)' in shown and 'Beta — CHƯA ÁNH XẠ ĐƯỢC' in shown
    assert '\x1b' not in shown  # Source text cannot control the terminal.
    assert 'Hàm lượng: CHƯA XÁC ĐỊNH' in shown and 'Safety Conclusion: NOT DETERMINED' in shown


@pytest.mark.parametrize('interaction,names', [
    ({'contexts': [{'left': {'ingredient_name': 'L'}, 'right': {'ingredient_name': 'R'}}]}, 'L và R'),
    ({'drug_id_pair': ['DDInter1', 'DDInter2']}, 'DDInter1 và DDInter2')])
def test_pair_names_fall_back_to_what_was_saved(interaction, names):
    shown = text(parts=modules(matched_interactions=[{'original_level': 'Minor', **interaction}]))
    assert f'giữa {names}.' in shown and 'CHƯA CÓ NGUỒN' in shown


def test_missing_results_and_gaps_are_never_shown_as_safe():
    empty = [{'status': 'BLOCKED', 'reason': 'no model'}, {}, {}]
    shown = text({'id': 'x'}, empty)
    assert 'Chưa có kết quả Module 3.' in shown and 'Lý do: no model' in shown and 'E2E RESULT: BLOCKED' in shown
    shown = text(parts=modules(matched_interactions=[], conflicting_source_pairs=[1], unresolved_mappings=[1], duplicate_ingredients=[1], safe_to_take=True))
    for expected in ('không thể kết luận an toàn', 'MÂU THUẪN', 'CHƯA ĐƯỢC ĐÁNH GIÁ', 'TRÙNG LẶP', 'Phạm vi DDInter: GIỚI HẠN', 'không phải kết luận lâm sàng'):
        assert expected in shown


@pytest.mark.parametrize('confirmation,label', [({'simulated': True}, 'SIMULATED CONFIRMATION'),
                                               ({'real_ui_confirmation': True}, 'REAL UI CONFIRMATION'), ({}, 'NOT RECORDED')])
def test_confirmation_kind_is_named(confirmation, label):
    assert f'Confirmation: {label}' in text(confirmation=confirmation)


def test_color_is_optional(monkeypatch):
    monkeypatch.delenv('NO_COLOR', raising=False)
    assert '\033[31m' in text(color=True)
    assert view._color_enabled('always', io.StringIO()) and not view._color_enabled('auto', io.StringIO())
    monkeypatch.setenv('NO_COLOR', '1')
    assert not view._color_enabled('always', io.StringIO())


@pytest.fixture
def runs(tmp_path):
    def add(name, case=CASE, overall='PASS', age=0):
        folder = tmp_path / name
        folder.mkdir()
        (folder / 'results.json').write_text(json.dumps({'overall': overall, 'cases': [case], 'execution_seconds': 3}), encoding='utf-8')
        for number, part in enumerate(modules(), 1):
            (folder / f'case_1_module{number}.json').write_text(json.dumps(part), encoding='utf-8')
        os.utime(folder / 'results.json', (1_000_000 - age, 1_000_000 - age))
        return folder
    return tmp_path, add


def test_latest_successful_run_is_displayed(runs, monkeypatch, capsys):
    root, add = runs
    add('old', age=50), add('newest_failed', overall='FAIL')
    good = add('good', age=10)
    (root / 'broken').mkdir()
    (root / 'broken' / 'results.json').write_text('{', encoding='utf-8')
    assert view.latest_successful_run(root).name == good.name
    monkeypatch.setattr(sys, 'argv', ['view', '--runs', str(root), '--color', 'never'])
    view.main()
    shown = capsys.readouterr().out
    assert 'saved run: good' in shown and 'Severity (DDInter): MAJOR' in shown


def test_inconsistent_or_missing_runs_are_refused(runs, monkeypatch, capsys):
    root, add = runs
    with pytest.raises(ValueError, match='No saved successful'):
        view.latest_successful_run(root)
    run = add('run')
    for case, message in [({**CASE, 'id': '../x'}, 'Invalid case'), ({**CASE, 'module2': 'FAIL'}, 'inconsistent saved stage')]:
        with pytest.raises(ValueError, match=message):
            view.saved_case_inputs(run, case)
    (run / 'case_1_module3.json').write_text('{"status": "PASS"}', encoding='utf-8')
    with pytest.raises(ValueError, match='without actual'):
        view.saved_case_inputs(run, CASE)
    monkeypatch.setattr(sys, 'argv', ['view', '--run', str(run)])
    with pytest.raises(SystemExit) as stopped:
        view.main()
    assert stopped.value.code == 2 and 'ValueError' in capsys.readouterr().err
