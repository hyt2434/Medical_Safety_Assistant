"""G0.3: field-level extraction validation, child-ingestion emergencies, greeting routing, conflicting
documents. Synthetic text only (tests/fixtures/g03); no model, network or database."""
import json
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from module1_intake.nlp.dialogue_management.manager import Chatbot
from module1_intake.nlp.interfaces.application import ApplicationService, TurnRequest
from module1_intake.nlp.models import Administration, Medication, Understanding
from module1_intake.nlp.presentation import messages_vi as M
from module1_intake.nlp.qa_pipeline.composition import GroundedComposer, conflicting_sources
from module1_intake.nlp.qa_pipeline.contracts import EvidenceRef, RetrievalResult, VerifiedFact
from module1_intake.nlp.qa_pipeline.pipeline import document_question
from module1_intake.nlp.understanding import turn_router as router
from module1_intake.nlp.understanding.providers import InferenceError, MockProvider, OllamaProvider, understand
from module1_intake.nlp.understanding.safety_gate import CLINICAL_REVIEW_STATUS, assess
from module1_intake.nlp.understanding.validation import (
    EvidenceError, align_medication_evidence, validate_medication, validate_understanding,
)
from tests.unit.test_nlp import FakeCore

FIXTURE = json.loads((Path(__file__).resolve().parents[1] / 'fixtures/g03/regression_cases.json').read_text(encoding='utf-8'))


def check(med, text=None, others=()):
    decisions = []
    return validate_medication(med, text or med.evidence_text, decisions, 0, others), decisions


def actions(decisions):
    return [(d['field'], d['action'], d['reason']) for d in decisions]


# -- 1. Timing role: frequency and interval phrases are frequency_raw, dayparts stay timing ---------------
@pytest.mark.parametrize('phrase', ['ngày 2 lần', 'mỗi ngày 1 lần', 'mỗi 8 tiếng', 'hằng ngày', 'ngay 3 lan',
                                    '2 lần/ngày', 'cách 6 giờ'])
def test_frequency_or_interval_given_as_timing_becomes_frequency(phrase):
    text = f'Tôi uống Alpha 10mg {phrase}, mỗi lần 1 viên'
    med, decisions = check(Medication(name_raw='Alpha', strength_raw='10mg', evidence_text=text,
                                      administrations=[Administration(timing_raw=phrase, dose_raw='1 viên')]))
    assert med.frequency_raw == phrase and med.administrations == [] and med.dose_raw == '1 viên'
    assert actions(decisions) == [('administrations[0].timing_raw', 'reassigned', 'frequency_role')]


@pytest.mark.parametrize('phrase', ['mỗi sáng', 'buổi tối', 'trước ăn sáng', 'lúc 8:00', 'sau ăn'])
def test_time_of_day_stays_timing(phrase):
    text = f'Tôi uống Alpha 10mg {phrase}'
    med, decisions = check(Medication(name_raw='Alpha', evidence_text=text, administrations=[Administration(timing_raw=phrase)]))
    assert med.administrations[0].timing_raw == phrase and med.frequency_raw is None and decisions == []


def test_duplicate_frequency_in_timing_is_merged_not_repeated():
    text = 'Alpha 10mg, ngày 2 lần, mỗi lần 2 viên'
    med, decisions = check(Medication(name_raw='Alpha', frequency_raw='ngày 2 lần', dose_raw='2 viên', evidence_text=text,
                                      administrations=[Administration(timing_raw='ngày 2 lần', dose_raw='2 viên')]))
    assert (med.frequency_raw, med.dose_raw, med.administrations) == ('ngày 2 lần', '2 viên', [])
    assert actions(decisions) == [('administrations[0].timing_raw', 'reassigned', 'duplicate_frequency')]


def test_a_second_different_frequency_is_dropped_not_merged():
    text = 'Alpha 10mg, ngày 3 lần, mỗi 12 tiếng'
    med, decisions = check(Medication(name_raw='Alpha', frequency_raw='ngày 3 lần', evidence_text=text,
                                      administrations=[Administration(timing_raw='mỗi 12 tiếng')]))
    assert med.frequency_raw == 'ngày 3 lần' and med.administrations == []
    assert actions(decisions) == [('administrations[0].timing_raw', 'dropped', 'second_frequency')]


def test_dose_of_a_refused_timing_group_is_not_attached_to_other_timed_groups():
    text = 'Alpha 10mg sáng 1 viên, ngày 2 lần 2 viên'
    med, decisions = check(Medication(name_raw='Alpha', evidence_text=text, administrations=[
        Administration(timing_raw='sáng', dose_raw='1 viên'), Administration(timing_raw='ngày 2 lần', dose_raw='2 viên')]))
    assert [(a.timing_raw, a.dose_raw) for a in med.administrations] == [('sáng', '1 viên')]
    assert med.dose_raw is None and med.frequency_raw == 'ngày 2 lần'
    assert ('administrations[1].dose_raw', 'dropped', 'dose_without_timing_group') in actions(decisions)


def test_unrecognised_timing_is_dropped():
    text = 'Alpha 10mg khi cần'
    med, decisions = check(Medication(name_raw='Alpha', evidence_text=text, administrations=[Administration(timing_raw='khi cần')]))
    assert med.administrations == [] and actions(decisions) == [('administrations[0].timing_raw', 'dropped', 'invalid_timing_role')]


