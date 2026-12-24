"""Owner-reported approval overlay for medication_indications.csv.

The published Core V4 build pins the sha256 of every source CSV and its reference
rows are immutable (msa.ref_guard / msa.assert_ref_build). Rewriting the source
CSV would therefore desynchronize the live build. The review outcome is recorded
in a separate overlay keyed by indication ID and pinned to the exact source row
(``base_record_sha256``) and file (``base_csv_sha256``). Source rows, IDs,
medication mappings, text, conditions, qualifications and hashes are untouched.

Basis: the project owner reported that an expert review of all 5,614 records was
completed. No reviewer identity, review date, signature or independent
verification was supplied; those columns say so explicitly. Approval never
changes polarity (``UNASSESSED`` stays) and never turns source text into an
unconditional claim; ``display_policy`` bounds user-facing use.

  python -m shared.db.indication_approvals --write    # regenerate deterministically
  python -m shared.db.indication_approvals --verify   # validate against the source
"""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATASETS = ROOT / 'data/datasets'
SOURCE = 'medication_indications.csv'
OVERLAY = 'medication_indications_approvals.csv'
OVERLAY_VERSION = 'indication-approval-overlay.v1'
RECORDED_ON = '2026-12-22'  # Date this overlay was recorded, not a review date.
EXPECTED_RECORDS = 5614

LABEL = 'LABEL_INDICATION_TEXT_CANDIDATE'
GUIDELINE = 'RETAINED_GUIDELINE_ASSOCIATION_CANDIDATE'

# Display policies (user-facing use only; data is never altered):
VERBATIM = 'VERBATIM_LABEL_TEXT'
VERBATIM_PARTIAL = 'VERBATIM_LABEL_TEXT_POSSIBLY_INCOMPLETE'
WITHHELD_FRAGMENT = 'WITHHELD_INCOMPLETE_FRAGMENT'
REFERENCE_ONLY = 'GUIDELINE_REFERENCE_ONLY_NO_PASSAGE'
MIN_PARTIAL_CHARS = 60

COLUMNS = (
    'indication_id', 'medication_id', 'assertion_kind', 'base_record_sha256', 'base_csv_sha256',
    'base_status', 'base_approval_status', 'base_approved_product_indication',
    'approved_product_indication', 'status', 'approval_status', 'approval_scope', 'polarity',
    'display_policy', 'approval_basis', 'reviewer_identity', 'review_date', 'signed_evidence',
    'independent_verification', 'overlay_version', 'recorded_on',
)


def record_sha256(row):
    """Canonical digest of one source CSV row (all columns, sorted keys)."""
    raw = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()


def read_source(directory=DATASETS):
    path = Path(directory) / SOURCE
    data = path.read_bytes()
    rows = list(csv.DictReader(io.StringIO(data.decode('utf-8-sig'), newline='')))
    return rows, hashlib.sha256(data).hexdigest()


def _policy(row, guideline_product_scope):
    kind = row['assertion_kind']
    if kind == LABEL:
        qualifications = json.loads(row['source_qualifications'])
        partial = qualifications.get('continuation_or_boundary_review_required') is True
        text = ' '.join(row['text_raw'].split())
        display = (VERBATIM if not partial else VERBATIM_PARTIAL if len(text) >= MIN_PARTIAL_CHARS
                   else WITHHELD_FRAGMENT)
        return dict(approved_product_indication='true', status='APPROVED_PRODUCT_LABEL_INDICATION',
                    approval_status='APPROVED_OWNER_REPORTED_EXPERT_REVIEW',
                    approval_scope='PRODUCT_LABEL_INDICATION', display_policy=display)
    if kind == GUIDELINE:
        if guideline_product_scope:
            # Only after the owner confirms the review established product-level
            # applicability for guideline passages. Display stays reference-only.
            return dict(approved_product_indication='true', status='APPROVED_GUIDELINE_PRODUCT_APPLICABILITY',
                        approval_status='APPROVED_OWNER_REPORTED_EXPERT_REVIEW',
                        approval_scope='GUIDELINE_PRODUCT_APPLICABILITY', display_policy=REFERENCE_ONLY)
        # Guideline passages are ingredient-level treatment text (often naming
        # other drugs and doses). The reported review does not state that it
        # established product-level applicability, so it is not inferred.
        return dict(approved_product_indication='false', status='OWNER_REPORTED_REVIEWED_GUIDELINE_ASSOCIATION',
                    approval_status='PRODUCT_SCOPE_NOT_CONFIRMED',
                    approval_scope='INGREDIENT_GUIDELINE_ASSOCIATION', display_policy=REFERENCE_ONLY)
    raise ValueError('Unknown assertion kind, cannot assign approval scope: ' + row['id'])


