"""PA5: the terminal summary restates stored results and never upgrades them to a safety conclusion."""
import io
import json
import sys

import pytest

from module3_interactions import format_results as view


def inputs(severity='Major', **assessment):
    side = lambda name: {'ingredient_name': name}
    interaction = {'original_level': severity, 'drug_id_pair': ['DDInter1', 'DDInter2'], 'contexts': [{'left': side('Clarithromycin'), 'right': side('Simvastatin')}],
                   'source_records': [{'evidence': {'filename': 'ddinter_downloads_code_J.csv', 'csv_record_1_based': 12}, 'raw_source_row': {'Drug_A': 'Clarithromycin', 'Drug_B': 'Simvastatin'}}]}
    module1 = {'status': 'PASS', 'actual_output': {'medications': [{'name_raw': 'Hatacil 500', 'strength_raw': '500mg'}, {'name_raw': 'DOMESIM\x1b[31m', 'strength_raw': None}]}}
    module2 = {'status': 'PASS', 'actual_output': [{'ingredients': [
        {'normalized_ingredient': 'clarithromycin', 'ddinter_generic_name': 'Clarithromycin', 'ddinter_id': 'DDInter1', 'mapping_status': 'VERIFIED'},
        {'normalized_ingredient': 'paracetamol', 'ddinter_generic_name': 'Acetaminophen', 'ddinter_id': None, 'mapping_status': 'UNRESOLVED'}]}]}
    module3 = {'status': 'PASS', 'actual_output': {'matched_interactions': [interaction], 'requires_hcp_review': True, 'safe_to_take': None, **assessment}}
    return module1, module2, module3


def text(case=None, *modules, **options):
    return '\n'.join(view.format_case_summary(case or {'id': 'C1', 'e2e': 'PASS'}, *modules, **options))


def test_interaction_shows_severity_and_source():
    output = text(None, *inputs())
    assert 'Severity (DDInter): MAJOR' in output and 'Clarithromycin và Simvastatin' in output
    assert 'ddinter_downloads_code_J.csv #12' in output and 'HCP Review: REQUIRED' in output
    assert 'Safety Conclusion: NOT DETERMINED' in output and '\x1b' not in output
    assert 'paracetamol -> Acetaminophen (CHƯA XÁC ĐỊNH) — CHƯA ÁNH XẠ ĐƯỢC' in output or 'CHƯA ÁNH XẠ ĐƯỢC' in output


@pytest.mark.parametrize('change,expected', [
    ({'contexts': []}, 'Clarithromycin và Simvastatin'), ({'contexts': [], 'source_records': []}, 'DDInter1 và DDInter2'),
    ({'source_records': []}, 'CHƯA CÓ NGUỒN')])
def test_interaction_with_less_evidence(change, expected):
    modules = inputs('Moderate')
    modules[2]['actual_output']['matched_interactions'][0].update(change)
    assert expected in text(None, *modules)


@pytest.mark.parametrize('field,expected', [
    ({'conflicting_source_pairs': [1]}, 'MÂU THUẪN'), ({'unresolved_mappings': [1]}, 'CHƯA ĐƯỢC ĐÁNH GIÁ'), ({'duplicate_ingredients': [1]}, 'TRÙNG LẶP'),
    ({'matched_interactions': []}, 'không thể kết luận an toàn'), ({'safe_to_take': True}, 'không phải kết luận lâm sàng'), ({'requires_hcp_review': None}, 'NOT RECORDED'),
    ({'requires_hcp_review': False}, 'NOT REQUIRED IN SOURCE OUTPUT')])
def test_limits_are_always_stated(field, expected):
    assert expected in text(None, *inputs(**field))


def test_missing_stages_and_confirmation_labels():
    empty = ({'status': 'FAIL', 'reason': 'OCR dừng'}, {'status': 'BLOCKED'}, {'status': 'BLOCKED'})
    output = text({'id': None, 'e2e': None}, *empty)
    assert 'Chưa có kết quả trích xuất thuốc.' in output and 'Chưa có kết quả Module 3.' in output and 'Lý do: OCR dừng' in output and 'E2E RESULT: BLOCKED' in output
    assert 'SIMULATED CONFIRMATION' in text(None, *inputs(), {'simulated': True})
    assert 'REAL UI CONFIRMATION' in text(None, *inputs(), {'real_ui_confirmation': True}, color=True)


def test_color_modes(monkeypatch):
    class Terminal(io.StringIO):
        def isatty(self): return True
    monkeypatch.delenv('NO_COLOR', raising=False); monkeypatch.setenv('TERM', 'xterm')
    assert view._color_enabled('always', io.StringIO()) and view._color_enabled('auto', Terminal())
    assert not view._color_enabled('never', Terminal()) and not view._color_enabled('auto', io.StringIO())
    monkeypatch.setenv('NO_COLOR', '1')
    assert not view._color_enabled('always', Terminal())


def save(folder, overall='PASS', case=None):
    folder.mkdir(parents=True)
    case = case or {'id': 'C1', 'e2e': 'PASS', 'module1': 'PASS', 'module2': 'PASS', 'module3': 'PASS'}
    (folder / 'results.json').write_text(json.dumps({'overall': overall, 'cases': [case], 'execution_seconds': 3}), encoding='utf-8')
    for number, module in enumerate(inputs(), 1):
        (folder / f'C1_module{number}.json').write_text(json.dumps(module), encoding='utf-8')
    return folder


def test_saved_run_is_displayed_without_running_anything(tmp_path):
    save(tmp_path / 'old', overall='FAIL'); newest = save(tmp_path / 'new')
    (tmp_path / 'broken').mkdir(); (tmp_path / 'broken' / 'results.json').write_text('{', encoding='utf-8')
    assert view.latest_successful_run(tmp_path).name == 'new'
    (newest / 'C1_confirmation.json').write_text('{"simulated": true}', encoding='utf-8')
    stream = io.StringIO()
    assert view.display_saved_run(newest, stream=stream)['overall'] == 'PASS'
    assert 'SIMULATED CONFIRMATION' in stream.getvalue() and '3 giây' in stream.getvalue()


def test_inconsistent_saved_results_are_refused(tmp_path):
    run = save(tmp_path / 'run'); good = {'id': 'C1', 'e2e': 'PASS', 'module1': 'PASS', 'module2': 'PASS', 'module3': 'PASS'}
    for case in ({**good, 'id': '../x'}, {**good, 'module1': 'FAIL'}):
        with pytest.raises(ValueError):
            view.saved_case_inputs(run, case)
    (run / 'C1_module3.json').write_text('{"status":"PASS","actual_output":null}', encoding='utf-8')
    with pytest.raises(ValueError):
        view.saved_case_inputs(run, good)
    (run / 'C1_module3.json').write_text('{"status":"FAIL"}', encoding='utf-8')
    with pytest.raises(ValueError):
        view.saved_case_inputs(run, {**good, 'module3': 'FAIL'})


def test_command_reports_a_missing_run_without_details(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, 'argv', ['view', '--runs', str(tmp_path)])
    with pytest.raises(SystemExit) as stopped:
        view.main()
    assert stopped.value.code == 2 and 'Cannot display saved results' in capsys.readouterr().err
    monkeypatch.setattr(sys, 'argv', ['view', '--run', str(save(tmp_path / 'ok')), '--color', 'never'])
    view.main()
    assert 'E2E RESULT: PASS' in capsys.readouterr().out
