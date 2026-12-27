"""Offline import of a drug export: file readers, checkpoints, ingredient mapping and the quality report."""
import json
from zipfile import ZipFile

import pytest

from module2_medications.fixtures import synthetic_rows
from shared.dav_import.common import file_hash
from shared.dav_import.mapping import DDInterAdapter, RxNormAdapter, SavedRxNormCacheAdapter, map_ingredients
from shared.dav_import.pipeline import connect, import_export, review
from shared.dav_import.readers import records
from shared.dav_import.reporting import report, save_report

HASH = 'a' * 64
PROOF = {'source_url': 'https://ddinter2.scbdd.com/x', 'artifact_sha256': HASH, 'locator': 'row 1'}


def write(folder, name, content):
    path = folder / name
    path.write_text(content, encoding='utf-8')
    return path


def read(path, **options):
    return [row for row, _ in records(path, **options)]


# --- Readers ---------------------------------------------------------------

@pytest.mark.parametrize('name,content', [
    ('a.csv', 'name,dose\nA,1\nB,2\n'), ('a.json', ' [{"name":"A","dose":"1"} , {"name":"B","dose":"2"}] '),
    ('a.jsonl', '{"name":"A","dose":"1"}\n{"name":"B","dose":"2"}\n')])
def test_every_text_format_gives_the_same_rows(tmp_path, name, content):
    assert read(write(tmp_path, name, content)) == [{'name': 'A', 'dose': '1'}, {'name': 'B', 'dose': '2'}]


def test_a_json_file_larger_than_one_block_is_read_whole(tmp_path):
    rows = [{'n': i, 'text': 'x' * 900} for i in range(200)]
    assert read(write(tmp_path, 'a.json', json.dumps(rows))) == rows


@pytest.mark.parametrize('name,content,message', [
    ('a.json', '{}', 'top-level array'), ('a.json', '[{} {}]', 'separator'), ('a.json', '[{},]', 'Trailing'),
    ('a.json', '[{"a":', 'truncated'), ('a.json', '[1]', 'must be an object'), ('a.json', '[{}] x', 'Unexpected data'),
    ('a.json', '[{"a":NaN}]', 'Nonfinite'), ('a.csv', 'a,a\n1,2\n', 'Duplicate'), ('a.csv', 'a,\n1,2\n', 'nonempty'),
    ('a.csv', 'a,b\n1\n', 'width'), ('a.jsonl', '[]\n', 'must be an object'), ('a.xls', '', 'Supported')])
def test_damaged_exports_are_refused(tmp_path, name, content, message):
    with pytest.raises(ValueError, match=message):
        read(write(tmp_path, name, content))


def workbook(folder, rows, *, sheets=('Data',), styles=''):
    """The smallest XLSX that Excel's format allows; `rows` holds the raw cell XML."""
    main = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    relation = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    path = folder / 'a.xlsx'
    with ZipFile(path, 'w') as z:
        z.writestr('xl/workbook.xml', f'<workbook {main} xmlns:r="{relation}"><sheets>' + ''.join(
            f'<sheet name="{s}" sheetId="{i}" r:id="r{i}"/>' for i, s in enumerate(sheets)) + '</sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<Relationships>' + ''.join(
            f'<Relationship Id="r{i}" Target="worksheets/sheet{i}.xml"/>' for i in range(len(sheets))) + '</Relationships>')
        z.writestr('xl/sharedStrings.xml', f'<sst {main}><si><t>name</t></si><si><t>do</t><t>se</t></si></sst>')
        z.writestr('xl/styles.xml', f'<styleSheet {main}>{styles}</styleSheet>')
        z.writestr('xl/worksheets/sheet0.xml', f'<worksheet {main}><sheetData>' + ''.join(
            f'<row r="{n}">{cells}</row>' for n, cells in enumerate(rows, 1)) + '</sheetData></worksheet>')
    return path


HEADER = '<c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c>'


def test_workbook_text_and_numbers_keep_their_row(tmp_path):
    path = workbook(tmp_path, [HEADER, '<c r="A2" t="inlineStr"><is><t>A</t></is></c><c r="B2"><v>5</v></c>', '<c r="B3"><v>7</v></c>'])
    assert list(records(path)) == [({'name': 'A', 'dose': '5'}, {'sheet': 'Data', 'excel_row': 2}),
                                   ({'name': '', 'dose': '7'}, {'sheet': 'Data', 'excel_row': 3})]


