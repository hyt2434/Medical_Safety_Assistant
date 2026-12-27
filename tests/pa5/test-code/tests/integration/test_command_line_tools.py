"""PA5 system tests of the command-line data tools: each command runs end to end on synthetic files in a temporary folder.

Brands, registration numbers, authorisations and evidence files below are invented for these tests and say nothing
about real products. No command here contacts a network.
"""
import csv
import hashlib
import json
import runpy
import sqlite3
import sys
from urllib.parse import urlencode
from xml.sax.saxutils import escape

import pytest

from module2_medications.fixtures import synthetic_rows
from shared.dav_import.common import digest, file_hash
from shared.dav_import.mapping import SavedRxNormCacheAdapter, map_ingredients
from shared.dav_import.pipeline import import_export, review
from shared.dav_import.reporting import report
from shared.paths import PROJECT_ROOT
from tests.fixtures.ddinter import write_collection


@pytest.fixture
def command(monkeypatch, capsys):
    def run(module, *args):
        monkeypatch.setattr(sys, 'argv', [module, *map(str, args)])
        capsys.readouterr()
        runpy.run_module(module, run_name='__main__', alter_sys=False)
        return capsys.readouterr().out
    return run


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False), encoding='utf-8')
    return path


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


# --- shared.dav_import: import, resume, report, map -------------------------------------------------------------

def export_rows():
    base = {'synthetic_fixture': True, 'verification_status': 'REVIEW_REQUIRED', 'event_type': 'original_grant',
            'dosage_form': 'Viên nén', 'manufacturer': 'Synthetic Test Manufacturer', 'route': 'Uống'}
    rows = [
        {**base, 'brand_name': 'Synthetic Para', 'registration_number': 'VD-200-26', 'ingredients': 'Paracetamol', 'strength': '500 mg',
         'effective_date': '01/02/2026', 'valid_until': '2031-02-01', 'previous_registration_number': 'VD-1-10'},
        {**base, 'brand_name': 'Synthetic Duo', 'registration_number': 'VD-201-26', 'ingredients': 'Paracetamol; Caffeine', 'strength': '500 mg; 65 mg'},
        {**base, 'brand_name': 'Synthetic Uneven', 'registration_number': 'VD-202-26', 'ingredients': 'Paracetamol + Caffeine', 'strength': '500 mg'},
        {**base, 'brand_name': 'Synthetic JSON', 'registration_number': 'VD-203-26',
         'ingredients': [{'name': 'Dolutegravir', 'strength': '50mg'}, {'name': 'Unknown salt', 'strength': '1,250 mg', 'basis': 'salt'}], 'strength': None},
        {**base, 'brand_name': 'Synthetic Dates', 'registration_number': 'VD-204-26', 'ingredients': 'Paracetamol', 'strength': '10 mg/ml',
         'effective_date': '2030-01-01', 'valid_until': '2026-01-01'},
        {**base, 'brand_name': 'Synthetic Bad Date', 'registration_number': 'VD-205-26', 'ingredients': 'Paracetamol', 'strength': '5%',
         'effective_date': 'sometime', 'event_type': 'other'},
        {**base, 'brand_name': '', 'registration_number': 'VD-206-26', 'ingredients': 'Paracetamol', 'strength': '500 mg'},
        {**base, 'brand_name': 'Synthetic Empty', 'registration_number': 'VD-207-26', 'ingredients': '', 'strength': ''},
        {**base, 'brand_name': 'Synthetic Other Formula', 'registration_number': 'VD-200-26', 'ingredients': 'Caffeine', 'strength': '65 mg'},
        {**base, 'brand_name': 'Synthetic Inline', 'registration_number': 'VD-208-26', 'ingredients': 'Paracetamol 500mg/Caffeine', 'strength': '500 mg', 'dosage_form': 'Dạng lạ'},
    ]
    return rows + [dict(rows[0])]


def manifest(source, rows, **changes):
    return save(source.parent / (source.name + '.manifest.json'), {
        'schema_version': 'dav.authorization.v1', 'source_kind': 'synthetic', 'synthetic_fixture': True, 'source_url': 'synthetic://pa5-command-line',
        'snapshot_at': '2026-12-01T00:00:00+07:00', 'acquisition_method': 'generated_fixture', 'artifact_sha256': file_hash(source),
        'expected_records': rows, 'license_or_permission': 'Synthetic engineering cases', **changes})


