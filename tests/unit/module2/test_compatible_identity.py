"""G8.6B: short, everyday descriptions lead to the right product for review, never to an automatic choice.

The catalog tests read the published CSV files (no database); skipped where the image does not ship them.
"""
import re

import pytest

from module1_intake.nlp.qa_pipeline.catalog import DEFAULT_BUILD
from module2_medications.compatible import (bracketed_ingredient, compatible_form, compatible_strength, fold,
                                            ingredient_names, registered_doses, same_ingredients)
from module2_medications.core import (BRAND_IS_INGREDIENT, COMPATIBLE, INGREDIENT_NAME, NAME_AND_INGREDIENT, TOO_MANY_BY_INGREDIENT,
                                      CoreMedicationReference)
from module2_medications.service import identify
from module2_medications.text import normalized_form, strength_signature
from tests.unit.test_g082_identity_status_corrections import CatalogRows, ROOT, catalog_rows

catalog = pytest.mark.skipif(not (ROOT / 'data/datasets/medications.csv').is_file(), reason='Catalog files absent')
BUILD = 'b' * 64


def row(name, strength, form, ingredients='alpha', *, identity=None, count=1, manufacturer='M'):
    identity = identity or f'{name}|{strength}|{form}|{manufacturer}'
    return {'id': identity, 'source_medication_id': identity, 'dataset_build': BUILD, 'brand_name': name, 'route': None,
            'dosage_form': form, 'manufacturer': manufacturer, 'component_count': count, 'source_locator': {},
            'product_details': {'registration_token': None,
                                'source_identity_definition': {'ingredients': ingredients, 'strength': strength}}}


class Rows(CatalogRows):
    def _one(self, sql, params=()):
        return {'ok': True} if 'published' in sql else {'ledger': '{"builds": {"%s": {}}}' % BUILD}


def reference(*rows):
    return CoreMedicationReference(Rows(list(rows)), BUILD)


def fields(name, strength=None, form=None, **extra):
    return {'name_raw': name, 'strength_raw': strength, 'dosage_form_raw': form, **extra}


def choose(ref, item, supplied):
    build = item['dataset_build']
    return ref.selecting({'dataset_build': build, 'medication_id': item['id'],
                          'source_medication_id': item['source_medication_id']}).lookup(supplied)


# -- Dosage form ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize('stated, registered', [
    ('viên', 'Viên nang cứng'), ('viên nén', 'Viên nén bao phim'), ('vien nen', 'Viên nén bao phim tan trong ruột'),
    ('viên nang', 'Viên nang cứng chứa vi hạt bao tan trong ruột'), ('viên sủi', 'Viên nén sủi bọt'),
    ('viên bao', 'Viên nén bao phim'), ('viên nang mềm', 'Nang mềm'), ('siro', 'Si rô thuốc'),
    ('kem bôi', 'Kem bôi da'), ('thuốc tiêm', 'Dung dịch tiêm'),
    ('viên nén phóng thích kéo dài', 'Viên nén bao phim giải phóng có kiểm soát')])
def test_a_less_specific_form_is_compatible(stated, registered):
    assert compatible_form(stated, registered)


@pytest.mark.parametrize('stated, registered', [
    ('viên nén', 'Viên nang cứng'), ('viên nang', 'Viên nén'), ('viên nén sủi', 'Viên nén'),
    ('viên nang mềm', 'Viên nang cứng'), ('viên nén phóng thích kéo dài', 'Viên nén bao phim'),
    ('viên nén bao phim tan trong ruột', 'Viên nén bao phim'), ('viên bao', 'Viên nén không bao'),
    ('dung dịch uống', 'Bột pha dung dịch uống'), ('dung dịch uống', 'Dung dịch tiêm'), ('viên nén', 'Siro'),
    ('viên đặt', 'Viên nén'), ('', 'Viên nén'), ('viên nén', '')])
def test_a_contradicting_or_more_specific_form_is_not(stated, registered):
    assert not compatible_form(stated, registered)


def test_closing_marks_of_a_catalog_cell_are_not_part_of_the_form():
    assert normalized_form('Viên nén.') == normalized_form('viên nén`') == normalized_form('Viên nén')


