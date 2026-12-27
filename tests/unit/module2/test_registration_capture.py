"""Conversion of one captured registry row: uncertain values are left empty with an issue, never guessed."""
import json

import pytest

from module2_medications import registration_parser as parser

COLUMNS = {'Tên thuốc': 'MYPARA 500', 'Hoạt chất': 'Synthetic A', 'Hàm lượng': '500 mg', 'Dạng bào chế': 'Viên nén',
           'Cơ sở sản xuất': 'Synthetic Works', 'Số đăng ký': 'VD-11111-11 (Hiệu lực) (SĐK cũ: VD-22222-22)',
           'Ngày hết hạn': '31/12/2030', 'Quy cách đóng gói': 'Hộp 10 viên', 'Ghi chú': 'x'}


def page(changes=None):
    columns = {k: v for k, v in {**COLUMNS, **(changes or {})}.items() if v is not None}
    return ('<table><thead><tr>' + ''.join(f'<th>{h}</th>' for h in columns) + '</tr></thead><tbody><tr data-uid="r">'
            + ''.join(f'<td>{v}</td>' for v in columns.values()) + '</tr></tbody></table>')


def convert(**changes):
    return parser.convert(parser.capture_from_html(page(changes.get('columns'))))


def split(first='r', second='r', index=0):
    """The same row in two linked table parts, as a grid with a fixed column shows it."""
    single = parser.capture_from_html(page())
    [part] = single['grid_parts']
    def piece(name, start, stop, uid, position):
        return {'name': name, 'headers': [{**h, 'physical_column': i} for i, h in enumerate(part['headers'][start:stop])],
                'row': {'dom_row_index': position, 'row_uid': uid, 'cells': [
                    {**c, 'physical_column': i, 'header_column': i} for i, c in enumerate(part['row']['cells'][start:stop])]}}
    return {**single, 'grid_parts': [piece('locked', 0, 2, first, 0), piece('scroll', 2, 9, second, index)]}


def test_a_complete_row_keeps_every_field_and_still_needs_review():
    record = convert()
    assert {f: record[f] for f in parser.FIELDS} == {
        'medication_name': 'MYPARA 500', 'active_ingredients': ['Synthetic A'], 'strengths': ['500 mg'], 'dosage_form': 'Viên nén',
        'manufacturer': 'Synthetic Works', 'registration_number': 'VD-11111-11', 'previous_registration_number': 'VD-22222-22',
        'registration_expiry': '31/12/2030', 'packaging': 'Hộp 10 viên'}
    assert record['registration_status_displayed'] == 'Hiệu lực'
    assert (record['verification_status'], record['automatic_reference_acceptance']) == ('REVIEW_REQUIRED', False)


@pytest.mark.parametrize('column,value,field,issue', [
    ('Hàm lượng', '500', 'strengths', 'strength_unit_missing_or_unsupported'), ('Hàm lượng', '0 mg', 'strengths', 'strength_unit_missing_or_unsupported'),
    ('Hoạt chất', 'A; B', 'active_ingredients', 'combination_association_not_verified'),
    ('Số đăng ký', 'VD-11111-11 VD-22222-22', 'registration_number', 'registration_number_ambiguous_or_unsupported'),
    ('Ngày hết hạn', 'còn hạn', 'registration_expiry', 'expiry_not_an_explicit_date'), ('Ngày hết hạn', '31/02/2030', 'registration_expiry', 'expiry_invalid_calendar_date'),
    ('Dạng bào chế', '', 'dosage_form', 'dosage_form_unavailable'), ('Tên thuốc gốc', 'KHÁC', None, None)])
def test_an_uncertain_value_is_left_empty_with_its_reason(column, value, field, issue):
    if field is None:  # Two name columns that disagree: the row cannot be tied to the requested product.
        with pytest.raises(ValueError, match='not exactly'):
            convert(columns={column: value})
        return
    record = convert(columns={column: value})
    assert record[field] is None and issue in record['issues']


@pytest.mark.parametrize('text,ingredients,strengths', [('Synthetic A 500 mg', ['Synthetic A'], ['500 mg']), ('A 500 mg, B 20 mg', None, None), ('Synthetic A', None, None)])
def test_a_combined_ingredient_column_is_split_only_when_it_is_clear(text, ingredients, strengths):
    record = convert(columns={'Hoạt chất': None, 'Hàm lượng': None, 'Hoạt chất - Hàm lượng': text})
    assert (record['active_ingredients'], record['strengths']) == (ingredients, strengths)


def test_two_sources_for_the_previous_number_that_disagree_leave_it_empty():
    record = convert(columns={'Số đăng ký cũ': 'VD-33333-33'})
    assert record['previous_registration_number'] is None and 'previous_registration_number_conflicting_sources' in record['issues']