# -- 2. Count split: "mỗi ngày" + dose "1 lần" is one contiguous frequency ----------------------------------
def test_count_given_as_dose_rejoins_its_adjacent_frequency():
    text = 'Tôi uống Alpha 75mg mỗi ngày 1 lần'
    med, decisions = check(Medication(name_raw='Alpha', strength_raw='75mg', frequency_raw='mỗi ngày', dose_raw='1 lần',
                                      evidence_text=text))
    assert (med.frequency_raw, med.dose_raw) == ('mỗi ngày 1 lần', None)
    assert actions(decisions) == [('dose_raw', 'reassigned', 'frequency_role')]


def test_count_not_adjacent_to_a_frequency_is_dropped():
    text = 'Alpha 75mg mỗi ngày, uống 1 lần thôi'
    med, decisions = check(Medication(name_raw='Alpha', frequency_raw='mỗi ngày', dose_raw='1 lần', evidence_text=text))
    assert med.dose_raw is None and med.frequency_raw == 'mỗi ngày'
    assert actions(decisions) == [('dose_raw', 'dropped', 'strength_or_package_as_dose')]


# -- 3. Strength or packaging given as dose ----------------------------------------------------------------
def test_strength_as_dose_is_dropped_and_never_promoted_to_strength():
    text = 'Alpha 500mg'
    med, decisions = check(Medication(name_raw='Alpha', dose_raw='500mg', evidence_text=text))
    assert (med.strength_raw, med.dose_raw) == (None, None)
    assert actions(decisions) == [('dose_raw', 'dropped', 'strength_or_package_as_dose')]


def test_same_amount_cannot_be_strength_and_dose():
    text = 'Alpha 500mg'
    med, decisions = check(Medication(name_raw='Alpha', strength_raw='500mg', dose_raw='500mg', evidence_text=text))
    assert (med.strength_raw, med.dose_raw) == ('500mg', None)
    assert actions(decisions)[-1][0] == 'dose_raw' and actions(decisions)[-1][1] == 'dropped'


def test_package_as_dose_becomes_quantity_only_when_quantity_is_free():
    text = 'Alpha 500mg, bác sĩ kê 3 hộp'
    med, _ = check(Medication(name_raw='Alpha', dose_raw='3 hộp', evidence_text=text))
    assert (med.dose_raw, med.quantity_raw) == (None, '3 hộp')


# -- 4. Abbreviated doses -------------------------------------------------------------------------------
@pytest.mark.parametrize('dose, text', [('1v', 'Alpha 20mg 1v trước ăn sáng'), ('1 v', 'Alpha 20mg 1 v buổi sáng'),
                                        ('1v', 'Alpha 10mg 1v/tối'), ('1/2v', 'Alpha 10mg 1/2v tối')])
def test_abbreviated_tablet_dose_is_a_dose(dose, text):
    med, decisions = check(Medication(name_raw='Alpha', dose_raw=dose, evidence_text=text))
    assert med.dose_raw == dose and decisions == []


@pytest.mark.parametrize('value', ['1 vỉ', '2 vi'])
def test_blister_abbreviation_is_not_a_dose(value):
    text = f'Alpha 10mg {value}'
    med, _ = check(Medication(name_raw='Alpha', dose_raw=value, evidence_text=text))
    assert med.dose_raw is None


# -- 5. Negation --------------------------------------------------------------------------------------------
@pytest.mark.parametrize('text, marker', [
    ('Tôi chưa bao giờ dùng Alpha', 'chưa bao giờ dùng'), ('Tôi đã ngừng Alpha 5mg từ tháng trước', 'đã ngừng'),
    ('Mẹ tôi ngưng dùng Alpha rồi', 'ngưng dùng'), ('Tôi thôi uống Alpha', 'thôi uống'),
    ('Tôi không hề dùng Alpha', 'không hề dùng'), ('toi chua tung uong Alpha', 'chua tung uong'),
])
def test_negation_vocabulary_is_detected_from_the_source(text, marker):
    med, _ = check(Medication(name_raw='Alpha', evidence_text=text))
    assert med.negation_raw == marker


def test_father_takes_is_not_a_negation():
    med, _ = check(Medication(name_raw='Alpha', evidence_text='bo uong Alpha 5mg moi sang'))
    assert med.negation_raw is None


def test_model_negation_paraphrase_is_rebound_to_the_source_qualifier():
    text = 'Tôi đã ngừng Alpha 500mg'
    med, decisions = check(Medication(name_raw='Alpha', negation_raw='ngừng hẳn', evidence_text=text))
    assert med.negation_raw == 'đã ngừng' and ('negation_raw', 'rebound', 'source_qualifier') in actions(decisions)


def test_negation_outside_the_medication_evidence_is_still_refused():
    text = 'Bác sĩ có kê Alpha nhưng tôi không uống'
    with pytest.raises(EvidenceError):
        check(Medication(name_raw='Alpha', negation_raw='không uống', evidence_text='Alpha'), text)


def test_an_earlier_medications_own_negation_does_not_negate_a_new_clause():
    text = 'Tôi chưa bao giờ dùng Alpha, giờ chỉ dùng Beta 200mg mỗi sáng'
    alpha = Medication(name_raw='Alpha', negation_raw='chưa bao giờ dùng', evidence_text='Tôi chưa bao giờ dùng Alpha')
    beta = Medication(name_raw='Beta', strength_raw='200mg', evidence_text='giờ chỉ dùng Beta 200mg mỗi sáng')
    value = validate_understanding(Understanding(medications=[beta, alpha]), text)
    assert {m.name_raw: m.negation_raw for m in value.medications} == {'Beta': None, 'Alpha': 'chưa bao giờ dùng'}


def test_a_list_after_a_negation_without_its_own_predicate_is_still_refused():
    text = 'Không dùng Alpha, Beta 500mg'
    alpha = Medication(name_raw='Alpha', negation_raw='Không dùng', evidence_text='Không dùng Alpha')
    beta = Medication(name_raw='Beta', strength_raw='500mg', evidence_text='Beta 500mg')
    with pytest.raises(EvidenceError):
        validate_understanding(Understanding(medications=[alpha, beta]), text)


