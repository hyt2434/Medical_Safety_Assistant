"""PA5: conversion of one captured registration row (synthetic capture, no network)."""
from copy import deepcopy
import json
import sys

import pytest

from module2_medications import registration_parser as parser

HEADERS = ['Tên thuốc', 'Hoạt chất chính - Hàm lượng', 'Dạng bào chế', 'Cơ sở sản xuất', 'Số đăng ký', 'Ngày hết hiệu lực', 'Quy cách đóng gói']
VALUES = ['MYPARA 500', 'Paracetamol 500mg', 'Viên nén', 'Công ty Thử Nghiệm', '893100000123 (Hiệu lực) (SĐK cũ: VD-12345-10)', '31/12/2028', 'Hộp 10 vỉ x 10 viên']


def capture(values=VALUES, headers=HEADERS):
    return {'schema_version': 'dav.grid_capture.v1', 'source_url': parser.SOURCE, 'requested_record': 'MYPARA 500',
            'synthetic_test_fixture': True, 'grid_parts': [{'name': 'single',
                'headers': [{'physical_column': i, 'header_text': h} for i, h in enumerate(headers)],
                'row': {'dom_row_index': 0, 'cells': [{'physical_column': i, 'header_column': i, 'raw_text': v} for i, v in enumerate(values)]}}]}


def changed(**fields):
    names = ('name', 'composition', 'form', 'maker', 'registration', 'expiry', 'packaging')
    return parser.convert(capture([fields.get(n, v) for n, v in zip(names, VALUES)]))


def test_complete_row_keeps_every_field_and_still_needs_review():
    record = changed()
    assert record['medication_name'] == 'MYPARA 500'
    assert record['active_ingredients'] == ['Paracetamol'] and record['strengths'] == ['500mg']
    assert record['registration_number'] == '893100000123' and record['previous_registration_number'] == 'VD-12345-10'
    assert record['registration_status_displayed'] == 'Hiệu lực' and record['registration_expiry'] == '31/12/2028'
    assert record['verification_status'] == 'REVIEW_REQUIRED' and record['automatic_reference_acceptance'] is False


@pytest.mark.parametrize('header,role', [
    ('Số đăng ký cũ', 'previous_registration_number'), ('Ngày hết hạn', 'registration_expiry'), ('Số GPLH', 'registration_number'),
    ('Tên thuốc', 'medication_name'), ('Thành phần', 'active_ingredients'), ('Nồng độ', 'strengths'), ('Dosage form', 'dosage_form'),
    ('Nhà sản xuất', 'manufacturer'), ('Địa chỉ cơ sở sản xuất', None), ('Packaging', 'packaging'), ('STT', None)])
def test_header_roles(header, role):
    assert parser.role(header) == role


@pytest.mark.parametrize('fields,issue,field', [
    ({'expiry': '31/02/2028'}, 'expiry_invalid_calendar_date', 'registration_expiry'),
    ({'expiry': 'hết 2028'}, 'expiry_not_an_explicit_date', 'registration_expiry'),
    ({'registration': '893100000123 893100000124'}, 'registration_number_ambiguous_or_unsupported', 'registration_number'),
    ({'composition': 'Paracetamol 500mg; Caffeine 65mg'}, 'combined_composition_requires_review', 'active_ingredients'),
    ({'composition': 'Paracetamol + Caffeine 500mg'}, 'combination_association_not_verified', 'active_ingredients'),
    ({'composition': 'Paracetamol 0mg'}, 'strength_unit_missing_or_unsupported', 'strengths'),
    ({'maker': ''}, 'manufacturer_unavailable', 'manufacturer')])
def test_uncertain_values_are_left_empty(fields, issue, field):
    record = changed(**fields)
    assert issue in record['issues'] and record[field] is None


def test_conflicting_previous_numbers_and_columns():
    record = parser.convert(capture(VALUES + ['VD-99999-10'], HEADERS + ['Số đăng ký cũ']))
    assert record['previous_registration_number'] is None and 'previous_registration_number_conflicting_sources' in record['issues']
    record = parser.convert(capture(VALUES + ['Viên nang'], HEADERS + ['Dạng bào chế']))
    assert record['dosage_form'] is None and 'dosage_form_multiple_or_conflicting_columns' in record['issues']


def test_separate_strength_conflict_and_hidden_columns():
    record = parser.convert(capture(VALUES + ['250mg'], HEADERS + ['Hàm lượng']))
    assert 'combined_and_separate_strength_conflict' in record['issues']
    value = capture(VALUES + ['Viên nang'], HEADERS + ['Dạng bào chế'])
    value['grid_parts'][0]['row']['cells'][-1]['rendered'] = False
    assert parser.convert(value)['dosage_form'] == 'Viên nén'


def broken(change):
    value = deepcopy(capture())
    change(value)
    return value