# -- Strength ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize('text, doses', [
    ('Paracetamol 500mg', [{(500, 'mg')}]),
    ('amlodipin (dưới dạng amlodipin besilat 6,94mg) 5mg', [{(5, 'mg'), (6.94, 'mg')}]),
    ('paracetamol 500mg; cafein 65mg', [{(500, 'mg')}, {(65, 'mg')}]),
    ('mỗi viên chứa: ibuprofen 0,2g', [{(200, 'mg')}]),
    ('mỗi 5ml chứa: ibuprofen 100mg', None), ('ibuprofen 100mg/5ml', None), ('nimodipin 0,3% (w/v)', None),
    ('alpha 1.000 IU', None), ('alpha (5mg', None), ('alpha', None)])
def test_registered_doses_reads_tablets_only_and_never_guesses(text, doses):
    assert registered_doses(text) == (None if doses is None else tuple(frozenset(d) for d in doses))


@pytest.mark.parametrize('stated, text, verdict', [
    ('500mg', 'paracetamol 500mg; cafein 65mg', True), ('500mg/65mg', 'paracetamol 500mg; cafein 65mg', True),
    ('0,5g', 'paracetamol 500mg', True), ('500', 'paracetamol 500mg', True),
    ('250mg', 'paracetamol 500mg', False), ('500mg/500mg', 'paracetamol 500mg; cafein 65mg', False),
    ('500mg + 65mg + 5mg', 'paracetamol 500mg; cafein 65mg', False), ('500mg', 'paracetamol 100mg/5ml', None)])
def test_compatible_strength(stated, text, verdict):
    assert compatible_strength(stated, registered_doses(text)) is verdict


def test_miligam_is_a_spelling_of_mg_and_other_units_stay_distinct():
    assert strength_signature('500 miligam') == strength_signature('500mg') != strength_signature('500 microgam')
    ref = reference(row('Alphaxon', '500mg', 'Viên nén'))
    assert ref.lookup(fields('Alphaxon', '500 miligam', 'viên nén'))['identification_status'] == 'VERIFIED'


# -- Review only, even for one candidate ---------------------------------------------------------------------
@pytest.mark.parametrize('supplied, compatible', [
    (('Alphaxon', '500mg', 'viên nén'), ['dosage_form_raw']), (('Alphaxon', '500', 'viên nén bao phim'), ['strength_raw']),
    (('Alphaxon', '500', 'viên'), ['strength_raw', 'dosage_form_raw'])])
def test_a_single_compatible_product_is_offered_and_never_selected(supplied, compatible):
    item = row('Alphaxon', '500mg', 'Viên nén bao phim')
    ref = reference(item)
    result = identify({**fields(*supplied), 'transcription_status': 'USER_CONFIRMED_TRANSCRIPTION'}, Mapped(ref))
    [candidate] = result['candidates']
    assert candidate['match_kind'] == COMPATIBLE and candidate['compatible_qualifiers'] == compatible
    assert result['identification_status'] == 'REVIEW_REQUIRED' and COMPATIBLE in result['issues']
    assert result['ready_for_identifier_handoff'] is False and candidate['establishes_identity'] is False
    # The registered form is what the user compares with the label.
    assert candidate['product']['dosage_form'] == 'Viên nén bao phim'
    chosen = choose(ref, item, fields(*supplied))
    assert chosen['identification_status'] == 'VERIFIED' and chosen['issues'] == []


class Mapped:
    """identify() with the offline rows: no component tables."""
    def __init__(self, ref):
        self.lookup = ref.lookup

    def mapped_ingredients(self, candidate):
        return [], {'status': 'PARSED', 'ingredients': [], 'issues': []}


def test_an_exact_product_is_not_chosen_silently_beside_a_compatible_one():
    ref = reference(row('Alphaxon', '500mg', 'Viên nén'), row('Alphaxon', '500mg', 'Viên nén bao phim'))
    result = ref.lookup(fields('Alphaxon', '500mg', 'viên nén'))
    assert result['identification_status'] == 'REVIEW_REQUIRED'
    assert [c['match_kind'] for c in result['candidates']] == ['EXACT', COMPATIBLE]
    # A fuller description of the coated product excludes the plain one.
    assert ref.lookup(fields('Alphaxon', '500mg', 'viên nén bao phim'))['identification_status'] == 'VERIFIED'


@pytest.mark.parametrize('supplied', [
    ('Alphaxon', '250mg', 'viên nén'), ('Alphaxon', '250', 'viên'), ('Alphaxon', '500mg', 'viên nang'),
    ('Alphaxon', '500mg', 'dung dịch tiêm'), ('Alphaxon', '500mg', 'viên nén phóng thích kéo dài')])