# -- 6. Evidence spans ----------------------------------------------------------------------------------------
def test_accented_copy_of_an_unaccented_span_is_rebound_to_the_users_text():
    text = 'Toi dang uong Alpha 7.5mg, ngay 3 lan, moi lan nua vien'
    med, decisions = check(Medication(name_raw='Alpha', dose_raw='nửa viên', evidence_text=text,
                                      administrations=[Administration(timing_raw='ngay 3 lan', dose_raw='nửa viên')]))
    assert med.dose_raw == 'nua vien' and med.frequency_raw == 'ngay 3 lan'
    assert ('dose_raw', 'rebound', 'source_spelling') in actions(decisions)


@pytest.mark.parametrize('field, value', [('name_raw', 'Beta'), ('strength_raw', '500 mg'), ('dosage_form_raw', 'viên nang'),
                                          ('route_raw', 'uống')])
def test_a_value_absent_from_the_source_still_rejects_the_extraction(field, value):
    text = 'Alpha 5mg, mỗi lần 1 viên'
    with pytest.raises(EvidenceError):
        check(Medication(**{'name_raw': 'Alpha', 'evidence_text': text, field: value}))


@pytest.mark.parametrize('field, value, label', [
    ('dose_raw', '2 viên', 'liều mỗi lần'), ('frequency_raw', 'ngày 2 lần', 'số lần dùng'),
    ('duration_raw', '7 ngày', 'thời gian dùng'), ('quantity_raw', '3 hộp', 'số lượng được kê'),
    ('instructions_raw', 'uống sau ăn', 'hướng dẫn dùng')])
def test_an_optional_detail_absent_from_the_source_is_never_kept_but_keeps_the_medicine(field, value, label):
    # G8.6B (approved change): these used to refuse the whole message. The invented value is still never stored.
    text = 'Alpha 5mg, mỗi lần 1 viên'
    med, decisions = check(Medication(**{'name_raw': 'Alpha', 'strength_raw': '5mg', 'evidence_text': text, field: value}))
    assert (med.name_raw, med.strength_raw, getattr(med, field)) == ('Alpha', '5mg', None)
    assert (field, 'dropped', 'not_in_source') in actions(decisions)
    notice = M.details_not_recorded(decisions)
    assert label in notice and 'Alpha' in notice and value not in notice


def test_a_timing_absent_from_the_source_is_dropped_and_its_dose_is_not_moved_beside_another_timing():
    text = 'Alpha 5mg sáng 1 viên'
    med, decisions = check(Medication(name_raw='Alpha', strength_raw='5mg', evidence_text=text, administrations=[
        Administration(timing_raw='sáng', dose_raw='1 viên'),
        Administration(timing_raw='tối', dose_raw='1 viên', timing_slots_raw=['tối'])]))
    assert [(a.timing_raw, a.dose_raw) for a in med.administrations] == [('sáng', '1 viên')]
    assert ('administrations[1].timing_raw', 'dropped', 'not_in_source') in actions(decisions)
    only, _ = check(Medication(name_raw='Alpha', evidence_text='Alpha 5mg', administrations=[
        Administration(timing_raw='tối', dose_raw='2 viên')]))
    assert only.administrations == [] and only.dose_raw is None and only.name_raw == 'Alpha'


def test_an_optional_detail_of_another_medicine_is_not_borrowed():
    text = 'Alpha 5mg; Beta 10mg tối 2 viên'
    alpha = Medication(name_raw='Alpha', strength_raw='5mg', evidence_text='Alpha 5mg', dose_raw='2 viên',
                       administrations=[Administration(timing_raw='tối', dose_raw='2 viên')])
    beta = Medication(name_raw='Beta', strength_raw='10mg', evidence_text='Beta 10mg tối 2 viên',
                      administrations=[Administration(timing_raw='tối', dose_raw='2 viên')])
    value = validate_understanding(Understanding(medications=[alpha, beta]), text)
    assert value.medications[0].dose_raw is None and value.medications[0].administrations == []
    assert value.medications[1].administrations[0].timing_raw == 'tối'


def test_a_dose_unit_is_not_a_dosage_form_but_a_stated_form_is():
    text = 'toi dang uong Alpha 50mg, ngay 3 lan, moi lan 1 vien'
    med, decisions = check(Medication(name_raw='Alpha', dosage_form_raw='viên', dose_raw='1 viên', evidence_text=text))
    assert med.dosage_form_raw is None and ('dosage_form_raw', 'dropped', 'form_from_dose_unit') in actions(decisions)
    stated = 'Alpha 50mg dạng viên, mỗi lần 1 viên'
    med, _ = check(Medication(name_raw='Alpha', dosage_form_raw='viên', dose_raw='1 viên', evidence_text=stated))
    assert med.dosage_form_raw == 'viên'


def test_non_contiguous_uncertainty_is_rebound_to_the_source_marker():
    text = 'Tôi dùng Alpha khoảng 30mg gì đó'
    med, _ = check(Medication(name_raw='Alpha', strength_raw='30mg', uncertainty_raw='khoảng ... gì đó', evidence_text=text))
    assert med.uncertainty_raw == 'khoảng' and {'name_raw', 'strength_raw'} <= set(med.uncertain_fields)


def test_unsupported_uncertainty_without_a_source_marker_is_refused():
    with pytest.raises(EvidenceError):
        check(Medication(name_raw='Alpha', uncertainty_raw='chắc chắn', evidence_text='Alpha 5mg chắc chắn'))