def jsonl(path, rows):
    return save(path, ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows))


def test_import_pauses_resumes_and_reports(command, tmp_path):
    rows = export_rows()
    source = jsonl(tmp_path / 'export.jsonl', rows)
    options = ('--input', source, '--manifest', manifest(source, len(rows)), '--db', tmp_path / 'db/reference.sqlite', '--as-of', '2026-12-27', '--chunk-size', 2)
    first = json.loads(command('shared.dav_import', 'import', *options, '--stop-after', 3))
    assert first['batch']['state'] == 'PAUSED' and first['batch']['last_row'] == 3
    second = json.loads(command('shared.dav_import', 'import', *options, '--report', tmp_path / 'import.json'))
    assert second['source_id'] == first['source_id'] and second['batch']['state'] == 'COMPLETE' and second['batch']['last_row'] == len(rows)
    assert json.loads(command('shared.dav_import', 'import', *options))['batch'] == second['batch']      # running again adds nothing
    command('shared.dav_import', 'report', '--db', tmp_path / 'db/reference.sqlite', '--output', tmp_path / 'report.json')
    value = load(tmp_path / 'report.json')
    result = value['sources'][0]
    assert result['input_rows_committed'] == len(rows) and result['duplicate_occurrences_within_source'] == 1
    assert result['validation_occurrences']['QUARANTINED'] == 3                                    # date order, no brand, no ingredient
    assert {'COMPONENT_STRENGTH_COUNT', 'REGISTRATION_FORMULATION_CONFLICT', 'UNKNOWN_DOSAGE_FORM', 'INVALID_DATE_effective_date',
            'DATE_ORDER', 'MISSING_BRAND_NAME', 'MISSING_INGREDIENTS', 'INLINE_STRENGTH_IN_NAME'} <= set(result['issue_occurrences'])
    assert result['current_authorization_verified'] == 0 and value['integrity'] == {'quick_check': 'ok', 'foreign_key_errors': []}


def snapshot(path, namespace, records, release='2026-12'):
    evidence = lambda r: {'source_url': 'synthetic://terminology', 'artifact_sha256': '0' * 64, 'locator': r['id']}
    return save(path, {'schema_version': 'dav.ingredient_snapshot.v1', 'namespace': namespace, 'synthetic_fixture': True, 'release': release,
                       'license_or_permission': 'Synthetic', 'records': [{**r, 'synthetic_fixture': True, 'evidence': evidence(r)} for r in records]})