def test_a_contradiction_is_neither_offered_nor_settled_by_a_choice(supplied):
    item = row('Alphaxon', 'alpha (dưới dạng alpha natri 540mg) 500mg', 'Viên nén bao phim')
    ref = reference(item)
    assert ref.lookup(fields(*supplied))['candidates'] == []
    assert choose(ref, item, fields(*supplied))['candidates'] == []


def test_the_registered_text_itself_is_settled_by_the_choice_only():
    text = 'mỗi 5ml chứa alpha 100mg'
    item = row('Alphaxon', text, 'Hỗn dịch uống')
    ref = reference(item)
    assert ref.lookup(fields('Alphaxon', text, 'hỗn dịch uống'))['identification_status'] == 'REVIEW_REQUIRED'
    assert choose(ref, item, fields('Alphaxon', text, 'hỗn dịch uống'))['identification_status'] == 'VERIFIED'
    unclear = choose(ref, item, fields('Alphaxon', '20mg/ml', 'hỗn dịch uống'))
    assert unclear['identification_status'] == 'REVIEW_REQUIRED'  # Not comparable: a choice does not hide it.


def test_a_missing_strength_cell_is_read_from_the_ingredient_text():
    ref = reference(row('Alphaxon', None, 'Viên nén', 'alpha 60mg'), row('Alphaxon', '120mg', 'Viên nén'))
    assert [c['id'] for c in ref.lookup(fields('Alphaxon', '60mg', 'viên nén'))['candidates']] == ['Alphaxon|None|Viên nén|M']
    assert ref.lookup(fields('Alphaxon', '60mg', 'viên nén'))['identification_status'] == 'REVIEW_REQUIRED'
    assert ref.lookup(fields('Alphaxon', '120mg', 'viên nén'))['identification_status'] == 'VERIFIED'


def test_an_unreadable_registered_strength_is_shown_but_never_settled():
    item = row('Alphaxon 60', '67,172mg', 'Viên nén bao phim')  # 67 or 67,172 mg: not interpreted.
    ref = reference(item)
    assert ref.lookup(fields('Alphaxon 60', '7777mg', 'viên nén'))['identification_status'] == 'REVIEW_REQUIRED'
    assert choose(ref, item, fields('Alphaxon 60', '7777mg', 'viên nén'))['identification_status'] == 'REVIEW_REQUIRED'


# -- "Brand (ingredient)" and ingredient names ---------------------------------------------------------------
def test_reading_names():
    assert bracketed_ingredient('Panadol (paracetamol)') == ('Panadol', 'paracetamol')
    assert bracketed_ingredient('Panadol') is bracketed_ingredient('Panadol (500)') is None
    assert ingredient_names('Amlodipin (dưới dạng amlodipin besilat 6,94mg) 5mg; Valsartan 80mg') == ['Amlodipin', 'Valsartan']
    assert same_ingredients('amlodipine', ['Amlodipin besilat']) and not same_ingredients('warfarin', ['Paracetamol'])


@pytest.mark.parametrize('name', ['Alphaxon (paracetamol)', 'Paracetamol (Alphaxon)', 'Alphaxon (Paracetamol 500mg)'])
def test_a_brand_with_its_ingredient_is_offered_for_review(name):
    item = row('Alphaxon', '500mg', 'Viên nén', 'paracetamol')
    ref = reference(item, row('Betamil', '500mg', 'Viên nén', 'ibuprofen'))
    result = ref.lookup(fields(name, '500mg', 'viên nén'))
    assert [c['id'] for c in result['candidates']] == [item['id']] and result['issues'][0] == NAME_AND_INGREDIENT
    assert result['identification_status'] == 'REVIEW_REQUIRED'
    assert choose(ref, item, fields('Alphaxon', '500mg', 'viên nén'))['identification_status'] == 'VERIFIED'


@pytest.mark.parametrize('name, strength', [('Alphaxon (warfarin)', '500mg'), ('Alphaxon (paracetamol)', '250mg'),
                                            ('Alphaxon (paracetamol 250mg)', None)])
def test_a_wrong_ingredient_or_strength_in_brackets_is_rejected(name, strength):
    ref = reference(row('Alphaxon', '500mg', 'Viên nén', 'paracetamol'))
    assert ref.lookup(fields(name, strength, 'viên nén'))['candidates'] == []