@pytest.mark.parametrize('cell,message', [
    ('<c r="A2"><f>1+1</f><v>2</v></c>', 'Formula'), ('<c r="A2" t="e"><v>#REF!</v></c>', 'error cell'),
    ('<c r="C2"><v>1</v></c>', 'header width'), ('<c><v>1</v></c>', 'reference missing'), ('<c r="A2" s="1"><v>45000</v></c>', 'dates')])
def test_workbook_values_that_could_be_misread_are_refused(tmp_path, cell, message):
    styles = '<cellXfs><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs>'
    with pytest.raises(ValueError, match=message):
        read(workbook(tmp_path, [HEADER, cell], styles=styles))


def test_a_workbook_with_two_sheets_needs_a_choice(tmp_path):
    path = workbook(tmp_path, [HEADER, '<c r="A2"><v>1</v></c>'], sheets=('Data', 'Notes'))
    with pytest.raises(ValueError, match='Choose one worksheet'):
        read(path)
    assert read(path, sheet='Data') == [{'name': '1', 'dose': ''}]


# --- Import, mapping and report --------------------------------------------

@pytest.fixture
def export(tmp_path):
    source = write(tmp_path, 'fixtures.jsonl', ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in synthetic_rows()))
    manifest = write(tmp_path, 'manifest.json', json.dumps({
        'schema_version': 'dav.authorization.v1', 'source_kind': 'synthetic', 'synthetic_fixture': True, 'source_url': 'synthetic://test',
        'snapshot_at': '2026-10-13T00:00:00+07:00', 'acquisition_method': 'generated_fixture', 'artifact_sha256': file_hash(source),
        'expected_records': len(synthetic_rows()), 'license_or_permission': 'Synthetic'}))
    return source, manifest, tmp_path / 'db.sqlite'


def test_an_interrupted_import_resumes_without_repeating_rows(export):
    with pytest.raises(RuntimeError, match='Injected crash'):
        import_export(*export, chunk_size=4, fail_at_row=7)
    assert report(export[2])['sources'][0]['batch']['state'] == 'FAILED'
    source = import_export(*export, chunk_size=4, stop_after=3)
    paused = report(export[2])['sources'][0]
    assert (paused['batch']['state'], paused['input_rows_committed']) == ('PAUSED', 7)
    assert import_export(*export) == source == import_export(*export)
    done = report(export[2], source)['sources'][0]
    assert done['batch']['state'] == 'COMPLETE' and done['authorized_export_coverage']['fraction'] == 1


def test_the_report_counts_the_data_and_claims_nothing_more(export, tmp_path):
    import_export(*export)
    result = report(export[2])
    source = result['sources'][0]
    rows = len(synthetic_rows())
    assert source['input_rows_committed'] == source['distinct_observations'] == rows
    assert source['field_completeness']['brand_name'] == {'present': rows, 'missing': 0, 'denominator': rows, 'fraction': 1}
    assert source['field_completeness']['strength']['missing'] == sum(not r['strength'] for r in synthetic_rows())
    assert source['issue_occurrences']['REGISTRATION_FORMULATION_CONFLICT'] == 2
    assert source['current_authorization_verified'] == 0 and source['national_population_coverage'] is None
    assert result['integrity'] == {'quick_check': 'ok', 'foreign_key_errors': []}
    save_report(tmp_path / 'report.json', result)
    assert json.loads((tmp_path / 'report.json').read_text(encoding='utf-8'))['database_totals'] == result['database_totals']
    with pytest.raises(FileExistsError):
        save_report(tmp_path / 'report.json', result)
    with pytest.raises(ValueError, match='Unknown source'):
        report(export[2], 'missing')


def record(identity, name, **extra):
    return {'id': identity, 'name': name, 'evidence': PROOF, 'synthetic_fixture': True, **extra}


