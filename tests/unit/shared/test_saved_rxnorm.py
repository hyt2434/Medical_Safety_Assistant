"""Saved RxNorm answers and bounded DDInter identities: exact matches only, every doubt stays visible."""
import hashlib
import json
from urllib.parse import urlencode

import pytest

from shared.dav_import.saved_rxnorm import (BASE, DDInterIndex, SavedRxNorm, entries_from_csv_sample,
                                            normalize_medication, strength)

CSV = 'https://ddinter2.scbdd.com/static/media/download/ddinter_downloads_code_A.csv'


def save(folder, path, response, **changes):
    params = changes.pop('params', None)
    url = BASE + path + ('?' + urlencode(params) if params else '')
    digest = hashlib.sha256(url.encode()).hexdigest()
    record = {'url': url, 'request_id': digest, 'http_status': 200, 'response': response, 'recorded_at_utc': '2026-01-01', **changes}
    (folder / f'{digest}.json').write_text(json.dumps(record), encoding='utf-8')
    return folder / f'{digest}.json'


def ids(folder, name, value, **changes):
    response = changes.pop('response', {'idGroup': {'rxnormId': value}})
    return save(folder, 'rxcui.json', response, params={'name': name, 'search': 0, 'allsrc': 0}, **changes)


def concept(folder, rxcui, name, *, tty='IN', status='Active', history_name=None):
    save(folder, f'rxcui/{rxcui}/properties.json', {'properties': {'rxcui': rxcui, 'name': name, 'tty': tty}})
    save(folder, f'rxcui/{rxcui}/historystatus.json', {'rxcuiStatusHistory': {
        'attributes': {'rxcui': rxcui, 'name': history_name or name, 'tty': tty}, 'metaData': {'status': status}}})


def drug(number, name, **extra):
    return {'ddinter_id': f'DDInter{number}', 'name': name, 'synthetic': True, **extra}


@pytest.mark.parametrize('value,expected', [
    ('500 mg', ('500', 'mg')), ('0,5 G', ('0.5', 'g')), ('10mcg', ('10', 'mcg')),
    ('0 mg', None), ('500', None), ('5 mg/ml', None), (None, None)])
def test_strength_reads_one_positive_amount_with_a_unit(value, expected):
    parsed = strength(value)
    assert (parsed and (parsed['amount'], parsed['unit'])) == expected


def test_exact_active_ingredient_is_verified(tmp_path):
    ids(tmp_path, 'paracetamol', ['161'])
    concept(tmp_path, '161', 'acetaminophen')
    result = SavedRxNorm(tmp_path).resolve('  PARACETAMOL ')
    assert (result['status'], result['rxcui'], result['international_name']) == ('VERIFIED', '161', 'acetaminophen')
    assert len(result['evidence']) == 3 and all(len(e['sha256']) == 64 for e in result['evidence'])


@pytest.mark.parametrize('options', [{'status': 'Retired'}, {'tty': 'SBD'}, {'history_name': 'another'}])
def test_inconsistent_concept_needs_review(tmp_path, options):
    ids(tmp_path, 'x', ['1'])
    concept(tmp_path, '1', 'x', **options)
    result = SavedRxNorm(tmp_path).resolve('x')
    assert result['status'] == 'REVIEW_REQUIRED' and result['rxcui'] is None


@pytest.mark.parametrize('found,status', [([], 'UNRESOLVED'), (['1', '2'], 'AMBIGUOUS'), (['1', '1'], 'REVIEW_REQUIRED'),
                                          (['a'], 'REVIEW_REQUIRED'), ('1', 'REVIEW_REQUIRED')])
def test_unclear_identifier_lists_are_not_resolved(tmp_path, found, status):
    ids(tmp_path, 'x', found)  # No saved properties, so even one identifier is not enough.
    result = SavedRxNorm(tmp_path).resolve('x')
    assert result['status'] == status and result['rxcui'] is None