def test_an_ingredient_name_suggests_its_products_and_asks_for_the_brand_when_there_are_too_many():
    few = [row(f'Brand{chr(65 + i)}', '5mg', 'Viên nén', 'amlodipin 5mg') for i in range(3)]
    combination = row('Combi', '5mg; 80mg', 'Viên nén', 'amlodipin 5mg; valsartan 80mg', count=2)
    result = reference(*few, combination).lookup(fields('Amlodipine', '5mg', 'viên nén'))
    assert {c['id'] for c in result['candidates']} == {r['id'] for r in few}  # Never the combination product.
    assert INGREDIENT_NAME in result['issues'] and result['identification_status'] == 'REVIEW_REQUIRED'
    many = [row(f'Brand{i}x', '5mg', 'Viên nén', 'amlodipin 5mg') for i in range(21)]
    result = reference(*many).lookup(fields('amlodipin', '5mg', 'viên nén'))
    assert result['candidates'] == [] and result['issues'] == [TOO_MANY_BY_INGREDIENT] and result['review_candidate_count'] == 21
    assert result['identification_status'] == 'UNRESOLVED'
    one = reference(few[0]).lookup(fields('amlodipin', '5mg', 'viên nén'))
    assert len(one['candidates']) == 1 and one['identification_status'] == 'REVIEW_REQUIRED'


# -- The whole published catalog -----------------------------------------------------------------------------
def test_a_brand_that_is_only_an_ingredient_name_is_never_chosen_without_the_user():
    ref = reference(row('Loratadin', '10mg', 'Viên nén', 'Loratadin 10mg'), row('Claritin', '10mg', 'Viên nén', 'Loratadine 10mg'),
                    row('Loratadin 20', '20mg', 'Viên nén', 'Loratadin 20mg'))
    written = fields('Loratadin', '10mg', 'Viên nén')
    found = ref.lookup(written)
    assert not found['complete_identity'] and BRAND_IS_INGREDIENT in found['issues']
    # The other product of that ingredient is shown too; one with another strength is not.
    assert [c['product']['brand_name'] for c in found['candidates']] == ['Loratadin', 'Claritin']
    assert not any(c['establishes_identity'] for c in found['candidates'])
    assert choose(ref, found['candidates'][0], written)['complete_identity']
    numbered = ref.lookup(fields('Loratadin 20', '20mg', 'Viên nén'))
    assert BRAND_IS_INGREDIENT in numbered['issues'] and not numbered['complete_identity']


def test_one_product_with_an_ingredient_name_still_waits_for_the_choice():
    found = reference(row('Danazol', '200mg', 'Viên nang cứng', 'Danazol 200mg')).lookup(fields('Danazol', '200mg', 'Viên nang cứng'))
    assert len(found['candidates']) == 1 and found['issues'] == [BRAND_IS_INGREDIENT]
    result = identify({**fields('Danazol', '200mg', 'Viên nang cứng'), 'transcription_status': 'USER_CONFIRMED_TRANSCRIPTION'},
                      Mapped(reference(row('Danazol', '200mg', 'Viên nang cứng', 'Danazol 200mg'))))
    assert result['identification_status'] == 'REVIEW_REQUIRED' and not result['ready_for_identifier_handoff']


def test_a_brand_name_that_only_contains_an_ingredient_is_a_brand():
    ref = reference(row('Paracetamol Stella', '500mg', 'Viên nén', 'Paracetamol 500mg'))
    assert ref.lookup(fields('Paracetamol Stella', '500mg', 'Viên nén'))['complete_identity']


def test_too_many_products_of_the_ingredient_keep_the_written_brand_as_a_choice():
    others = [row(f'Brand{chr(65 + i)}', '10mg', 'Viên nén', 'Loratadin 10mg') for i in range(25)]
    found = reference(row('Loratadin', '10mg', 'Viên nén', 'Loratadin 10mg'), *others).lookup(fields('Loratadin', '10mg', 'Viên nén'))
    assert [c['product']['brand_name'] for c in found['candidates']] == ['Loratadin'] and found['review_candidate_count'] == 26
    assert not found['complete_identity']


def test_a_name_that_repeats_its_own_strength_and_form_is_that_name():
    """Module 1 returned "Linadex 15 15mg viên nang cứng" as the name in 5 of 44 live messages."""
    ref = reference(row('Alphaxon 15', '15mg', 'Viên nang cứng'), row('Betaxon 5mg', '5mg', 'Viên nén'))
    found = ref.lookup(fields('Alphaxon 15 15mg viên nang cứng', '15mg', 'viên nang cứng'))
    assert found['identification_status'] == 'VERIFIED'
    assert ref.lookup(fields('Betaxon 5mg', '5mg', 'viên nén'))['identification_status'] == 'VERIFIED'
    # Only the same words are removed: another strength in the name is still a contradiction.
    assert not ref.lookup(fields('Alphaxon 15 30mg viên nang cứng', '15mg', 'viên nang cứng'))['complete_identity']