def test_ingredient_mapping_keeps_candidates_for_review(command, tmp_path):
    rows, db = export_rows(), tmp_path / 'reference.sqlite'
    source = jsonl(tmp_path / 'export.jsonl', rows)
    command('shared.dav_import', 'import', '--input', source, '--manifest', manifest(source, len(rows)), '--db', db, '--as-of', '2026-12-27')
    rx = snapshot(tmp_path / 'rx.json', 'RxNorm', [
        {'id': '161', 'name': 'Acetaminophen', 'synonyms': ['Paracetamol'], 'tty': 'IN', 'concept_status': 'Active'},
        {'id': '1886', 'name': 'Caffeine', 'tty': 'IN', 'concept_status': 'Active'}, {'id': '1887', 'name': 'Caffeine', 'tty': 'IN', 'concept_status': 'Active'},
        {'id': '9', 'name': 'Dolutegravir', 'tty': 'BN', 'concept_status': 'Active'}])
    ddi = snapshot(tmp_path / 'ddi.json', 'DDInter', [{'id': 'DDInter14', 'name': 'Paracetamol'}])
    map_with = lambda namespace, path, *more: command('shared.dav_import', 'map', '--db', db, '--namespace', namespace, '--snapshot', path, *more)
    with pytest.raises(ValueError, match='allow_synthetic'):
        map_with('RxNorm', rx)
    total = json.loads(map_with('RxNorm', rx, '--allow-synthetic'))['new_ingredient_mappings']
    assert total >= 4 and json.loads(map_with('RxNorm', rx, '--allow-synthetic'))['new_ingredient_mappings'] == 0
    assert json.loads(map_with('DDInter', ddi, '--allow-synthetic'))['new_ingredient_mappings'] == total
    with sqlite3.connect(db) as store:
        found = dict(store.execute("SELECT input_name,status FROM terminology_mappings WHERE namespace='RxNorm'"))
        candidate = store.execute("SELECT id FROM terminology_mappings WHERE status='CANDIDATE' AND namespace='DDInter'").fetchone()[0]
        rejected = store.execute("SELECT id FROM terminology_mappings WHERE status!='CANDIDATE'").fetchone()[0]
    assert found['Paracetamol'] == 'CANDIDATE' and found['Caffeine'] == 'AMBIGUOUS' and found['Dolutegravir'] == 'REJECTED'
    proof = [{'locator': 'synthetic://review', 'sha256': '0' * 64}]
    review(db, 'mapping', candidate, 'ingredient_mapping', 'VERIFIED', 'synthetic reviewer', proof, 'fixture decision', '2026-12-27')
    with pytest.raises(ValueError, match='candidate identifier'):
        review(db, 'mapping', rejected, 'ingredient_mapping', 'VERIFIED', 'synthetic reviewer', proof, 'fixture decision')
    coverage = next(c for c in report(db)['mapping_coverage'] if c['namespace'] == 'DDInter' and c['synthetic'])
    assert coverage['independently_reviewed_ingredients'] == 1 and coverage['candidate_ingredients'] == 1
    changed = snapshot(tmp_path / 'changed.json', 'DDInter', [{'id': 'DDInter15', 'name': 'Paracetamol'}])
    with pytest.raises(ValueError, match='new release identifier'):
        map_with('DDInter', changed, '--allow-synthetic')


HEADERS = {'Tên thuốc': 'brand_name', 'Số đăng ký': 'registration_number', 'Hoạt chất': 'ingredients', 'Hàm lượng': 'strength',
           'Dạng bào chế': 'dosage_form', 'Cơ sở sản xuất': 'manufacturer', 'synthetic_fixture': 'synthetic_fixture'}


@pytest.mark.parametrize('kind', ['csv', 'json', 'xlsx'])
def test_import_reads_office_exports_with_vietnamese_headers(command, tmp_path, kind):
    rows = [{h: (True if f == 'synthetic_fixture' else r[f]) for h, f in HEADERS.items()} for r in export_rows() if isinstance(r['ingredients'], str)]
    source = tmp_path / ('export.' + kind)
    extra = ()
    if kind == 'csv':
        with source.open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(HEADERS), delimiter=';')
            writer.writeheader()
            writer.writerows({**r, 'synthetic_fixture': 'true'} for r in rows)
        extra = ('--delimiter', ';')
    elif kind == 'json':
        save(source, rows)
    else:
        from tests.unit.test_export_readers import workbook
        cell = lambda column, line, value: f'<c r="{chr(65 + column)}{line}" t="inlineStr"><is><t>{escape(str(value).lower() if value is True else str(value))}</t></is></c>'
        source = workbook(tmp_path, ''.join(f'<row r="{line}">' + ''.join(cell(i, line, v) for i, v in enumerate(values)) + '</row>'
                                            for line, values in enumerate([list(HEADERS), *(r.values() for r in rows)], 1)))
        extra = ('--sheet', 'Thuoc')
    mapping = save(tmp_path / 'columns.json', {'brand_name': 'Tên thuốc'})
    result = json.loads(command('shared.dav_import', 'import', '--input', source, '--manifest', manifest(source, len(rows)), '--db', tmp_path / 'r.sqlite',
                                '--as-of', '2026-12-27', '--column-map', mapping, '--archive', tmp_path / 'archive', *extra))
    assert result['batch']['state'] == 'COMPLETE' and result['batch']['last_row'] == len(rows)
    assert len(list((tmp_path / 'archive').iterdir())) == 1