def test_a_single_omitted_frequency_is_projected_from_the_source():
    text = 'Không chắc lắm, có lẽ là Alpha 10mg ngày 2 lần'
    med, decisions = check(Medication(name_raw='Alpha', strength_raw='10mg', uncertainty_raw='có lẽ', evidence_text=text))
    assert med.frequency_raw == 'ngày 2 lần' and ('frequency_raw', 'projected', 'single_source_frequency') in actions(decisions)


@pytest.mark.parametrize('text', ['Alpha 10mg trong 7 ngày', 'Alpha 10mg ngày 2 lần hoặc mỗi 8 tiếng', 'Alpha 10mg mỗi sáng'])
def test_duration_alternatives_and_dayparts_are_never_projected_as_frequency(text):
    med, _ = check(Medication(name_raw='Alpha', evidence_text=text))
    assert med.frequency_raw is None


def test_empty_medication_is_dropped_instead_of_creating_an_empty_draft():
    text = 'Tôi đang dùng Alpha 10mg, Beta 75mg và Gamma 625mg'
    decisions = []
    value = validate_understanding(Understanding(medications=[Medication(evidence_text=text)]), text, decisions)
    assert value.medications == [] and actions(decisions) == [('medication', 'dropped', 'empty_medication')]


def test_containing_span_is_narrowed_to_its_own_clause_only():
    text = 'Bác sĩ kê Alpha 5mg, ngày 2 lần, với Beta 50mg, mỗi sáng'
    alpha = Medication(name_raw='Alpha', strength_raw='5mg', frequency_raw='ngày 2 lần', evidence_text=text)
    beta = Medication(name_raw='Beta', strength_raw='50mg', evidence_text='Beta 50mg, mỗi sáng',
                      administrations=[Administration(timing_raw='mỗi sáng')])
    value = validate_understanding(align_medication_evidence(Understanding(medications=[alpha, beta]), text), text)
    assert [m.evidence_text for m in value.medications] == ['Bác sĩ kê Alpha 5mg, ngày 2 lần', 'Beta 50mg, mỗi sáng']


def test_a_containing_span_with_a_field_from_the_other_clause_is_not_narrowed():
    text = 'Bác sĩ kê Alpha 5mg với Beta 50mg, mỗi sáng'
    alpha = Medication(name_raw='Alpha', strength_raw='5mg', evidence_text=text, administrations=[Administration(timing_raw='mỗi sáng')])
    beta = Medication(name_raw='Beta', strength_raw='50mg', evidence_text='Beta 50mg, mỗi sáng')
    with pytest.raises(EvidenceError, match='Overlapping'):
        validate_understanding(align_medication_evidence(Understanding(medications=[alpha, beta]), text), text)


# -- 7. Partial acceptance never confirms, and the user is told ----------------------------------------------
def scripted(*meds):
    return Understanding(medications=list(meds)).model_dump_json()


def test_partial_acceptance_is_an_unconfirmed_draft_with_a_notice():
    text = 'Tôi đang uống Alpha 500mg, dạng viên nén, uống 1 viên mỗi ngày, 1 lần khi cần'
    med = Medication(name_raw='Alpha', strength_raw='500mg', dosage_form_raw='viên nén', dose_raw='1 lần', evidence_text=text)
    repo = FakeCore()
    bot = Chatbot(repo, MockProvider([scripted(med)]))
    start = bot.start()
    reply = bot.send(start.workflow_id, text, expected_revision=start.revision)
    assert reply.state == 'AWAITING_CONFIRMATION' and reply.handoff is None
    assert M.details_not_recorded([{'field': 'dose_raw', 'action': 'dropped'}]) in reply.text
    rows = list(repo.tables['medication_entry_versions'].values())
    assert len(rows) == 1 and rows[0]['confirmed_at'] is None and rows[0]['medication_fields'].get('dose_raw') is None
    with pytest.raises(ValueError):
        bot.confirm(reply.workflow_id, expected_revision=reply.revision, request_key=uuid4(), explicit_confirmation=False)


def test_a_dropped_identity_field_is_asked_again():
    text = 'Tôi đang uống Alpha một viên'
    med = Medication(name_raw='Alpha', strength_raw='một viên', evidence_text=text)
    bot = Chatbot(FakeCore(), MockProvider([scripted(med)]))
    start = bot.start()
    reply = bot.send(start.workflow_id, text, expected_revision=start.revision)
    assert reply.state == 'CLARIFYING' and 'Hàm lượng thuốc số 1' in reply.text and 'hàm lượng' in reply.text.split('\n')[0]


def test_reassigned_fields_carry_no_notice():
    assert M.details_not_recorded([{'field': 'administrations[0].timing_raw', 'action': 'reassigned'}]) is None


# -- 8. Retries -------------------------------------------------------------------------------------------
def test_an_evidence_rejection_is_not_retried():
    provider = MockProvider([scripted(Medication(name_raw='Invented', evidence_text='Alpha'))] * 2)
    with pytest.raises(InferenceError) as caught:
        understand(provider, 'Alpha', {})
    assert provider.calls == 1 and [d.attempt for d in caught.value.diagnostics] == [1]


def test_malformed_json_is_still_retried():
    provider = MockProvider(['not json', scripted(Medication(name_raw='Alpha', evidence_text='Alpha'))])
    assert understand(provider, 'Alpha', {}).medications[0].name_raw == 'Alpha' and provider.calls == 2


# -- 9. Emergency gate ------------------------------------------------------------------------------------
@pytest.mark.parametrize('case', FIXTURE['safety'], ids=lambda c: c['kind'] + ':' + c['text'][:30])
def test_child_ingestion_minimal_pairs(case):
    result = assess(case['text'])
    assert result.level == case['level']
    assert result.clinical_review_status == CLINICAL_REVIEW_STATUS == 'PENDING_QUALIFIED_CLINICAL_REVIEW'