def test_mapping_creates_candidates_that_still_need_a_review(export):
    import_export(*export)
    adapter = DDInterAdapter([record('DDInter1', 'Paracetamol'), record('DDInter2', 'Dolutegravir'),
                              record('DDInter3', 'Other', synonyms=['Dolutegravir'])], 'r1', synthetic=True)
    created = map_ingredients(export[2], adapter)
    assert created > 0 and map_ingredients(export[2], adapter) == 0  # The second run reuses the saved results.
    coverage = next(c for c in report(export[2])['mapping_coverage'] if c['namespace'] == 'DDInter' and c['synthetic'])
    assert coverage['statuses_across_releases'] == {'CANDIDATE': 1, 'AMBIGUOUS': 1, 'UNRESOLVED': created - 2}
    assert (coverage['candidate_ingredients'], coverage['independently_reviewed_ingredients']) == (1, 0)

    db = connect(export[2])
    found = {row['status']: row['id'] for row in db.execute('SELECT id,status FROM terminology_mappings')}
    db.close()
    proof = [{'locator': 'page 1', 'sha256': HASH}]
    review(export[2], 'mapping', found['CANDIDATE'], 'ingredient_mapping', 'VERIFIED', 'reviewer', proof, 'same substance', '2026-10-13')
    coverage = next(c for c in report(export[2])['mapping_coverage'] if c['namespace'] == 'DDInter' and c['synthetic'])
    assert coverage['independently_reviewed_ingredients'] == 1
    for arguments, message in [
            (('mapping', found['AMBIGUOUS'], 'ingredient_mapping', 'VERIFIED', 'reviewer', proof, 'note'), 'explicit candidate'),
            (('mapping', 'missing', 'ingredient_mapping', 'VERIFIED', 'reviewer', proof, 'note'), 'does not exist'),
            (('mapping', found['CANDIDATE'], 'ingredient_mapping', 'VERIFIED', 'reviewer', [], 'note'), 'needs locators'),
            (('mapping', found['CANDIDATE'], 'ingredient_mapping', 'VERIFIED', ' ', proof, 'note'), 'required')]:
        with pytest.raises(ValueError, match=message):
            review(export[2], *arguments)

    changed = DDInterAdapter([record('DDInter1', 'Paracetamol')], 'r1', synthetic=True)
    with pytest.raises(ValueError, match='changed under same release'):
        map_ingredients(export[2], changed)


def test_only_active_rxnorm_ingredients_are_eligible():
    index = RxNormAdapter([record('1', 'A', tty='IN', concept_status='Active'), record('2', 'B', tty='IN', concept_status='Retired')], 'r', synthetic=True)
    assert index.resolve('a')['target_id'] == '1'
    assert (index.resolve('b')['status'], index.resolve('b')['target_id']) == ('REJECTED', None)


@pytest.mark.parametrize('rows,options,message', [
    ([], {'release': ''}, 'release'), ([record('161', 'x')], {}, 'never RxCUIs'), ([record('DDInter1', '')], {}, 'need a name'),
    ([record('DDInter1', 'x', synthetic_fixture=False)], {}, 'kind mismatch'), ([record('DDInter1', 'x', evidence={})], {}, 'artifact hash'),
    ([record('DDInter1', 'x'), record('DDInter1', 'y')], {}, 'Conflicting'),
    ([record('DDInter1', 'x', synthetic_fixture=False, evidence={**PROOF, 'source_url': 'https://example.org'})], {'synthetic': False}, 'official')])
def test_terminology_without_a_clear_origin_is_refused(rows, options, message):
    with pytest.raises(ValueError, match=message):
        DDInterAdapter(rows, **{'release': 'r', 'synthetic': True, **options})


def test_a_terminology_file_declares_what_it_is(tmp_path):
    content = {'schema_version': 'dav.ingredient_snapshot.v1', 'namespace': 'DDInter', 'synthetic_fixture': True,
               'license_or_permission': 'test', 'release': 'r', 'records': [record('DDInter1', 'x')]}
    path = write(tmp_path, 's.json', json.dumps(content))
    loaded = DDInterAdapter.from_snapshot(path, allow_synthetic=True).resolve('X')
    assert loaded['target_id'] == 'DDInter1' and loaded['evidence'][0]['snapshot_sha256'] == file_hash(path)
    with pytest.raises(ValueError, match='allow_synthetic'):
        DDInterAdapter.from_snapshot(path)
    with pytest.raises(ValueError, match='namespace'):
        RxNormAdapter.from_snapshot(path, allow_synthetic=True)
    path.write_text(json.dumps({**content, 'license_or_permission': ''}), encoding='utf-8')
    with pytest.raises(ValueError, match='license'):
        DDInterAdapter.from_snapshot(path, allow_synthetic=True)


def test_saved_rxnorm_answers_can_be_used_as_an_adapter(tmp_path):
    result = SavedRxNormCacheAdapter(tmp_path, 'r').resolve('x')
    assert result['status'] == 'UNRESOLVED' and result['evidence'][-1]['issues'] == ['CACHE_MISS']
    with pytest.raises(ValueError, match='release'):
        SavedRxNormCacheAdapter(tmp_path, '')