def test_split_tables_are_joined_by_row_identity_or_position():
    assert 'split_row_linkage_needs_visual_confirmation' not in parser.convert(split())['issues']
    assert 'split_row_linkage_needs_visual_confirmation' in parser.convert(split(None, None))['issues']
    with pytest.raises(ValueError, match='different grid identities'):
        parser.convert(split('r', 'other'))
    with pytest.raises(ValueError, match='ordering is ambiguous'):
        parser.convert(split(None, None, index=1))


def change(path, value):
    capture = parser.capture_from_html(page())
    target = capture
    for step in path[:-1]:
        target = target[step]
    target[path[-1]] = value
    return capture


PART = ('grid_parts', 0)
@pytest.mark.parametrize('capture,message', [
    ([], 'JSON object'), (change(['schema_version'], 'v0'), 'schema'), (change(['source_url'], parser.SOURCE + '?session=1'), 'canonical'),
    (change(['requested_record'], 'OTHER'), 'Only MYPARA'), (change(['requested_record'], ''), 'Only MYPARA'), (change(['grid_parts'], {}), 'must be a list'), (change(['grid_parts'], []), 'Expected one table'),
    (change(['grid_parts'], [{}]), 'requires headers'), (change([*PART, 'headers'], []), 'No column headers'),
    (change([*PART, 'row', 'cells'], []), 'count mismatch'), (change([*PART, 'headers', 1, 'physical_column'], 0), 'Duplicate header'),
    (change([*PART, 'row', 'cells', 1, 'physical_column'], 5), 'Noncontiguous'), (change([*PART, 'row', 'cells', 1, 'raw_text'], 5), 'string or null'),
    (change([*PART, 'row', 'cells', 1, 'header_column'], 50), 'missing header'), (change([*PART, 'row', 'cells', 1, 'header_column'], 0), 'one header')])
def test_a_damaged_capture_is_refused(capture, message):
    with pytest.raises(ValueError, match=message):
        parser.convert(capture)


@pytest.mark.parametrize('html,message', [
    ('<p>none</p>', 'one standalone table'), ('<table><tr><td><table></table></td></tr></table>', 'Nested'),
    ('<table><tbody><tr><td>a</td></tr></tbody></table>', 'one header row'),
    (page().replace('<th>', '<th colspan="2">', 1), 'spanned headers'), (page().replace('<td>', '<td colspan="2">', 1), 'Merged data cell')])
def test_unsupported_html_is_refused(html, message):
    with pytest.raises(ValueError, match=message):
        parser.capture_from_html(html)


def test_hidden_cells_and_scripts_are_not_read():
    html = page().replace('<td>Synthetic Works', '<td style="display: none">Secret').replace('<td>Viên nén', '<td><script>bad</script>Viên<br>nén')
    record = parser.convert(parser.capture_from_html(html))
    assert record['manufacturer'] is None and record['dosage_form'] == 'Viên nén' and 'Secret' not in json.dumps(record)


@pytest.mark.parametrize('text', ['{"a": 1, "a": 2}', '{"a": NaN}'])
def test_ambiguous_json_is_refused(text):
    with pytest.raises(ValueError):
        parser.load_json(text)


def test_the_command_writes_a_new_file_and_never_replaces_one(tmp_path, monkeypatch, capsys):
    source, target, earlier = tmp_path / 'row.html', tmp_path / 'out/record.json', tmp_path / 'earlier.json'
    source.write_text(page(), encoding='utf-8')
    earlier.write_text(json.dumps({'records': [{'id': 'mypara', 'review_method': 'synthetic', 'medication_name': 'Mypara 500', 'ingredients': ['Synthetic A'],
        'strengths': ['500mg'], 'dosage_form': 'Viên nén', 'manufacturer': 'Other Works', 'registration_numbers': ['VD-22222-22', 'VD-11111-11']}]}), encoding='utf-8')
    monkeypatch.setattr('sys.argv', ['parser', '--input', str(source), '--output', str(target), '--compare-pdf', str(earlier)])
    parser.main()
    saved = json.loads(target.read_text(encoding='utf-8'))
    assert saved['pdf_comparison']['strict_agreements'] == 5 and 'prior_pdf_manufacturer_discrepancy' in saved['issues']
    assert saved['manufacturer'] == 'Synthetic Works' and len(saved['capture_sha256']) == 64
    before = target.read_bytes()
    with pytest.raises(SystemExit):
        parser.main()
    assert target.read_bytes() == before


def test_the_candidate_for_module_2_is_not_accepted_automatically():
    candidate = parser.hybrid_schema_candidate(convert())
    assert candidate['ingredients'][0]['strength'] == '500 mg' and candidate['local_medication']['registration_number'] == 'VD-11111-11'
    assert (candidate['status'], candidate['requires_user_review'], candidate['automatic_reference_acceptance']) == ('REVIEW_REQUIRED', True, False)
