"""G8.6C: the approved DDInter supplement is exact, traceable, never ambiguous, and beside the original mappings."""
from collections import Counter
import csv
import json
from pathlib import Path
import shutil

import pytest

from shared.db import ddinter_supplement as supplement
from shared.db import importer

DATA = supplement.DATASETS
PREVIOUS = '463cd6c56dc5476fcabf5ad13405a909f3d0254a0043c3d5509140fb92ba1ab9'
pytestmark = pytest.mark.skipif(not (DATA / supplement.APPROVAL).is_file(), reason='Approved datasets absent')


@pytest.fixture(scope='module')
def rows():
    csv.field_size_limit(10 ** 9)
    return supplement.load()[0]


@pytest.fixture
def copy(tmp_path):
    for name in (supplement.SOURCE, supplement.REVIEW, supplement.SUPPLEMENT, supplement.QUARANTINE, supplement.APPROVAL):
        shutil.copyfile(DATA / name, tmp_path / name)
    return tmp_path


def test_every_row_repeats_an_approved_name_and_adds_one_target(rows):
    review = {r['candidate_id']: r for r in supplement.read_csv(DATA / supplement.REVIEW)}
    components = {r['id']: r for r in supplement.read_csv(DATA / 'medication_ingredients.csv')}
    original = supplement.read_csv(DATA / supplement.SOURCE)
    assert len(review) == 661 and len(rows) == 3354 and len(original) == 5675
    assert max(Counter(r['component_id'] for r in rows + original).values()) == 1
    for row in rows:
        [evidence] = json.loads(row['retrieval_evidence'])
        candidate, component = review[evidence['review']['candidate_id']], components[row['component_id']]
        assert supplement.name_key(candidate['catalog_name']) == supplement.name_key(component['original_name_candidate'])
        assert (row['candidate_target_identifier'], row['source_name']) == (candidate['ddinter_id'], candidate['ddinter_name'])
        assert row['accepted_target_id'] == row['candidate_target_identifier'] and row['status'] == supplement.STATUS


def test_approval_is_owner_confirmed_and_names_no_reviewer():
    record = json.loads((DATA / supplement.APPROVAL).read_text(encoding='utf-8'))
    assert record['approval_status'] == 'APPROVED_OWNER_CONFIRMED_EXPERT_REVIEW'
    assert (record['reviewer_identity'], record['review_date'], record['signed_evidence']) == ('NOT_PROVIDED',) * 3
    assert record['files'][supplement.SOURCE]['records'] == 5675


def test_a_changed_file_or_invented_reviewer_is_refused(copy):
    supplement.load(copy)
    record = json.loads((copy / supplement.APPROVAL).read_text(encoding='utf-8'))
    (copy / supplement.APPROVAL).write_text(json.dumps({**record, 'reviewer_identity': 'Dr. X'}), encoding='utf-8')
    with pytest.raises(ValueError, match='fabricated'):
        supplement.load(copy)
    (copy / supplement.APPROVAL).write_text(json.dumps(record), encoding='utf-8')
    path = copy / supplement.SUPPLEMENT
    path.write_bytes(path.read_bytes().replace(b'DDInter1033', b'DDInter1034', 1))
    with pytest.raises(ValueError, match='differs from its approval'):
        supplement.load(copy)


def test_quarantined_rows_are_not_active_and_doubtful_active_rows_are_listed(rows):
    held = supplement.read_csv(DATA / supplement.QUARANTINE)
    assert Counter(r['state'] for r in held) == {'QUARANTINED': 5, 'ACTIVE_FLAGGED': 88}
    active = {r['component_id'] for r in rows}
    assert not active & {r['component_id'] for r in held}
    assert all(r['reason'] for r in held)


def candidate(name, target='DDInter1', label='Alpha', rule='gấp chính tả', components=1):
    return {'catalog_name': name, 'ddinter_id': target, 'ddinter_name': label, 'rule': rule,
            'components': components, 'products': components}