@pytest.mark.parametrize('change', [
    lambda v: v.update(schema_version='x'), lambda v: v.update(source_url='http://example.com'),
    lambda v: v.update(source_url=parser.SOURCE + '?session=1'), lambda v: v.update(requested_record='OTHER'),
    lambda v: v.update(grid_parts={}), lambda v: v.update(grid_parts=[]), lambda v: v.update(grid_parts=[{}]),
    lambda v: v['grid_parts'][0].update(headers=[]), lambda v: v['grid_parts'][0]['headers'].pop(),
    lambda v: v['grid_parts'][0]['headers'][1].update(physical_column=0),
    lambda v: v['grid_parts'][0]['row']['cells'][1].update(physical_column=5),
    lambda v: v['grid_parts'][0]['row']['cells'][1].update(raw_text=5),
    lambda v: v['grid_parts'][0]['row']['cells'][1].update(header_column=99),
    lambda v: v['grid_parts'][0]['row']['cells'][1].update(header_column=0),
    lambda v: v['grid_parts'][0]['row']['cells'][0].update(raw_text='OTHER 500')])
def test_malformed_capture_is_refused(change):
    with pytest.raises(ValueError):
        parser.convert(broken(change))
    with pytest.raises(ValueError):
        parser.convert([])


def test_split_tables_need_the_same_row():
    value = capture()
    single = value['grid_parts'][0]
    def part(columns, row):
        return {'name': str(columns.start), 'headers': [{**single['headers'][i], 'physical_column': n} for n, i in enumerate(columns)],
                'row': {**row, 'cells': [{**single['row']['cells'][i], 'physical_column': n, 'header_column': n} for n, i in enumerate(columns)]}}
    def split(left, right):
        return {**value, 'grid_parts': [part(range(0, 3), left), part(range(3, 7), right)]}
    assert 'split_row_linkage_needs_visual_confirmation' in parser.convert(split({'dom_row_index': 0}, {'dom_row_index': 0}))['issues']
    assert parser.convert(split({'row_uid': 'a'}, {'row_uid': 'a'}))['manufacturer'] == 'Công ty Thử Nghiệm'
    for left, right in (({'row_uid': 'a'}, {'row_uid': 'b'}), ({'dom_row_index': 0}, {'dom_row_index': 1})):
        with pytest.raises(ValueError):
            parser.convert(split(left, right))


def html(headers=HEADERS, values=VALUES, extra=''):
    return '<table><thead><tr>' + ''.join(f'<th>{h}</th>' for h in headers) + '</tr></thead><tbody><tr data-uid="u1">' + \
        ''.join(f'<td>{v}</td>' for v in values) + extra + '</tr></tbody></table>'


def test_html_fragment_matches_the_json_capture():
    record = parser.convert(parser.capture_from_html('<script>ignored</script>' + html()))
    assert {f: record[f] for f in parser.FIELDS} == {f: changed()[f] for f in parser.FIELDS}
    hidden = parser.capture_from_html(html(HEADERS + ['Ghi chú'], VALUES, '<td style="display: none">ẩn<br></td>'))
    assert hidden['grid_parts'][0]['row']['cells'][-1]['raw_text'] is None


@pytest.mark.parametrize('text', ['<p>none</p>', html() + html(), '<table><tr><td><table></table></td></tr></table>',
    '<table><tbody><tr><td>x</td></tr></tbody></table>', html().replace('<th>', '<th colspan="2">', 1), html().replace('<td>', '<td colspan="2">', 1)])
def test_unsupported_html_is_refused(text):
    with pytest.raises(ValueError):
        parser.capture_from_html(text)


@pytest.mark.parametrize('text', ['{"a":1,"a":2}', '{"a":NaN}'])
def test_ambiguous_json_is_refused(text):
    with pytest.raises(ValueError):
        parser.load_json(text)


def test_projection_and_comparison_never_accept_automatically(tmp_path):
    record = changed()
    candidate = parser.hybrid_schema_candidate(record)
    assert candidate['status'] == 'REVIEW_REQUIRED' and candidate['requires_user_review'] is True
    assert candidate['ingredients'][0]['inn_name'] == 'Paracetamol' and candidate['ingredients'][0]['strength'] == '500mg'
    reference = tmp_path / 'reference.json'
    reference.write_text(json.dumps({'records': [{'id': 'mypara', 'review_method': 'synthetic', 'medication_name': 'Mypara 500', 'ingredients': ['paracetamol'],
        'strengths': ['500 mg'], 'dosage_form': 'Viên nang', 'manufacturer': 'Công ty, Thử Nghiệm', 'registration_numbers': ['893100000123', 'VD-12345-10']}]}), encoding='utf-8')
    comparison = parser.compare_pdf(record, reference)
    assert comparison['field_outcomes']['strengths'] == 'matches_prior_pdf' and comparison['field_outcomes']['dosage_form'] == 'discrepancy_review_required'
    assert comparison['manufacturer_punctuation_only_difference'] is True and comparison['values_repaired_from_pdf'] is False


def test_command_writes_a_new_file_only(tmp_path, monkeypatch, capsys):
    source, output = tmp_path / 'row.json', tmp_path / 'out' / 'record.json'
    source.write_text(json.dumps(capture()), encoding='utf-8')
    monkeypatch.setattr(sys, 'argv', ['parser', '--input', str(source), '--output', str(output)])
    parser.main()
    assert json.loads(output.read_text(encoding='utf-8'))['capture_sha256'] and 'REVIEW_REQUIRED' in capsys.readouterr().out
    with pytest.raises(SystemExit):
        parser.main()
