"""Saving which product a confirmed medicine is: only an exact, complete match is selected (UC-02, UC-03)."""
from uuid import uuid4

import pytest

from shared.db.identification_adapter import CoreMedicationReference, run_identification

BUILD = 'build-1'


def product(**changes):
    row = {'id': uuid4(), 'source_medication_id': 'M-1', 'source_locator': {'row': 1}, 'dosage_form': 'Viên nén',
           'route': 'Uống', 'manufacturer': 'Synthetic',
           'product_details': {'source_identity_definition': {'strength': '500 mg'}, 'registration_token': 'VD-1'}}
    return row | changes


class Repository:
    """The reads and the one write of the adapter, on rows given by the test."""
    def __init__(self, products=(), *, fields=None, confirmed=True, published=True, selected_build=BUILD):
        self.products, self.published, self.selected_build = list(products), published, selected_build
        self.entry = {'confirmed_at': 'now' if confirmed else None, 'medication_fields': fields or {'name_raw': 'Thuốc A'}}
        self.saved = None

    def _one(self, query, params=()):
        if 'msa.published' in query:
            return {'ok': self.published}
        return {'dataset_build': self.selected_build} if self.selected_build else None

    def _all(self, query, params=()):
        assert params[0] == BUILD, 'only the pinned build is read'
        return self.products

    def _owned(self, table, entry_id):
        return self.entry

    def record_match(self, entry_id, status, **values):
        self.saved = values | {'status': status}
        return self.saved


def identify(repo, **options):
    return run_identification(repo, uuid4(), **({'dataset_build': BUILD} | options))[0]


def test_an_unpublished_build_is_refused():
    with pytest.raises(ValueError, match='not published'):
        CoreMedicationReference(Repository(published=False), BUILD)


def test_a_missing_name_has_no_candidate():
    result = CoreMedicationReference(Repository([product()]), BUILD).lookup({'strength_raw': '500 mg'})
    assert result['candidates'] == [] and not result['complete_identity'] and result['limitations']


def test_one_complete_match_is_selected_whatever_the_case_and_spacing():
    row = product()
    saved = identify(Repository([row], fields={'name_raw': 'Thuốc A', 'strength_raw': '500MG', 'dosage_form_raw': 'viên  nén'}))
    assert (saved['status'], saved['product'], saved['reference_build']) == ('SELECTED', row['id'], BUILD)
    assert saved['evidence']['candidate_evidence'][0]['source_medication_id'] == 'M-1'


def test_another_strength_is_not_a_candidate():
    saved = identify(Repository([product()], fields={'name_raw': 'Thuốc A', 'strength_raw': '250 mg'}))
    assert (saved['status'], saved['product'], saved['candidates']) == ('NO_MATCH', None, [])


@pytest.mark.parametrize('products,fields', [
    ([product(), product()], {'name_raw': 'Thuốc A'}),  # two products with this name
    ([product(manufacturer=None)], {'name_raw': 'Thuốc A', 'manufacturer': 'Synthetic'}),  # the source does not say
    ([product()], {'name_raw': 'Thuốc A', 'uncertain_fields': ['strength_raw']}),  # the patient is not sure
])
def test_an_uncertain_match_is_never_selected(products, fields):
    saved = identify(Repository(products, fields=fields))
    assert saved['status'] == 'AMBIGUOUS' and saved['product'] is None
    assert saved['candidates'] == [row['id'] for row in products]


def test_unconfirmed_input_is_refused_and_saves_nothing():
    repo = Repository([product()], confirmed=False)
    with pytest.raises(ValueError, match='owner-confirmed'):
        identify(repo)
    assert repo.saved is None


@pytest.mark.parametrize('options,reason', [({'dataset_build': None}, 'dataset_build'), ({}, 'not published')])
def test_a_failed_lookup_is_saved_as_failed(options, reason):
    saved = identify(Repository(published=False), **options)
    assert saved['status'] == 'FAILED' and saved['product'] is None
    assert reason in saved['evidence']['outcome_reason']


class External:
    def __init__(self, status, *handles):
        self.result = {'identification_status': status, 'candidates': [{'candidate_key': handle} for handle in handles]}

    def lookup(self, fields):
        return self.result


def test_an_external_match_needs_a_verified_crosswalk_to_one_product():
    core = uuid4()
    crosswalk = {'a': core, 'same product': core, 'b': uuid4()}

    def saved(status, *handles):
        return identify(Repository(selected_build='build-of-product'), reference=External(status, *handles),
                        accepted_source_crosswalk=crosswalk)
    selected = saved('VERIFIED', 'a', 'same product')
    assert (selected['status'], selected['product'], selected['reference_build']) == ('SELECTED', core, 'build-of-product')
    assert saved('VERIFIED', 'a', 'b')['status'] == 'AMBIGUOUS'
    assert saved('PARTIAL', 'a')['status'] == 'AMBIGUOUS'
    assert saved('VERIFIED')['status'] == 'NO_MATCH'
    unknown = saved('VERIFIED', 'a', 'unknown')
    assert unknown['status'] == 'AMBIGUOUS' and unknown['evidence']['limitations']