ENTRY = {'DDInter1': ('Alpha',), 'DDInter2': ('Potassium chloride',), 'DDInter3': ('Magnesium oxide',)}
ONE = [{'id': 'c', 'medication_id': 'm'}]


@pytest.mark.parametrize('case, reason', [
    (candidate('Alpha', 'DDInter9'), 'TARGET_NOT_IN_LOCAL_SOURCE'), (candidate('Alpha', label='Beta'), 'TARGET_NOT_IN_LOCAL_SOURCE'),
    (candidate('Alpha', components=2), 'CATALOG_CHANGED_SINCE_REVIEW'),
    (candidate('Natri clorid', 'DDInter2', 'Potassium chloride'), 'CATION_DIFFERS'),
    (candidate('Kẽm oxid', 'DDInter3', 'Magnesium oxide'), 'CATION_DIFFERS'),
    (candidate('Alpha; Beta'), 'SEVERAL_INGREDIENTS_IN_ONE_NAME')])
def test_technical_inconsistencies_are_quarantined(case, reason):
    assert supplement.candidate_problem(case, ENTRY, ONE, {})[0] == reason


def test_consistent_names_pass_and_a_second_target_does_not():
    assert supplement.candidate_problem(candidate('Kali clorid', 'DDInter2', 'Potassium chloride', 'dịch tên cation'), ENTRY, ONE, {}) is None
    assert supplement.candidate_problem(candidate('Alpha (dưới dạng alpha natri)'), ENTRY, ONE, {}) is None
    assert supplement.candidate_problem(candidate('Alpha natri', rule='bỏ tên muối/hydrat'), ENTRY, ONE, {}) is None
    assert supplement.candidate_problem(candidate('Alpha'), ENTRY, ONE, {'alpha': 'DDInter2'})[0] == 'ONE_NAME_WITH_SEVERAL_TARGETS'
    assert supplement.cations('Kem bôi (1g kem)') == set() and supplement.cations('Kẽm gluconat') == {'zinc'}


@pytest.mark.parametrize('name, form, reason', [
    ('Gentamicin', 'Kem bôi ngoài da', 'DDINTER_HAS_AN_ENTRY_FOR_THIS_ROUTE'), ('Gentamicin', 'Dung dịch tiêm', None),
    ('Benzocaine (topical)', 'Viên ngậm', 'TARGET_ROUTE_DIFFERS_FROM_PRODUCT'), ('Benzocaine (topical)', 'Gel bôi da', None)])
def test_routes_that_ddinter_separates_are_checked(name, form, reason):
    routes = supplement.siblings({'1': 'Gentamicin', '2': 'Gentamicin (topical)', '3': 'Benzocaine (topical)'})
    problem = supplement.route_problem('1' if name == 'Gentamicin' else '3', name, form, routes)
    assert (problem and problem[0]) == reason


@pytest.mark.skipif(not supplement.DDINTER.is_dir(), reason='DDInter source files are not distributed')
def test_the_files_are_reproducible_from_the_review_and_the_ddinter_files():
    for name, data in supplement.generate().items():
        assert (DATA / name).read_bytes() == data, name


def test_the_previous_build_keeps_its_identity_and_the_new_one_is_pinned():
    from module1_intake.nlp.qa_pipeline.catalog import DEFAULT_BUILD
    previous, _, old = importer.build_manifest(DATA, supplement=False)
    current, raw, new = importer.build_manifest(DATA)
    assert previous == PREVIOUS and current == DEFAULT_BUILD != previous
    assert {n for n in old if old[n] != new[n]} == {'ddinter_mappings'}
    manifest = json.loads(raw)
    assert manifest['files']['ddinter_mappings']['records'] == 9029
    assert manifest['mapping_approval']['reviewer_identity'] == 'NOT_PROVIDED'
    assert importer.file_hashes(DATA, PREVIOUS) == old and importer.file_hashes(DATA, DEFAULT_BUILD) == new
    sources, hashes = importer.read_sources(DATA)
    assert hashes == new and len(sources['ddinter_mappings']) == 9029