def approved(folder, source, rows, **changes):
    """A complete authorisation record; the approver and the letter are invented."""
    letter = save(folder / 'letter.txt', 'Invented approval letter used only by a test')
    return manifest(source, rows, source_kind='dav', synthetic_fixture=False, source_url='https://dav.gov.vn/invented-test-export', acquisition_method='approved_file_export',
                    authorization={'status': 'APPROVED', 'approved_by': 'Invented approver', 'reference': 'TEST-1', 'rights': {'extract': True, 'transform': True, 'store': True},
                                   'valid_from': '2026-01-01', 'valid_until': '2026-12-31', 'approved_scope': 'test rows',
                                   'evidence': {'path': letter.name, 'sha256': file_hash(letter)}, **changes})


def rx_cache(folder, name, ids, tty='IN', status='Active'):
    def entry(path, response, **params):
        url = 'https://rxnav.nlm.nih.gov/REST/' + path + ('?' + urlencode(params) if params else '')
        identifier = hashlib.sha256(url.encode()).hexdigest()
        save(folder / (identifier + '.json'), {'url': url, 'request_id': identifier, 'http_status': 200, 'response': response, 'recorded_at_utc': '2026-12-01T00:00:00Z'})
    entry('rxcui.json', {'idGroup': {'rxnormId': ids}}, name=name, search=0, allsrc=0)
    if len(ids) == 1:
        entry(f'rxcui/{ids[0]}/properties.json', {'properties': {'rxcui': ids[0], 'tty': tty, 'name': name}})
        entry(f'rxcui/{ids[0]}/historystatus.json', {'rxcuiStatusHistory': {'metaData': {'status': status}, 'attributes': {'rxcui': ids[0], 'tty': tty, 'name': name}}})


def test_authorised_import_with_saved_terminology_answers(command, tmp_path):
    rows = [{k: v for k, v in r.items() if k != 'synthetic_fixture'} for r in export_rows()]
    source, db = jsonl(tmp_path / 'export.jsonl', rows), tmp_path / 'r.sqlite'
    options = lambda record, day='2026-12-27': ('--input', source, '--manifest', record, '--db', db, '--as-of', day)
    for changes in ({'status': 'PENDING'}, {'rights': {'extract': True}}, {'evidence': {'path': 'letter.txt', 'sha256': '0' * 64}}, {'approved_scope': ''}):
        with pytest.raises(ValueError):
            command('shared.dav_import', 'import', *options(approved(tmp_path, source, len(rows), **changes)))
    record = approved(tmp_path, source, len(rows))
    with pytest.raises(ValueError, match='not valid'):
        command('shared.dav_import', 'import', *options(record, '2027-06-01'))
    assert json.loads(command('shared.dav_import', 'import', *options(record)))['batch']['state'] == 'COMPLETE'
    cache = tmp_path / 'cache'
    rx_cache(cache, 'paracetamol', ['161'])
    rx_cache(cache, 'caffeine', ['1886', '1887'])
    rx_cache(cache, 'dolutegravir', ['9'], tty='BN')
    adapter = SavedRxNormCacheAdapter(cache, 'saved-2026-12')
    assert map_ingredients(db, adapter) >= 4 and map_ingredients(db, adapter) == 0
    with sqlite3.connect(db) as store:
        found = dict(store.execute('SELECT input_name,status FROM terminology_mappings'))
    assert found['Paracetamol'] == 'CANDIDATE' and found['Caffeine'] == 'AMBIGUOUS' and found['Dolutegravir'] == found['Unknown salt'] == 'UNRESOLVED'


def test_failed_import_rolls_back_and_can_be_repeated(tmp_path):
    rows = export_rows()
    source = jsonl(tmp_path / 'export.jsonl', rows)
    record, db = manifest(source, len(rows)), tmp_path / 'r.sqlite'
    with pytest.raises(RuntimeError):
        import_export(source, record, db, chunk_size=2, fail_at_row=4, as_of='2026-12-27')
    batch = report(db)['sources'][0]
    assert batch['batch']['state'] == 'FAILED' and batch['input_rows_committed'] == batch['batch']['last_row'] == 2
    import_export(source, record, db, chunk_size=2, as_of='2026-12-27')
    assert report(db)['sources'][0]['input_rows_committed'] == len(rows)


