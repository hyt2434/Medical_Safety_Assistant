"""PA5: registry export readers accept plain rows and refuse anything ambiguous."""
from zipfile import ZipFile

import pytest

from shared.dav_import.readers import records

MAIN = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'


def write(tmp_path, name, content):
    path = tmp_path / name
    path.write_text(content, encoding='utf-8', newline='')
    return path


def workbook(tmp_path, rows, sheets=('Thuoc',), target='worksheets/sheet1.xml'):
    path = tmp_path / 'export.xlsx'
    with ZipFile(path, 'w') as archive:
        archive.writestr('xl/workbook.xml', f'<workbook {MAIN} xmlns:r="{REL}"><sheets>' + ''.join(f'<sheet name="{n}" sheetId="{i}" r:id="rId{i}"/>' for i, n in enumerate(sheets, 1)) + '</sheets></workbook>')
        archive.writestr('xl/_rels/workbook.xml.rels', '<Relationships>' + ''.join(f'<Relationship Id="rId{i}" Target="{target}"/>' for i, _ in enumerate(sheets, 1)) + '</Relationships>')
        archive.writestr('xl/sharedStrings.xml', f'<sst {MAIN}><si><t>name</t></si><si><t>Vas</t><t>cam</t></si></sst>')
        archive.writestr('xl/styles.xml', f'<styleSheet {MAIN}><numFmts><numFmt numFmtId="170" formatCode="dd/mm/yyyy"/></numFmts><cellXfs><xf numFmtId="0"/><xf numFmtId="170"/></cellXfs></styleSheet>')
        archive.writestr('xl/worksheets/sheet1.xml', f'<worksheet {MAIN}><sheetData>{rows}</sheetData></worksheet>')
    return path


HEAD = '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="inlineStr"><is><t>strength</t></is></c></row>'


def test_every_format_yields_the_same_row_with_its_position(tmp_path):
    row = {'name': 'Vascam', 'strength': '5'}
    assert list(records(write(tmp_path, 'a.csv', 'name,strength\r\nVascam,5\r\n'))) == [(row, {'record': 1, 'csv_line_end': 2})]
    assert list(records(write(tmp_path, 'a.json', ' [ {"name":"Vascam","strength":"5"} ] '))) == [(row, {'array_index': 0})]
    assert list(records(write(tmp_path, 'a.jsonl', '{"name":"Vascam","strength":"5"}\n'))) == [(row, {'line': 1})]
    assert list(records(workbook(tmp_path, HEAD + '<row r="2"><c r="A2" t="s"><v>1</v></c><c r="B2"><v>5</v></c></row>'))) == [(row, {'sheet': 'Thuoc', 'excel_row': 2})]


def test_long_json_array_is_read_in_blocks(tmp_path):
    path = write(tmp_path, 'long.json', '[' + ',\n'.join('{"name":"%s"}' % ('x' * 900) for _ in range(200)) + ']')
    assert sum(1 for _ in records(path)) == 200


@pytest.mark.parametrize('name,content', [
    ('a.csv', 'name,name\nx,y\n'), ('a.csv', 'name,\nx,y\n'), ('a.csv', 'name,strength\nx\n'), ('a.csv', 'name\nx,y\n'),
    ('a.json', '{"name":"x"}'), ('a.json', '[{"a":1},]'), ('a.json', '[{"a":1} {"a":2}]'), ('a.json', '[{"a":1}] x'), ('a.json', '[1]'), ('a.json', '[{"a":'), ('a.json', '[{"a":NaN}]'),
    ('a.jsonl', '[1]\n'), ('a.jsonl', '{"a":"' + 'x' * (2 * 1024 * 1024) + '"}\n'), ('a.xls', 'x')])
def test_ambiguous_exports_are_refused(tmp_path, name, content):
    with pytest.raises(ValueError):
        list(records(write(tmp_path, name, content)))


@pytest.mark.parametrize('cell', ['<c r="A2"><f>1+1</f><v>2</v></c>', '<c r="A2" t="e"><v>#REF!</v></c>', '<c r="A2" s="1"><v>45000</v></c>', '<c r="C2"><v>1</v></c>', '<c><v>1</v></c>'])
def test_unsafe_cells_are_refused(tmp_path, cell):
    with pytest.raises(ValueError):
        list(records(workbook(tmp_path, HEAD + f'<row r="2">{cell}</row>')))


def test_worksheet_must_be_chosen_when_there_are_several(tmp_path):
    path = workbook(tmp_path, HEAD, sheets=('A', 'B'))
    with pytest.raises(ValueError):
        list(records(path))
    assert list(records(path, sheet='B')) == []
    with pytest.raises(ValueError):
        list(records(workbook(tmp_path, HEAD, target='../secret.xml')))