# -- Route ---------------------------------------------------------------------------------------------------
def routed(route, form):
    return {**row('Alphaxon', '20mg', form), 'route': route}


@pytest.mark.parametrize('registered, form, stated', [
    ('ORAL', 'Dung dịch uống', 'uống'), ('OPHTHALMIC', 'Dung dịch nhỏ mắt', 'nhỏ mắt'), ('INTRAVENOUS', 'Dung dịch tiêm', 'tiêm tĩnh mạch')])
def test_a_route_said_in_vietnamese_is_the_registered_route(registered, form, stated):
    ref = reference(routed(registered, form))
    assert ref.lookup(fields('Alphaxon', '20mg', form, route_raw=stated))['identification_status'] == 'VERIFIED'
    assert not ref.lookup(fields('Alphaxon', '20mg', form, route_raw='bôi ngoài da'))['candidates']


@pytest.mark.parametrize('form, stated, wrong', [
    ('Viên nén bao phim', 'uống', 'tiêm'), ('Viên nén ngậm', 'ngậm', 'uống'), ('Thuốc bột pha tiêm', 'tiêm', 'uống')])
def test_an_unregistered_route_is_asked_and_the_choice_settles_it_unless_the_form_contradicts(form, stated, wrong):
    item = routed(None, form); ref = reference(item)
    result = ref.lookup(fields('Alphaxon', '20mg', form, route_raw=stated))
    assert result['identification_status'] == 'REVIEW_REQUIRED' and result['issues'] == [COMPATIBLE]
    assert choose(ref, item, fields('Alphaxon', '20mg', form, route_raw=stated))['identification_status'] == 'VERIFIED'
    assert not ref.lookup(fields('Alphaxon', '20mg', form, route_raw=wrong))['candidates']
    assert not choose(ref, item, fields('Alphaxon', '20mg', form, route_raw=wrong))['candidates']


def test_a_route_that_nothing_in_the_catalog_supports_is_never_settled():
    item = routed(None, 'Thuốc bột'); ref = reference(item)
    assert choose(ref, item, fields('Alphaxon', '20mg', 'Thuốc bột', route_raw='uống'))['identification_status'] == 'REVIEW_REQUIRED'


@pytest.fixture(scope='module')
def published():
    ref = CoreMedicationReference(CatalogRows(catalog_rows()), DEFAULT_BUILD)
    ref.index  # Build once; selecting() then shares it.
    return ref


def strength_of(item):
    return item['product_details']['source_identity_definition'].get('strength') or None


@catalog
def test_every_product_is_found_by_its_short_form_and_accepted_when_chosen(published):
    asked = 0
    for item in catalog_rows():
        full = fields(item['brand_name'], strength_of(item), item['dosage_form'])
        assert choose(published, item, full)['identification_status'] == 'VERIFIED', item['id']
        form = fold(item['dosage_form'])
        if not form.startswith('vien'):
            continue
        short = {**full, 'dosage_form_raw': 'viên nang' if 'nang' in form else 'viên nén' if 'nen' in form else 'viên'}
        result = published.lookup(short)
        ids = [c['id'] for c in result['candidates']]
        assert item['id'] in ids, item['id']
        if result['identification_status'] == 'VERIFIED':
            assert ids == [item['id']] and normalized_form(short['dosage_form_raw']) == normalized_form(item['dosage_form'])
        else:
            asked += 1
        assert choose(published, item, short)['identification_status'] == 'VERIFIED', item['id']
    assert asked > 5000


@catalog
def test_no_product_is_offered_or_accepted_with_a_wrong_strength_or_shape(published):
    checked = 0
    for item in catalog_rows()[::7]:
        strength, form = strength_of(item), fold(item['dosage_form'])
        if not form.startswith('vien') or not strength or not re.fullmatch(r'\d+(?:[.,]\d{1,2})?\s*mg', strength):
            continue
        checked += 1
        opposite = 'viên nén' if 'nang' in form else 'viên nang'
        for supplied in (fields(item['brand_name'], '7777mg', 'viên'), fields(item['brand_name'], '7777', item['dosage_form']),
                         fields(item['brand_name'], strength, opposite), fields(item['brand_name'], strength, 'dung dịch tiêm')):
            assert item['id'] not in {c['id'] for c in published.lookup(supplied)['candidates']}, supplied
            assert choose(published, item, supplied)['candidates'] == [], supplied
    assert checked > 700