# --- module2_medications: build, lookup, pipeline, audit, crosswalk, preprocess -----------------------------------

@pytest.fixture(scope='module')
def ddinter(tmp_path_factory):
    return write_collection(tmp_path_factory.mktemp('ddinter'))


def observed(row, ordinal, **changes):
    """One observation with the capture metadata that the audit recomputes."""
    fields = {k: v for k, v in row.items() if k not in ('synthetic_fixture', 'event_type', 'verification_status')}
    cells = [str(v) for v in fields.values()]
    source = {'source_url': 'https://dichvucong.dav.gov.vn/congbothuoc/index', 'captured_at': '2026-12-01T00:00:00Z', 'page': 1, 'ordinal': ordinal,
              'raw_page_filename': 'page_00001.json', 'row_sha256': digest({'fields': fields, 'cells': cells, 'verification_status': 'REVIEW_REQUIRED'})}
    return {**fields, 'verification_status': 'REVIEW_REQUIRED', '_source_cells': cells, '_source': {**source, **changes}}


def observations(path):
    rows = [observed({**r, 'valid_until': ['31/12/2020', '31/12/2030', ''][i % 3]}, i + 1) for i, r in enumerate(synthetic_rows())]
    rows += [rows[0], observed(synthetic_rows()[1], 20, row_sha256='0' * 64), observed(synthetic_rows()[2], 21, source_url='http://elsewhere'),
             {**rows[0], 'registration_number': '?'}]
    return save(path, ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows) + 'not json\n{"brand_name": 5}\n')


def test_audit_and_crosswalk_commands(command, tmp_path, ddinter):
    raw, scope = observations(tmp_path / 'records.jsonl'), ('--ddinter-scope', 'official-all', '--ddinter-index', ddinter / 'official.sqlite')
    command('module2_medications', *scope, 'audit', '--input', raw, '--output', tmp_path / 'audit.json', '--review-queue', tmp_path / 'queue.jsonl', '--as-of', '2026-12-27')
    audit = load(tmp_path / 'audit.json')
    assert audit['counts']['invalid_source_observations'] == 2 and audit['counts']['exact_duplicate_observations'] == 1
    assert audit['counts']['source_row_hash_mismatches'] == 2 and audit['counts']['invalid_source_metadata'] == 1 and audit['counts']['unreadable_registration_cells'] == 1
    assert audit['source']['raw_unchanged'] and audit['real_product_identification_accuracy'] is None
    assert len((tmp_path / 'queue.jsonl').read_text(encoding='utf-8').splitlines()) == audit['counts']['physical_lines']
    command('module2_medications', *scope, 'crosswalk', '--output', tmp_path / 'crosswalk.json')
    assert any('Paracetamol' in e['verified_synonyms'] for e in load(tmp_path / 'crosswalk.json')['entries'])
    with pytest.raises(ValueError, match='fresh output path'):
        command('module2_medications', *scope, 'crosswalk', '--output', tmp_path / 'crosswalk.json')


def test_build_lookup_and_pipeline_commands(command, tmp_path, ddinter):
    source = jsonl(tmp_path / 'rows.jsonl', synthetic_rows())
    db, scope = tmp_path / 'reference.sqlite', ('--ddinter-scope', 'official-all', '--ddinter-index', ddinter / 'official.sqlite')
    command('module2_medications', 'build', '--input', source, '--manifest', manifest(source, len(synthetic_rows())), '--db', db, '--as-of', '2026-12-27')
    def ask(name, value, output):
        command('module2_medications', *scope, name, '--db', db, '--input', save(tmp_path / 'in.json', value), '--output', tmp_path / output, '--allow-synthetic')
        return load(tmp_path / output)
    ready = {'transcription_status': 'USER_CONFIRMED_TRANSCRIPTION', 'synthetic_fixture': True}
    assert ask('lookup', {'brand_name': 'Fixture Para', **ready}, 'a.json')['identification_status'] == 'REVIEW_REQUIRED'                    # two strengths
    one = ask('lookup', {'brand_name': 'Fixture Para', 'strength': '500 mg', **ready}, 'b.json')
    assert one['verified_ddinter_ids'] == ['DDInter14'] and one['interaction_assessment'] == 'NOT_PERFORMED'
    assert ask('lookup', {'brand_name': 'Fixture Nothing', **ready}, 'c.json')['mapping_status'] == 'UNRESOLVED'
    assert ask('lookup', {'brand_name': 'Fixture Para', 'strength': '500 mg', 'uncertain_fields': ['strength'], **ready}, 'd.json')['ready_for_identifier_handoff'] is False
    pair = ask('pipeline', {'medications': [{'brand_name': 'Fixture Dolutegravir', **ready}, {'brand_name': 'Fixture Antacid', **ready}, {'brand_name': 'Fixture Unknown', **ready}]}, 'e.json')
    assert [m['mapping_status'] for m in pair['module2']] == ['VERIFIED', 'VERIFIED', 'REVIEW_REQUIRED']
    assert pair['module3']['safe_to_take'] is None and pair['requires_hcp_review'] and pair['network_requests'] == 0