def build_overlay(rows, source_sha256, *, guideline_product_scope=False):
    overlay = []
    for row in rows:
        if row['polarity'] != 'UNASSESSED':
            raise ValueError('Source polarity changed; review the overlay policy: ' + row['id'])
        overlay.append(dict(
            indication_id=row['id'], medication_id=row['medication_id'], assertion_kind=row['assertion_kind'],
            base_record_sha256=record_sha256(row), base_csv_sha256=source_sha256,
            base_status=row['status'], base_approval_status=row['approval_status'],
            base_approved_product_indication=row['approved_product_indication'],
            polarity=row['polarity'],  # Approval alone never establishes polarity.
            approval_basis='PROJECT_OWNER_CONFIRMATION_OF_COMPLETED_EXPERT_REVIEW',
            reviewer_identity='NOT_PROVIDED', review_date='NOT_PROVIDED', signed_evidence='NOT_PROVIDED',
            independent_verification='NOT_PERFORMED', overlay_version=OVERLAY_VERSION, recorded_on=RECORDED_ON,
            **_policy(row, guideline_product_scope)))
    return overlay


def serialize(overlay):
    stream = io.StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=COLUMNS, lineterminator='\n', quoting=csv.QUOTE_ALL)
    writer.writeheader()
    writer.writerows(overlay)
    return stream.getvalue().encode('utf-8')


def load_overlay(directory=DATASETS, *, expected_source_sha256=None):
    """Validated overlay keyed by indication ID; raises on any inconsistency."""
    rows, source_sha256 = read_source(directory)
    if expected_source_sha256 is not None and source_sha256 != expected_source_sha256:
        raise ValueError('Indication source differs from the pinned catalog build')
    path = Path(directory) / OVERLAY
    with path.open(encoding='utf-8', newline='') as stream:
        reader = csv.DictReader(stream)
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ValueError('Unexpected approval overlay columns')
        overlay = list(reader)
    verify(rows, source_sha256, overlay)
    return {item['indication_id']: item for item in overlay}


def verify(rows, source_sha256, overlay):
    if len(rows) != EXPECTED_RECORDS or len(overlay) != EXPECTED_RECORDS:
        raise ValueError('Indication record count changed')
    ids = [item['indication_id'] for item in overlay]
    if len(set(ids)) != len(ids):
        raise ValueError('Duplicate indication ID in approval overlay')
    source = {row['id']: row for row in rows}
    if set(source) != set(ids):
        raise ValueError('Approval overlay IDs differ from the source records')
    for item in overlay:
        row = source[item['indication_id']]
        if item['base_csv_sha256'] != source_sha256 or item['base_record_sha256'] != record_sha256(row):
            raise ValueError('Approval overlay is not pinned to the current source row: ' + row['id'])
        if (item['medication_id'] != row['medication_id'] or item['assertion_kind'] != row['assertion_kind']
                or item['base_status'] != row['status'] or item['base_approval_status'] != row['approval_status']
                or item['base_approved_product_indication'] != row['approved_product_indication']):
            raise ValueError('Approval overlay provenance differs from the source: ' + row['id'])
        if item['polarity'] != row['polarity']:
            raise ValueError('Approval cannot change polarity: ' + row['id'])
        if item['approved_product_indication'] not in ('true', 'false'):
            raise ValueError('Approval flag must be explicit: ' + row['id'])
        if item['approved_product_indication'] == 'true' and item['approval_scope'] == 'INGREDIENT_GUIDELINE_ASSOCIATION':
            raise ValueError('Ingredient guideline associations are not product indications: ' + row['id'])
        if (item['reviewer_identity'], item['review_date'], item['signed_evidence']) != ('NOT_PROVIDED',) * 3:
            raise ValueError('Reviewer metadata must not be fabricated: ' + row['id'])


def summary(overlay):
    from collections import Counter
    return {
        'records': len(overlay),
        'by_kind_and_approval': dict(Counter(i['assertion_kind'] + ':approved=' + i['approved_product_indication'] for i in overlay)),
        'display_policy': dict(Counter(i['display_policy'] for i in overlay)),
        'polarity': dict(Counter(i['polarity'] for i in overlay)),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--write', action='store_true')
    parser.add_argument('--verify', action='store_true')
    parser.add_argument('--guideline-product-scope', action='store_true',
                        help='Only after the owner confirms product-level applicability for guideline associations.')
    args = parser.parse_args(argv)
    rows, sha = read_source()
    if args.write:
        overlay = build_overlay(rows, sha, guideline_product_scope=args.guideline_product_scope)
        verify(rows, sha, overlay)
        (DATASETS / OVERLAY).write_bytes(serialize(overlay))
    overlay = list(load_overlay().values())
    print(json.dumps(summary(overlay), indent=1, default=str))


if __name__ == '__main__':
    main()