@pytest.mark.parametrize('changes,error', [
    ({'http_status': 500}, 'SAVED_REQUEST_FAILED'), ({'url': 'https://other'}, 'CACHE_IDENTITY_MISMATCH'), ({'response': []}, 'INVALID_RESPONSE')])
def test_bad_saved_answers_are_refused(tmp_path, changes, error):
    ids(tmp_path, 'x', ['1'], **changes)
    assert SavedRxNorm(tmp_path).resolve('x')['issues'] == [error]


def test_missing_or_damaged_files_are_reported(tmp_path):
    saved = SavedRxNorm(tmp_path)
    assert saved.resolve('x')['issues'] == ['CACHE_MISS']
    path = ids(tmp_path, 'x', ['1'])
    path.write_text('{', encoding='utf-8')
    assert saved.resolve('x')['issues'] == ['INVALID_CACHE_JSON']
    path.write_text('[]', encoding='utf-8')
    assert saved.resolve('x')['issues'] == ['INVALID_CACHE_RECORD']


def test_enrichment_with_an_unexpected_shape_needs_review(tmp_path):
    ids(tmp_path, 'x', ['1'])
    concept(tmp_path, '1', 'x')
    saved = SavedRxNorm(tmp_path)
    for path, response in [('rxcui/1/properties.json', {'properties': ['x']}),
                           ('rxcui/1/historystatus.json', {'rxcuiStatusHistory': {'attributes': ['x']}}),
                           ('rxcui/1/historystatus.json', {'rxcuiStatusHistory': {'metaData': ['x']}})]:
        concept(tmp_path, '1', 'x')
        save(tmp_path, path, response)
        assert saved.resolve('x')['issues'] == ['INVALID_ENRICHMENT_SHAPE']


def test_ddinter_match_is_exact_and_ambiguity_is_kept():
    index = DDInterIndex([drug(1, 'Aspirin', synonyms=[{'name': 'ASA', 'verification': 'explicit_official_record_synonym', 'source_url': None},
                                                      {'name': 'Guess', 'verification': 'unreviewed'}]),
                          drug(2, 'Shared'), drug(3, 'shared')], allow_synthetic=True)
    assert index.match('aspirin')['status'] == 'EXACT'
    assert index.match('asa')['status'] == 'VERIFIED_SYNONYM'
    assert index.match('guess')['status'] == 'UNMATCHED'
    assert index.match('SHARED')['candidates'] == ['DDInter2', 'DDInter3']
    missing = DDInterIndex(None).match('aspirin')
    assert missing['status'] == 'DATA_UNAVAILABLE' and missing['absence_of_mapping_means_no_interactions'] is False


def test_ddinter_records_need_official_evidence():
    with pytest.raises(ValueError, match='namespace'):
        DDInterIndex([{'ddinter_id': '161', 'name': 'x'}])
    with pytest.raises(ValueError, match='Synthetic'):
        DDInterIndex([drug(1, 'x')])
    with pytest.raises(ValueError, match='Conflicting'):
        DDInterIndex([drug(1, 'x'), drug(1, 'y')], allow_synthetic=True)
    with pytest.raises(ValueError, match='official source URL'):
        DDInterIndex([{'ddinter_id': 'DDInter1', 'name': 'x', 'source_url': 'https://example.org'}])
    with pytest.raises(ValueError, match='name/ID evidence'):
        DDInterIndex([{'ddinter_id': 'DDInter1', 'name': 'x', 'source_url': 'https://ddinter2.scbdd.com/server/drug-detail/DDInter1/'}])


def sample(rows):
    headers = ['DDInterID_A', 'Drug_A', 'DDInterID_B', 'Drug_B', 'Level']
    rows = [dict(zip(headers, r)) for r in rows]
    return {'exact_headers': headers, 'rows': rows, 'rows_inspected': len(rows), 'sha256': 'a' * 64}, {'sha256': 'A' * 64, 'source_url': CSV}