SCOPES = {1: 'diabetes_DDI_research', 2: 'cardiovascular_DDI_research', 3: 'common_medications_DDI_research'}


def supplement(folder, batch, products, inherited=()):
    """One research supplement: every product has its own reviewed file with hashed evidence."""
    root = folder / f'batch{batch}'
    proof = save(root / 'evidence/source.txt', f'Invented evidence of batch {batch}')
    basis = [{'path': str(proof), 'sha256': file_hash(proof), 'locator': 'line 1', 'source_url': 'https://example.com/invented'}]
    shards = [dict(s) for s in inherited]
    for number, product in enumerate(products, 1):
        code = f'TEST-{batch}-{number}'
        path = save(root / f'shards/{code}.json', {'schema_version': 'module2.curated_product_facts.v1',
            'use_assessment': {'decision': 'LOCAL_FACTS_ONLY', 'source_basis': basis},
            'products': [{'product': {'source_product_code': code, 'registration_number': None, 'manufacturer': 'Synthetic Test Manufacturer', 'route': 'oral', 'dosage_form': 'tablet', **product},
                          'fact_review': {'status': 'SOURCE_SUPPORTED', 'reviewer': 'synthetic reviewer', 'reviewed_at': '2026-12-01'}, 'source_evidence': basis}]})
        shards.append({'path': f'shards/{code}.json', 'source_product_code': code, 'file': path})
    save(root / 'supplement.json', {'schema_version': 'module2.research_supplement.v1', 'batch': batch, 'scope': SCOPES[batch],
         'shards': [{'path': s['path'], 'source_product_code': s['source_product_code']} for s in shards]})
    save(root / 'reviewed_equivalences.json', [{'status': 'VERIFIED', 'source_name': 'metformin hydrochloride', 'ddinter_id': 'DDInter1164', 'reviewer': 'synthetic reviewer',
                                                'reviewed_at': '2026-12-01', 'evidence': basis}])
    return root / 'supplement.json', [{**s, 'path': f'../batch{batch}/' + s['path'] if not s['path'].startswith('..') else s['path']} for s in shards]


def item(name, strength):
    return {'name': name, 'strength': strength}


REAL_INDEX = PROJECT_ROOT / 'data/DDInter/official.sqlite'


