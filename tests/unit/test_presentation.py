"""G2 presentation: user-facing Vietnamese text never leaks internal codes or JSON."""
import re

from module1_intake.nlp.presentation import messages_vi as M
from module1_intake.nlp.presentation.renderer import (
    friendly_limitations, render_answer, render_review, source_label,
)
from module1_intake.nlp.qa_pipeline.composition import GroundedComposer
from module1_intake.nlp.qa_pipeline.contracts import EvidenceRef, RetrievalResult, VerifiedFact

LEAK = re.compile(r'Status:|Coverage:|"schema"|\bnull\b|module\d_|Module \d|msa(?:_ref)?\.|[0-9a-f]{64}'
                  r'|UNAVAILABLE|UNASSESSED|[A-Z]+_[A-Z_]{3,}|\{"')


def test_every_message_constant_is_vietnamese_and_leak_free():
    for name in (n for n in dir(M) if n.isupper()):
        value = getattr(M, name)
        values = value.values() if isinstance(value, dict) else [value]
        for text in values:
            if isinstance(text, str) and name not in {'CLINICAL_REVIEW'}:
                assert not LEAK.search(text), (name, text)


def test_internal_limitations_are_translated_or_replaced_by_a_caveat():
    shown = friendly_limitations([
        'UNAVAILABLE: a published Core build and, for assessment, an existing Module 3 dataset are required.',
        'Some unreviewed internal English limitation.',
        'Thuốc 1: MULTIPLE_OR_INCOMPLETE_CORE_TARGETS',
    ])
    assert M.ACTION_UNAVAILABLE in shown and M.LIMITATION_GENERIC in shown
    assert any(M.ISSUES['MULTIPLE_OR_INCOMPLETE_CORE_TARGETS'] in item for item in shown)
    assert not any(LEAK.search(item) for item in shown)


def test_sources_are_labelled_not_located():
    catalog = EvidenceRef(source_id='x', locator='msa_ref.medications/abc', scope='Danh mục thuốc đăng ký')
    assert 'msa_ref' not in source_label(catalog)
    text = render_answer(['Nội dung.'], [], [catalog])
    assert text.startswith('Nội dung.') and 'Nguồn:' in text and not LEAK.search(text)


def test_review_is_readable_without_json():
    rows = [{'medication_fields': {'name_raw': 'Panadol', 'strength_raw': '500mg', 'dosage_form_raw': 'viên nén',
                                   'dose_raw': '1 viên', 'frequency_raw': None, 'route_raw': None}}]
    text = render_review(rows, [None])
    assert 'Panadol 500mg' in text and 'xác nhận' in text
    assert not LEAK.search(text) and '{' not in text


def test_composer_output_has_no_status_coverage_or_locators():
    result = RetrievalResult(status='PARTIAL', coverage='MEDICATION_IDENTITY_ONLY', facts=[VerifiedFact(
        fact_id='f1', text='Thuốc 1 (Alpha): đã đối chiếu được với danh mục.', required=True,
        source=EvidenceRef(source_id='m', locator='msa.entry_matches/m', scope='Confirmed-entry Module 2 match'))],
        limitations=['Reference identity and DDInter mapping availability do not establish patient safety or loaded interaction coverage.'])
    answer = GroundedComposer(None).compose('q', result)
    assert 'Alpha' in answer.text and not LEAK.search(answer.text)
    assert answer.status == 'PARTIAL' and answer.coverage == 'MEDICATION_IDENTITY_ONLY'  # Kept structurally.