def test_csv_sample_gives_one_entry_per_drug_that_the_index_accepts():
    entries = entries_from_csv_sample(*sample([('DDInter1', 'A', 'DDInter2', 'B', 'Major'), ('DDInter1', 'A', 'DDInter3', 'C', 'Minor')]))
    assert [e['ddinter_id'] for e in entries] == ['DDInter1', 'DDInter2', 'DDInter3']
    assert entries[0]['additional_csv_record_evidence'] == [{'csv_record_1_based': 2, 'endpoint': 'A'}]
    assert DDInterIndex(entries).match('b')['ddinter_id'] == 'DDInter2'


@pytest.mark.parametrize('change,message', [
    (lambda i, m: i.update(exact_headers=[]), 'schema'), (lambda i, m: i.update(rows_inspected=9), 'at most ten'),
    (lambda i, m: m.update(sha256='b' * 64), 'hashes'), (lambda i, m: m.update(source_url='https://x'), 'approved official'),
    (lambda i, m: i['rows'][0].pop('Level'), 'Malformed'), (lambda i, m: i['rows'][0].update(Drug_A=' '), 'identifier/name'),
    (lambda i, m: i['rows'][0].update(DDInterID_B='DDInter1'), 'conflicting names')])
def test_csv_sample_with_doubtful_origin_is_refused(change, message):
    inspection, manifest = sample([('DDInter1', 'A', 'DDInter2', 'B', 'Major')])
    change(inspection, manifest)
    with pytest.raises(ValueError, match=message):
        entries_from_csv_sample(inspection, manifest)


@pytest.fixture
def sources(tmp_path):
    for number, name in enumerate(['alpha', 'beta', 'alias'], 1):
        ids(tmp_path, name, ['1' if name == 'alias' else str(number)])
    concept(tmp_path, '1', 'alpha')
    concept(tmp_path, '2', 'beta')
    return SavedRxNorm(tmp_path), DDInterIndex([drug(1, 'Alpha')], allow_synthetic=True)


def candidate(*names, **extra):
    return {'local_medication': {'name': 'Test'}, 'synthetic_fixture': True,
            'ingredients': [{'inn_name': n, 'strength': '5 mg'} for n in names], **extra}


def test_every_component_must_map_before_handoff(sources):
    complete = normalize_medication(candidate('Alpha'), *sources)
    assert complete['ready_for_identifier_handoff'] is True and complete['ddinter_drug_ids'] == ['DDInter1']
    partial = normalize_medication(candidate('Alpha', 'Beta', 'Missing'), *sources)
    assert partial['ready_for_identifier_handoff'] is False and partial['no_interactions'] is None
    assert [i['issues'] for i in partial['ingredients']] == [[], ['DDINTER_IDENTITY_UNMATCHED'], ['RXNORM_UNRESOLVED']]


def test_components_that_cannot_be_used_keep_their_reason(sources):
    assert normalize_medication({'ingredients': []}, *sources)['status'] == 'UNRESOLVED'
    bad = candidate('Alpha', 'alpha', 'Alias', '')
    bad['ingredients'] += ['text', {'inn_name': 'Beta', 'strength': 'some'}]
    found = [i['issues'] for i in normalize_medication(bad, *sources)['ingredients']]
    assert found == [[], ['DUPLICATE_COMPONENT_REQUIRES_REVIEW'], ['DUPLICATE_NORMALIZED_COMPONENT_REQUIRES_REVIEW'],
                     ['INGREDIENT_NAME_MISSING'], ['INVALID_COMPONENT_SHAPE'], ['STRENGTH_MISSING_OR_UNSUPPORTED']]


def test_synthetic_mapping_never_reaches_a_real_medicine(sources):
    result = normalize_medication(candidate('Alpha', synthetic_fixture=False), *sources)
    assert result['ingredients'][0]['issues'] == ['SYNTHETIC_MAPPING_BLOCKED_FOR_REAL_INPUT'] and result['ddinter_drug_ids'] == []