@pytest.mark.skipif(not REAL_INDEX.is_file(), reason='the DDInter index is not installed')
def test_research_reference_is_built_and_searched(command, tmp_path, ddinter):
    folder = tmp_path / 'data/reference/research_supplements'
    _, first = supplement(folder, 1, [{'brand_name': 'Testformin', 'ingredients': 'metformin hydrochloride', 'strength': '500 mg'},
                                      {'brand_name': 'Testformin', 'ingredients': 'metformin hydrochloride', 'strength': '850 mg'}])
    _, second = supplement(folder, 2, [{'brand_name': 'Testpirin', 'ingredients': 'Aspirin', 'strength': '81 mg'}])
    third, _ = supplement(folder, 3, [{'brand_name': 'Testamol', 'ingredients': 'Paracetamol', 'strength': '500 mg'},
                                      {'brand_name': 'Testmystery', 'ingredients': 'Invented substance', 'strength': '5 mg'}], first + second)
    observations(tmp_path / 'data/raw/dav/records.jsonl')
    index = ('--ddinter-index', REAL_INDEX)              # synthetic terminology is refused for products not marked synthetic
    build = ('module2_medications', '--project', tmp_path, *index, 'preprocess')
    assert 'presentations: 5' in command(*build)
    assert 'presentations: 5' in command(*build)                                                       # unchanged sources, same result
    config = tmp_path / 'data/processed/medication_reference/unified.runtime.config.json'
    summary = load(config.parent / 'metadata.json')
    assert summary['complete_mappings'] == 4 and list(summary['unresolved_names']) == ['invented substance'] and summary['clinical_accuracy_validated'] is False
    counter = iter(range(100))
    def ask(value, name='lookup', source=('--reference', 'unified')):
        output = tmp_path / f'out/{next(counter)}.json'
        command('module2_medications', '--project', tmp_path, *(('--ddinter-scope', 'official-all') if source[0] != '--reference' else ()), *index, name, *source,
                '--input', save(tmp_path / 'in.json', value), '--output', output)
        return load(output)
    ready = {'transcription_status': 'USER_CONFIRMED_TRANSCRIPTION'}
    assert ask({'brand_name': 'Testformin', 'strength': '500mg', **ready})['verified_ddinter_ids'] == ['DDInter1164']
    assert ask({'brand_name': 'Testformin', **ready})['identification_status'] == 'REVIEW_REQUIRED'
    assert ask({'source_product_code': 'TEST-2-1', **ready})['identification_status'] == 'VERIFIED'
    assert ask({'generic_name': 'paracetamol', **ready})['identified_candidate']['product']['brand_name'] == 'Testamol'
    assert ask({'brand_name': 'Testamol', 'synthetic_fixture': True})['issues'][0] == 'SYNTHETIC_INPUT_BLOCKED'
    assert ask({'registration_number': '??'})['identification_status'] == 'UNRESOLVED' and ask({})['identification_status'] == 'UNRESOLVED'
    assert ask({'brand_name': 'Testamol', 'source_product_code': 'TEST-3-1', **ready}, source=('--research-supplement', third))['identification_status'] == 'VERIFIED'
    assert ask({'brand_name': 'Testnothing', **ready}, source=('--research-supplement', third))['identification_status'] == 'UNRESOLVED'
    both = ask({'medications': [{'brand_name': 'Testamol', **ready}, {'brand_name': 'Testpirin', **ready}]}, 'pipeline')
    assert [m['mapping_status'] for m in both['module2']] == ['VERIFIED', 'VERIFIED'] and both['module3']['safe_to_take'] is None and len(both['module3']['checked_ingredient_pairs']) == 1
    with sqlite3.connect(config.parent / 'unified.sqlite') as store:
        store.execute("UPDATE u_metadata SET value_json='{}' WHERE key='summary'")
    store.close()
    with pytest.raises(ValueError, match='hash mismatch'):
        ask({'brand_name': 'Testamol', **ready})


# --- registration capture, DDInter index, saved results ---------------------------------------------------------