@pytest.mark.parametrize('text', ['Con tôi 2 tuổi vừa nuốt mấy viên thuốc sắt của bà ngoại',
                                  'Có lẽ thằng bé đã uống thuốc của mẹ'])
def test_child_ingestion_never_reaches_the_model_or_creates_entries(text):
    repo, provider = FakeCore(), MockProvider([])
    app = ApplicationService(repo, provider)
    start = app.start()
    response = app.send(TurnRequest(workflow_id=start.workflow_id, revision=start.revision, text=text))
    assert response.route == router.EMERGENCY and provider.calls == 0
    assert 'medication_entry_versions' not in repo.tables or not repo.tables['medication_entry_versions']


# -- 10. Greeting routing ----------------------------------------------------------------------------------
@pytest.mark.parametrize('case', FIXTURE['routing'], ids=lambda c: c['text'][:40])
def test_greeting_prefixes_keep_the_request_route(case):
    from module1_intake.nlp.qa_pipeline.catalog import load_index, CatalogLookup
    try:
        catalog = CatalogLookup(load_index())
    except (OSError, ValueError):
        pytest.skip('Published catalog snapshot unavailable')
    text = case['text']
    safety = assess(text)
    mentions = () if safety.emergency else tuple(catalog.mentions(text))
    decision = router.route(text, safety=safety, mentions=mentions, document_question=document_question(text))
    assert decision.route == case['route']


# -- 11. Conflicting documents -----------------------------------------------------------------------------
def _composer(statements, verdicts):
    def handler(request):
        data = json.loads(json.loads(request.content)['messages'][1]['content'])
        if 'checks' in data:
            return httpx.Response(200, json={'done': True, 'message': {'content': json.dumps({'supported': verdicts})}})
        ids = {q['text']: q['quote_id'] for q in data['quotes']}
        content = {'statements': [{'quote_id': ids[quote], 'text_vi': text} for quote, text in statements]}
        return httpx.Response(200, json={'done': True, 'message': {'content': json.dumps(content)}})
    return GroundedComposer(OllamaProvider('fixture', transport=httpx.MockTransport(handler)))


A = 'Herbal tea X is considered safe to drink every day for most healthy adults.'
B = 'Adults should not drink herbal tea X every day because daily use may cause reactions.'


def _result():
    refs = [EvidenceRef(source_id=f'doc:{n}', locator=f'data/rag/raw/tea_{n}.pdf#page=1', scope=f'Tea guide {n.upper()}')
            for n in ('a', 'b')]
    return RetrievalResult(status='PARTIAL', coverage='DOCUMENT_EXCERPTS',
                           facts=[VerifiedFact(fact_id='a', text=A, source=refs[0]), VerifiedFact(fact_id='b', text=B, source=refs[1])])


def test_one_sided_answer_over_conflicting_documents_fails_closed_with_provenance():
    answer = _composer([(A, 'Trà thảo mộc X được xem là an toàn khi uống hằng ngày với người lớn khỏe mạnh.')],
                       [True]).compose('Uống trà X mỗi ngày có an toàn không?', _result())
    assert answer.composition == 'CONFLICT_ABSTAIN' and answer.status == 'UNAVAILABLE'
    assert M.DOC_CONFLICT in answer.text and 'an toàn khi uống' not in answer.text
    assert [ref.locator for ref in answer.evidence_refs] == ['data/rag/raw/tea_a.pdf#page=1', 'data/rag/raw/tea_b.pdf#page=1']


def test_both_sides_cited_is_rendered_with_correct_numbering():
    answer = _composer([(A, 'Theo tài liệu A, trà X được xem là an toàn khi uống hằng ngày với người lớn khỏe mạnh.'),
                        (B, 'Theo tài liệu B, người lớn không nên uống trà X hằng ngày vì có thể gây phản ứng.')],
                       [True, True]).compose('Uống trà X mỗi ngày có an toàn không?', _result())
    assert answer.composition == 'QWEN_GROUNDED_DOCUMENT'
    assert '[1]' in answer.text and '[2]' in answer.text and 'Nguồn: [1] ' in answer.text


def test_unrelated_uncited_document_does_not_block_an_answer():
    assert conflicting_sources(['Vitamin D helps the body absorb calcium.'],
                               [('ref', 'Do not brush teeth right after eating acidic food.')]) == []


def test_passages_that_negate_alike_are_not_a_conflict():
    # Same broad subject, both negated: agreement, not contradiction (two related condition pages).
    cited = ['Condition Y is a disease in which blood sugar levels are too high.',
             "If you have condition Y, your body doesn't make enough insulin."]
    other = [('ref', "It happens when your body doesn't have enough insulin to let glucose into cells."),
             ('ref2', "Symptoms include sores that don't heal. How is condition Y type Z diagnosed?")]
    assert conflicting_sources(cited, other) == []


def test_cited_restriction_with_an_affirmative_uncited_document_is_not_blocked():
    # Rendering only the cautious side never reads as safer than the evidence.
    assert conflicting_sources([B], [('ref', A)]) == []


def test_unverified_fallback_names_the_documents_found():
    answer = _composer([(A, 'Trà X an toàn.')], [False]).compose('Trà X có an toàn không?', _result())
    assert answer.composition == 'TEMPLATE_FALLBACK'
    assert M.DOC_FOUND.split(':')[0] in answer.text and 'Tea guide A' in answer.text


