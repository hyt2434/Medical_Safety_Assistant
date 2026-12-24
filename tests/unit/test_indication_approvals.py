"""Owner-reported indication approval overlay: provenance, scope and polarity guards."""
import copy

import pytest

from shared.db import indication_approvals as approvals

try:
    ROWS, SOURCE_SHA = approvals.read_source()
except OSError:
    ROWS = None
pytestmark = pytest.mark.skipif(ROWS is None, reason='medication_indications.csv unavailable')


@pytest.fixture(scope='module')
def overlay():
    return list(approvals.load_overlay().values())


def test_committed_overlay_matches_a_fresh_build(overlay):
    assert approvals.serialize(approvals.build_overlay(ROWS, SOURCE_SHA)) == approvals.serialize(overlay)


def test_counts_and_scopes(overlay):
    summary = approvals.summary(overlay)
    assert summary['records'] == 5614
    assert summary['by_kind_and_approval'] == {'LABEL_INDICATION_TEXT_CANDIDATE:approved=true': 624,
                                               'RETAINED_GUIDELINE_ASSOCIATION_CANDIDATE:approved=false': 4990}
    assert summary['polarity'] == {'UNASSESSED': 5614}


def test_no_fabricated_review_metadata(overlay):
    for item in overlay:
        assert (item['reviewer_identity'], item['review_date'], item['signed_evidence']) == ('NOT_PROVIDED',) * 3
        assert item['independent_verification'] == 'NOT_PERFORMED'
        assert item['approval_basis'] == 'PROJECT_OWNER_CONFIRMATION_OF_COMPLETED_EXPERT_REVIEW'


def test_source_rows_are_not_modified(overlay):
    by_id = {row['id']: row for row in ROWS}
    for item in overlay:
        row = by_id[item['indication_id']]
        assert item['base_record_sha256'] == approvals.record_sha256(row)
        assert row['approved_product_indication'] == 'false'  # Original value preserved in the source.


@pytest.mark.parametrize('field, value, message', [
    ('polarity', 'POSITIVE', 'polarity'),
    ('reviewer_identity', 'Dr. Example', 'fabricated'),
    ('base_record_sha256', '0' * 64, 'pinned'),
    ('medication_id', 'other', 'provenance'),
])
def test_verify_rejects_tampering(overlay, field, value, message):
    tampered = copy.deepcopy(overlay)
    tampered[0][field] = value
    with pytest.raises(ValueError, match=message):
        approvals.verify(ROWS, SOURCE_SHA, tampered)


def test_guideline_association_cannot_become_a_product_indication(overlay):
    tampered = copy.deepcopy(overlay)
    item = next(i for i in tampered if i['approval_scope'] == 'INGREDIENT_GUIDELINE_ASSOCIATION')
    item['approved_product_indication'] = 'true'
    with pytest.raises(ValueError, match='not product indications'):
        approvals.verify(ROWS, SOURCE_SHA, tampered)


def test_missing_or_duplicate_ids_are_rejected(overlay):
    with pytest.raises(ValueError):
        approvals.verify(ROWS, SOURCE_SHA, overlay[:-1])
    with pytest.raises(ValueError):
        approvals.verify(ROWS, SOURCE_SHA, overlay[:-1] + overlay[:1])