def test_registration_capture_command(command, tmp_path):
    cells = ['MYPARA 500', 'Paracetamol 500mg', 'Viên nén', 'Công ty Thử Nghiệm', '893100000123 (Hiệu lực) (SĐK cũ: VD-12345-10)', '31/12/2028', 'Hộp 10 vỉ<br>x 10 viên']
    heads = ['Tên thuốc', 'Hoạt chất chính - Hàm lượng', 'Dạng bào chế', 'Cơ sở sản xuất', 'Số đăng ký', 'Ngày hết hiệu lực', 'Quy cách đóng gói']
    html = '<table><thead><tr>' + ''.join(f'<th>{h}</th>' for h in heads) + '</tr></thead><tbody><tr data-uid="r1">' + ''.join(f'<td>{c}</td>' for c in cells) + '</tr></tbody></table><script>x()</script>'
    prior = save(tmp_path / 'prior.json', {'records': [{'id': 'mypara', 'review_method': 'synthetic', 'medication_name': 'MYPARA 500', 'ingredients': ['Paracetamol'], 'strengths': ['500 mg'],
        'dosage_form': 'Viên nang', 'manufacturer': 'Công ty Thử Nghiệm', 'registration_numbers': ['893100000123', 'VD-12345-10']}]})
    page = save(tmp_path / 'capture.html', html)
    shown = json.loads(command('module2_medications.registration_parser', '--input', page, '--output', tmp_path / 'o/record.json', '--compare-pdf', prior))
    record = load(tmp_path / 'o/record.json')
    assert shown['status'] == 'REVIEW_REQUIRED' and record['active_ingredients'] == ['Paracetamol'] and record['previous_registration_number'] == 'VD-12345-10'
    assert record['pdf_comparison']['field_outcomes']['dosage_form'] == 'discrepancy_review_required' and record['pdf_comparison']['strict_agreements'] == 5
    with pytest.raises(SystemExit):
        command('module2_medications.registration_parser', '--input', page, '--output', tmp_path / 'o/record.json')
    for text in ('<p>no table</p>', html + html, html.replace('<td>', '<td colspan="2">', 1), '<table><tr><td><table></table></td></tr></table>'):
        with pytest.raises(ValueError):
            command('module2_medications.registration_parser', '--input', save(tmp_path / 'bad.html', text), '--output', tmp_path / 'never.json')


def test_ddinter_index_commands(command, tmp_path, ddinter):
    (tmp_path / 'copy').mkdir()
    for path in ddinter.iterdir():
        if path.name != 'official.sqlite':
            (tmp_path / 'copy' / path.name).write_bytes(path.read_bytes())
    built = json.loads(command('module3_interactions.official_ddinter', 'build', '--collection', tmp_path / 'copy', '--output', tmp_path / 'copy/index.sqlite',
                               '--synonyms', tmp_path / 'copy/official_synonyms.json'))
    assert built['synthetic_fixture'] is True
    found = command('module3_interactions.official_ddinter', 'lookup', '--index', tmp_path / 'copy/index.sqlite', 'DDInter58', 'DDInter582')
    assert 'Major' in found
    assert 'Major' not in command('module3_interactions.official_ddinter', 'lookup', '--index', tmp_path / 'copy/index.sqlite', 'DDInter14', 'DDInter582')
    broken = tmp_path / 'copy/ddinter_downloads_code_A.csv'
    broken.write_bytes(broken.read_bytes() + b'\n')
    with pytest.raises(ValueError):
        command('module3_interactions.official_ddinter', 'build', '--collection', tmp_path / 'copy', '--output', tmp_path / 'copy/second.sqlite', '--synonyms', tmp_path / 'copy/official_synonyms.json')


def test_saved_result_viewer_command(command, tmp_path):
    from tests.unit.module3.test_format_results import inputs
    def run(name, overall, *modules):
        case = {'id': 'C1', 'e2e': overall, **{f'module{n}': m['status'] for n, m in enumerate(modules, 1)}}
        save(tmp_path / name / 'results.json', {'overall': overall, 'cases': [case], 'execution_seconds': 1})
        for n, m in enumerate(modules, 1):
            save(tmp_path / name / f'C1_module{n}.json', m)
        save(tmp_path / name / 'C1_confirmation.json', {'simulated': True})
    run('good', 'PASS', *inputs())
    run('failed', 'FAIL', {'status': 'FAIL', 'reason': 'OCR stopped', 'actual_output': None}, {'status': 'BLOCKED'}, {'status': 'BLOCKED'})
    text = command('module3_interactions.format_results', '--runs', tmp_path, '--color', 'always')
    assert 'saved run: good' in text and 'MAJOR' in text and 'NOT DETERMINED' in text
    assert 'OCR stopped' in command('module3_interactions.format_results', '--run', tmp_path / 'failed', '--color', 'never')
    with pytest.raises(SystemExit):
        command('module3_interactions.format_results', '--run', tmp_path / 'absent')


def test_ddinter_supplement_is_reproducible(command):
    value = json.loads(command('shared.db.ddinter_supplement', '--verify'))
    assert value['supplement_rows'] > 0 and value['quarantine']['not_activated'] >= 0