# -- 12. Conflict guard, exercised directly (D4) -------------------------------------------------------------
def test_guard_flags_a_restrictive_uncited_source_on_the_same_point():
    assert conflicting_sources([A], [('ref-b', B)]) == ['ref-b']


def test_guard_flags_vietnamese_restriction_wording():
    cited = ['Trà thảo mộc X được xem là an toàn khi uống hằng ngày với người lớn khỏe mạnh.']
    other = [('ref', 'Người lớn không nên uống trà thảo mộc X hằng ngày vì có thể gây dị ứng.')]
    assert conflicting_sources(cited, other) == ['ref']


def test_guard_ignores_a_restrictive_source_on_another_point():
    assert conflicting_sources([A], [('ref', 'Do not store the tea bags in a humid place.')]) == []


def test_guard_ignores_an_agreeing_affirmative_source():
    assert conflicting_sources([A], [('ref', 'Most healthy adults can drink herbal tea X every day.')]) == []


def test_guard_reports_each_conflicting_source_once():
    assert conflicting_sources([A], [('ref-b', B), ('ref-b', B), ('ref-c', B)]) == ['ref-b', 'ref-c']


def test_composer_runs_the_guard_on_verified_statements_and_uncited_quotes(monkeypatch):
    from module1_intake.nlp.qa_pipeline import composition
    seen = []
    def spy(kept, others):
        seen.append((list(kept), [quote for _, quote in others]))
        return []
    monkeypatch.setattr(composition, 'conflicting_sources', spy)
    answer = _composer([(A, 'Trà thảo mộc X được xem là an toàn khi uống hằng ngày với người lớn khỏe mạnh.')],
                       [True]).compose('Uống trà X mỗi ngày có an toàn không?', _result())
    assert seen == [([A], [B])] and answer.composition == 'QWEN_GROUNDED_DOCUMENT'


def test_unverified_statements_never_reach_the_guard(monkeypatch):
    from module1_intake.nlp.qa_pipeline import composition
    monkeypatch.setattr(composition, 'conflicting_sources', lambda *a: pytest.fail('guard ran on unverified text'))
    answer = _composer([(A, 'Trà X an toàn.')], [False]).compose('Trà X có an toàn không?', _result())
    assert answer.composition == 'TEMPLATE_FALLBACK'


# -- 13. Emergency exemptions v2.4 (D5): knowledge and remote past answered with a 115 reminder ---------------
@pytest.mark.parametrize('case', FIXTURE['safety_v24'], ids=lambda c: f"{c['kind']}:{c['text'][:24]}")
def test_emergency_exemption_pairs(case):
    result = assess(case['text'])
    assert result.level in ({'NONE', 'CAUTION'} if case['level'] == 'NONE' else {'EMERGENCY'})
    if case['level'] == 'NONE':
        assert result.reminder and all(e.split(':')[1] in {'historical', 'educational', 'prevention'} for e in result.exempted)
    assert result.clinical_review_status == 'PENDING_QUALIFIED_CLINICAL_REVIEW'


def test_exempted_answer_carries_the_emergency_reminder_block():
    from module1_intake.nlp.qa_pipeline.contracts import Answer
    safety = assess('Quá liều paracetamol là gì?')
    answer = ApplicationService._with_caution(Answer(text='Nội dung.', status='WORKING', coverage='NONE'), safety, router.DOC_RAG)
    assert answer.text.startswith(M.EMERGENCY_REMINDER) and '115' in answer.text
    assert answer.display_blocks[0]['level'] == 'caution' and answer.display_blocks[0]['categories'][0] == 'emergency_reminder'


def test_no_reminder_without_an_exempted_emergency_signal():
    from module1_intake.nlp.qa_pipeline.contracts import Answer
    answer = ApplicationService._with_caution(Answer(text='Nội dung.', status='WORKING', coverage='NONE'),
                                              assess('Panadol là thuốc gì?'), router.MED_LOOKUP)
    assert answer.text == 'Nội dung.' and not answer.display_blocks


# -- 14. Uncertainty: empty fields carry no doubt; a later explicit answer supersedes an earlier doubt -------
def test_uncertain_flags_on_empty_fields_are_cleared_without_source_wording():
    med, decisions = check(Medication(name_raw='Alpha', strength_raw='5mg', evidence_text='Alpha 5mg',
                                      uncertain_fields=['dose_raw', 'frequency_raw']))
    assert med.uncertain_fields == [] and ('uncertain_fields', 'cleared', 'uncertain_without_value') in actions(decisions)
    assert M.details_not_recorded(decisions) is None


def test_a_stated_value_marked_uncertain_is_kept():
    med, _ = check(Medication(name_raw='Alpha', strength_raw='5mg', evidence_text='Alpha 5mg', uncertain_fields=['strength_raw']))
    assert med.uncertain_fields == ['strength_raw']


def test_uncertainty_wording_keeps_flags():
    text = 'Có lẽ tôi dùng Alpha, không nhớ hàm lượng'
    med, _ = check(Medication(name_raw='Alpha', uncertainty_raw='Có lẽ', evidence_text=text, uncertain_fields=['strength_raw']))
    assert {'strength_raw', 'name_raw'} <= set(med.uncertain_fields)


def _two_turns(first, second, texts):
    repo = FakeCore()
    bot = Chatbot(repo, MockProvider([scripted(first), scripted(second)]))
    start = bot.start()
    reply = bot.send(start.workflow_id, texts[0], expected_revision=start.revision)
    reply = bot.send(reply.workflow_id, texts[1], expected_revision=reply.revision)
    rows = [r for r in repo.tables['medication_entry_versions'].values()]
    return reply, max(rows, key=lambda r: r['created_at'] if 'created_at' in r else 0)['medication_fields'], rows


