"""G3 catalog lookup over the published, hash-verified CSV snapshot (read-only)."""
import re

import pytest

from module1_intake.nlp.qa_pipeline import catalog as catalog_module
from module1_intake.nlp.qa_pipeline.catalog import CatalogLookup, load_index

try:
    INDEX = load_index()
except (OSError, ValueError) as error:  # Snapshot not present in this checkout.
    INDEX = None
    REASON = str(error)
pytestmark = pytest.mark.skipif(INDEX is None, reason='Published catalog snapshot unavailable')

LEAK = re.compile(r'Status:|Coverage:|msa_ref\.|sha256|UNASSESSED|CANDIDATE_|[0-9a-f]{64}')


@pytest.fixture(scope='module')
def lookup():
    return CatalogLookup(INDEX)


def test_counts_distinguish_candidate_and_accepted_products():
    assert len(INDEX.products) == 10670
    assert sum(p.accepted for p in INDEX.products.values()) == 8741


def test_only_owner_approved_label_text_is_exposed_as_indication():
    shown = [i for p in INDEX.products.values() for i in p.label_indications]
    assert shown and len(shown) <= 624
    assert {i['approval_scope'] for i in shown} == {'PRODUCT_LABEL_INDICATION'}
    assert {i['polarity'] for i in shown} == {'UNASSESSED'}  # Approval never sets polarity.
    assert all(i['display_policy'] != 'WITHHELD_INCOMPLETE_FRAGMENT' for i in shown)
    assert not any(p.label_indications for p in INDEX.products.values() if not p.accepted)


def test_family_lookup_lists_choices_and_never_auto_selects(lookup):
    answer = lookup.lookup(lookup.mentions('Panadol là thuốc gì?'), 'general', 'Panadol là thuốc gì?')
    assert 'Panadol Extra' in answer.text and 'Panadol Viên Sủi' in answer.text
    assert answer.status == 'PARTIAL' and answer.evidence_refs
    assert not LEAK.search(answer.text)


def test_product_details_come_from_the_catalog(lookup):
    answer = lookup.lookup(lookup.mentions('Panadol Extra là thuốc gì?'), 'general', '')
    assert 'paracetamol' in answer.text and 'caffeine' in answer.text
    fact = answer.facts[0]
    assert fact['kind'] == 'catalog_product' and fact['accepted_product'] is True
    assert answer.evidence_refs[0].sha256 == INDEX.sha256s['medications']
    assert any(block['type'] == 'medication_card' for block in answer.display_blocks)


def test_unaccepted_identity_shows_no_details(lookup):
    answer = lookup.lookup(lookup.mentions('Augmentin là thuốc gì?'), 'general', '')
    assert 'chưa được xác lập' in answer.text and 'amoxicillin' not in answer.text.lower()


def test_spelling_is_suggested_not_corrected(lookup):
    assert not lookup.mentions('panadon là thuốc gì')
    answer = lookup.not_found('panadon', lookup.suggestions('panadon là thuốc gì'))
    assert 'Có phải' in answer.text and answer.facts[0]['auto_selected'] is False


def test_indication_is_verbatim_label_text_with_disclaimer(lookup):
    answer = lookup.usage(lookup.mentions('Dotidin 10 dùng để làm gì?'), '')
    assert answer.coverage == 'APPROVED_LABEL_INDICATION'
    assert '“' in answer.text and 'không phải lời khuyên' in answer.text
    kinds = {f['kind'] for f in answer.facts}
    assert 'approved_label_indication' in kinds
    assert all(f['polarity'] == 'UNASSESSED' for f in answer.facts if f['kind'] == 'approved_label_indication')


def test_ingredient_indication_requires_a_product(lookup):
    answer = lookup.usage(lookup.mentions('Paracetamol dùng để làm gì?'), '')
    assert answer.coverage == 'INDICATION_REQUIRES_PRODUCT' and not answer.evidence_refs


def test_guideline_associations_are_not_shown_as_indications(lookup):
    with_guidelines = [p for p in INDEX.products.values()
                       if p.accepted and p.guideline_documents and not p.label_indications]
    product = with_guidelines[0]
    answer = lookup.usage([catalog_module.Mention('product', product.brand_name.lower(), product.brand_name,
                                                  (product.id,))], '')
    assert answer.coverage == 'NO_APPROVED_LABEL_INDICATION'
    assert '“' not in answer.text  # No passage text.


def test_dosage_questions_are_never_answered(lookup):
    answer = lookup.limit(lookup.mentions('Panadol Extra uống mấy viên?'))
    assert 'Mình không cung cấp liều dùng' in answer.text
    assert not re.search(r'\d+\s*viên\s*/\s*ngày|tối đa \d', answer.text)


def test_named_interaction_is_not_assessed(lookup):
    answer = lookup.interaction(lookup.mentions('ibuprofen với aspirin có tương tác không'))
    assert answer.facts[0]['assessed'] is False
    assert 'không có nghĩa là an toàn' in answer.text


def test_mismatched_snapshot_is_refused(tmp_path):
    with pytest.raises((OSError, ValueError)):
        catalog_module.CatalogIndex.from_snapshot('0' * 64)