def test_correction_in_a_later_turn_supersedes_the_earlier_doubt_about_that_field():
    first = Medication(name_raw='Alpha', uncertainty_raw='hình như', uncertain_fields=['name_raw'], evidence_text='hình như là Alpha')
    second = Medication(name_raw='Alphamin', strength_raw='5mg', evidence_text='tên đúng là Alphamin 5mg')
    reply, fields, rows = _two_turns(first, second, ['hình như là Alpha', 'tên đúng là Alphamin 5mg'])
    latest = rows[-1]['medication_fields']
    assert latest['name_raw'] == 'Alphamin' and latest['strength_raw'] == '5mg'
    assert 'name_raw' not in latest['uncertain_fields']
    assert latest['uncertainty_raw'] == 'hình như'  # the user's own doubt wording is never erased
    assert all(r['confirmed_at'] is None for r in rows)


def test_a_later_turn_that_does_not_restate_a_field_keeps_its_doubt():
    first = Medication(name_raw='Alpha', uncertainty_raw='hình như', uncertain_fields=['name_raw'], evidence_text='hình như là Alpha')
    second = Medication(strength_raw='5mg', evidence_text='5mg')
    _, _, rows = _two_turns(first, second, ['hình như là Alpha', '5mg'])
    latest = rows[-1]['medication_fields']
    assert latest['strength_raw'] == '5mg' and 'name_raw' in latest['uncertain_fields']


# -- 15. Adversarial extraction: certainty, negation scope, previous use, missing information ----------------
def test_multiple_medications_keep_their_own_certainty():
    text = 'Tôi uống Alpha 500mg, có lẽ cả Beta nữa'
    value = validate_understanding(Understanding(medications=[
        Medication(name_raw='Alpha', strength_raw='500mg', evidence_text='Tôi uống Alpha 500mg'),
        Medication(name_raw='Beta', uncertainty_raw='có lẽ', evidence_text='có lẽ cả Beta')]), text, [])
    alpha, beta = value.medications
    assert alpha.uncertain_fields == [] and alpha.uncertainty_raw is None and 'name_raw' in beta.uncertain_fields


def test_certainty_from_another_medication_is_refused():
    text = 'Tôi uống Alpha 500mg, có lẽ cả Beta nữa'
    with pytest.raises(EvidenceError):
        validate_understanding(Understanding(medications=[
            Medication(name_raw='Alpha', strength_raw='500mg', uncertainty_raw='có lẽ', evidence_text='Tôi uống Alpha 500mg'),
            Medication(name_raw='Beta', evidence_text='có lẽ cả Beta')]), text, [])


def test_negation_scoped_to_its_own_clause():
    text = 'Tôi không uống Alpha nữa, giờ uống Beta 75mg'
    value = validate_understanding(Understanding(medications=[
        Medication(name_raw='Alpha', negation_raw='không uống', evidence_text='Tôi không uống Alpha nữa'),
        Medication(name_raw='Beta', strength_raw='75mg', evidence_text='giờ uống Beta 75mg')]), text, [])
    assert value.medications[0].negation_raw == 'không uống' and value.medications[1].negation_raw is None


@pytest.mark.parametrize('meds', [
    [Medication(name_raw='Alpha', evidence_text='Tôi không uống Alpha nữa'),
     Medication(name_raw='Beta', strength_raw='75mg', negation_raw='không uống', evidence_text='giờ uống Beta 75mg')],
    [Medication(name_raw='Alpha', evidence_text='Alpha'),
     Medication(name_raw='Beta', strength_raw='75mg', evidence_text='giờ uống Beta 75mg')],
], ids=['negation_moved_to_other_medication', 'negation_omitted'])
def test_negation_across_clauses_is_never_misassigned(meds):
    with pytest.raises(EvidenceError):
        validate_understanding(Understanding(medications=meds), 'Tôi không uống Alpha nữa, giờ uống Beta 75mg', [])


@pytest.mark.parametrize('text,evidence', [
    ('Trước đây tôi dùng Alpha, giờ chuyển sang Beta 5mg', 'Trước đây tôi dùng Alpha'),
    ('Tôi uống Alpha rồi đổi sang Beta 5mg', 'Tôi uống Alpha'),
    ('Tôi từng uống Alpha', 'Tôi từng uống Alpha'),
])
def test_previous_use_is_flagged_never_turned_into_a_negation(text, evidence):
    decisions = []
    med = validate_medication(Medication(name_raw='Alpha', evidence_text=evidence), text, decisions, 0)
    assert med.negation_raw is None and 'negation_raw' in med.uncertain_fields
    assert 'Alpha' in M.details_not_recorded(decisions)


@pytest.mark.parametrize('text', ['Tôi uống Alpha 50mg', 'Trước đây tôi dùng Alpha, giờ vẫn dùng', 'Tôi đổi sang Alpha 5mg'])
def test_current_use_is_not_flagged(text):
    med, decisions = check(Medication(name_raw='Alpha', evidence_text=text), text)
    assert 'negation_raw' not in med.uncertain_fields and not [d for d in decisions if d['action'] == 'flagged']


def test_previous_use_notice_reaches_the_user_and_the_draft_stays_unconfirmed():
    text = 'Trước đây tôi dùng Alpha 50mg viên nén, giờ chuyển sang Beta 5mg viên nén'
    meds = [Medication(name_raw='Alpha', strength_raw='50mg', dosage_form_raw='viên nén', evidence_text='Trước đây tôi dùng Alpha 50mg viên nén'),
            Medication(name_raw='Beta', strength_raw='5mg', dosage_form_raw='viên nén', evidence_text='giờ chuyển sang Beta 5mg viên nén')]
    repo = FakeCore()
    bot = Chatbot(repo, MockProvider([scripted(*meds)]))
    start = bot.start()
    reply = bot.send(start.workflow_id, text, expected_revision=start.revision)
    assert M.CURRENT_USE_UNCLEAR.format(names='Alpha') in reply.text
    assert all(r['confirmed_at'] is None for r in repo.tables['medication_entry_versions'].values())


@pytest.mark.parametrize('med,text', [
    (Medication(name_raw='Paracetamol', evidence_text='Tôi uống thuốc giảm đau'), 'Tôi uống thuốc giảm đau'),
    (Medication(name_raw='Alpha', strength_raw='500mg', evidence_text='Tôi uống Alpha'), 'Tôi uống Alpha'),
])
def test_missing_information_is_never_invented(med, text):
    with pytest.raises(EvidenceError):
        validate_understanding(Understanding(medications=[med]), text, [])


def test_an_empty_model_medication_is_dropped_and_the_user_is_asked():
    text = 'Tôi đang dùng Alpha 10mg, Beta 75mg và Gamma 625mg'
    bot = Chatbot(FakeCore(), MockProvider([scripted(Medication(evidence_text=text))]))
    start = bot.start()
    reply = bot.send(start.workflow_id, text, expected_revision=start.revision)
    assert reply.state == 'CLARIFYING' and not reply.handoff


def test_ambiguous_name_is_kept_as_typed_and_marked_uncertain():
    text = 'Tôi uống thuốc gì đó màu trắng buổi sáng'
    value = validate_understanding(Understanding(medications=[
        Medication(name_raw='thuốc gì đó màu trắng', uncertainty_raw='gì đó', evidence_text=text)]), text, [])
    assert value.medications[0].name_raw == 'thuốc gì đó màu trắng' and 'name_raw' in value.medications[0].uncertain_fields


def test_a_name_correction_with_several_entries_asks_which_one():
    text = 'Tôi uống Alpha 5mg viên nén và Beta 10mg viên nén'
    meds = [Medication(name_raw='Alpha', strength_raw='5mg', dosage_form_raw='viên nén', evidence_text='Tôi uống Alpha 5mg viên nén'),
            Medication(name_raw='Beta', strength_raw='10mg', dosage_form_raw='viên nén', evidence_text='Beta 10mg viên nén')]
    fix = Medication(name_raw='Gamma', evidence_text='Gamma')
    repo = FakeCore()
    bot = Chatbot(repo, MockProvider([scripted(*meds), scripted(fix)]))
    start = bot.start()
    reply = bot.send(start.workflow_id, text, expected_revision=start.revision)
    reply = bot.send(reply.workflow_id, 'nhầm, là Gamma', expected_revision=reply.revision)
    names = sorted(r['medication_fields']['name_raw'] for r in repo.tables['medication_entry_versions'].values())
    assert M.WHICH_ENTRY_TO_EDIT in reply.text and names == ['Alpha', 'Beta']


@pytest.mark.parametrize('text,corrects', [('nhầm, là Gamma', True), ('tôi ghi nhầm, tên đúng là Gamma', True),
                                           ('không phải Alpha mà là Gamma', True),
                                           ('Tôi uống thêm Gamma nhằm giảm đau', False), ('Tôi uống thêm Gamma', False)])
def test_correction_wording_targets_the_single_entry_only_when_it_is_a_correction(text, corrects):
    rows = [{'id': 'r1', 'medication_fields': {'name_raw': 'Alpha'}}]
    updates = Chatbot._targets(None, text, [Medication(name_raw='Gamma', evidence_text='Gamma')], rows)
    assert (updates == {0: updates.get(0)} and 0 in updates) is corrects


def _chained(source, *spans):
    return Understanding(medications=[Medication(name_raw=n, strength_raw=s, dose_raw='1 viên', evidence_text=e)
                                      for n, s, e in spans])


def test_three_medicines_quoted_as_a_chain_each_keep_only_their_own_words():
    """G8.6B: 'A, B' + 'B và C' + 'C'. The recorded R21 refusal: freeing B is what makes A separable."""
    source = 'Tôi đang uống Clopida 75mg sáng 1 viên, Ometift 20mg tối 1 viên và Norvasc 5mg sáng 1 viên'
    value = _chained(source, ('Clopida', '75mg', 'Tôi đang uống Clopida 75mg sáng 1 viên, Ometift 20mg tối 1 viên'),
                     ('Ometift', '20mg', 'Ometift 20mg tối 1 viên và Norvasc 5mg sáng 1 viên'),
                     ('Norvasc', '5mg', 'Norvasc 5mg sáng 1 viên'))
    kept = validate_understanding(align_medication_evidence(value, source), source).medications
    assert [m.evidence_text for m in kept] == ['Tôi đang uống Clopida 75mg sáng 1 viên', 'Ometift 20mg tối 1 viên',
                                               'Norvasc 5mg sáng 1 viên']


def test_a_chain_with_a_value_from_another_medicine_is_still_refused():
    source = 'Tôi đang uống Clopida 75mg sáng 1 viên, Ometift 20mg tối 1 viên và Norvasc 5mg sáng 1 viên'
    value = _chained(source, ('Clopida', '20mg', 'Tôi đang uống Clopida 75mg sáng 1 viên, Ometift 20mg tối 1 viên'),
                     ('Ometift', '20mg', 'Ometift 20mg tối 1 viên và Norvasc 5mg sáng 1 viên'),
                     ('Norvasc', '5mg', 'Norvasc 5mg sáng 1 viên'))
    with pytest.raises(EvidenceError):
        validate_understanding(align_medication_evidence(value, source), source)
