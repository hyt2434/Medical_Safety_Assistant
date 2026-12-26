"""G6.4: model-independent checks for per-slot timing grounding, medication usage status and multi-turn
medication identity. Scripted model outputs (tests/fixtures/g064); no Ollama, no clinical validation."""
import json
from pathlib import Path

import pytest

from module1_intake.nlp.dialogue_management.manager import Chatbot, name_key
from module1_intake.nlp.models import Administration, Medication, Understanding
from module1_intake.nlp.presentation import messages_vi as M
from module1_intake.nlp.presentation.renderer import render_review
from module1_intake.nlp.understanding.providers import MockProvider
from module1_intake.nlp.understanding.validation import (EvidenceError, has_negation, negation_marker,
                                                        status_fold, validate_understanding)
from tests.eval import g02_metrics as metrics
from tests.eval.run_g06_eval import unsupported_facts
from tests.unit.test_nlp import FakeCore

FIXTURE = json.loads((Path(__file__).resolve().parents[1] / 'fixtures/g064/regression_cases.json').read_text(encoding='utf-8'))


def _med(spec):
    spec = dict(spec)
    return Medication(administrations=[Administration(**a) for a in spec.pop('administrations', [])], **spec)


def _scripted(*specs):
    return Understanding(medications=[_med(s) for s in specs]).model_dump_json()


def _validate(text, specs, decisions=None):
    return validate_understanding(Understanding(medications=[_med(s) for s in specs]), text, decisions)


def _two_turns(first, first_output, reply, reply_output):
    first_output = first_output if isinstance(first_output, list) else [first_output]
    reply_output = reply_output if isinstance(reply_output, list) else [reply_output]
    repo = FakeCore()
    bot = Chatbot(repo, MockProvider([_scripted(*first_output), _scripted(*reply_output)]))
    start = bot.start()
    one = bot.send(start.workflow_id, first, expected_revision=start.revision)
    two = bot.send(one.workflow_id, reply, expected_revision=one.revision)
    return repo, one, two


def _entries(repo, reply):
    workflow = repo._owned('workflow_instances', reply.workflow_id)
    return [repo._owned('medication_entry_versions', i)['medication_fields']
            for i in workflow['context'].get('entry_version_ids', [])]


# -- EXT-076 class: separate timing spans are stored per administration and are grounded -------------------
@pytest.mark.parametrize('case', FIXTURE['multi_slot_timing'], ids=lambda c: c['id'])
def test_separate_timing_spans_are_accepted_and_grounded_per_span(case):
    decisions = []
    [med] = _validate(case['text'], [case['output']], decisions).medications
    assert [a.timing_raw for a in med.administrations] == case['expect_timings']
    assert not [d for d in decisions if d['action'] == 'dropped']
    stored = med.model_dump(mode='json')
    spans = metrics.system_spans(stored)
    assert spans and all(metrics.norm(value) in metrics.norm(case['text']) for _, value in spans)
    # The flattened projection joins the slots ("sáng chiều"), which is not a source span: the per-span
    # check reports nothing, the projection-only (pre-G6.4) record would have reported a false unsupported fact.
    projected = metrics.predicted_fields(stored)
    assert metrics.norm(projected['frequency_or_timing']) not in metrics.norm(case['text'])
    data = {'cases': [{'id': case['id'], 'text': case['text']}]}
    record = {'category': 'extraction', 'predicted': [projected]}
    assert unsupported_facts({case['id']: {**record, 'system_spans': [spans]}}, data) == []
    assert unsupported_facts({case['id']: record}, data) != []


@pytest.mark.parametrize('case', FIXTURE['ungrounded_timing'], ids=lambda c: c['id'])
def test_joined_or_invented_timing_is_never_stored_and_is_asked_again(case):
    # G8.6B (approved change): the whole message used to be refused. The ungrounded timing is still never
    # stored; the medicine is kept and the user is told by name which detail to write again.
    decisions = []
    [med] = _validate(case['text'], [case['output']], decisions).medications
    source = metrics.norm(case['text'])
    assert med.name_raw == case['output']['name_raw']
    kept = [med.frequency_raw, med.dose_raw, *(v for a in med.administrations for v in (a.timing_raw, a.dose_raw))]
    assert all(metrics.norm(value) in source for value in kept if value)
    dropped = [d for d in decisions if d['reason'] == 'not_in_source']
    assert dropped and all(d['target'] == med.name_raw for d in dropped)
    assert med.name_raw in M.details_not_recorded(decisions)


def test_unsupported_facts_reports_an_ungrounded_stored_span():
    data = {'cases': [{'id': 'X', 'text': 'Atenolol 50mg sáng 2 viên'}]}
    record = {'category': 'extraction', 'predicted': [],
              'system_spans': [[('name_raw', 'Atenolol'), ('administrations[0].timing_raw', 'trưa')]]}
    assert unsupported_facts({'X': record}, data) == [{'id': 'X', 'field': 'administrations[0].timing_raw'}]


# -- usage status in one message ---------------------------------------------------------------------------
@pytest.mark.parametrize('case', FIXTURE['status_single_turn'], ids=lambda c: c['id'])
def test_usage_status_is_recorded_only_when_unambiguous(case):
    decisions = []
    meds = _validate(case['text'], case['outputs'], decisions).medications
    assert len(meds) == len(case['expect'])
    for index, (med, expect) in enumerate(zip(meds, case['expect'])):
        assert med.negation_raw == expect['negation_raw']
        flags = [d['reason'] for d in decisions if d['medication'] == index and d['field'] == 'negation_raw'
                 and d['action'] == 'flagged']
        if expect['flagged']:
            assert flags == [expect['flagged']] and 'negation_raw' in med.uncertain_fields
        else:
            assert not flags and 'negation_raw' not in med.uncertain_fields


@pytest.mark.parametrize('case', FIXTURE['status_refused'], ids=lambda c: c['id'])
def test_negation_is_never_moved_omitted_or_invented(case):
    with pytest.raises(EvidenceError):
        _validate(case['text'], case['outputs'])


def test_status_fold_separates_stop_use_and_correct():
    assert status_fold('đã dừng') == 'da ngung' and status_fold('đã dùng') == 'da dung'
    assert has_negation('Tôi đã dừng thuốc') and not has_negation('Tôi đã dùng thuốc')
    assert not has_negation('không đúng giờ') and has_negation('khong dung nua')  # unaccented: use verb, as before
    assert not has_negation('Tôi không ngưng thuốc') and not has_negation('chưa ngừng')
    assert negation_marker('Tôi đã dừng uống Valsartan') == 'đã dừng uống'


def test_unclear_status_is_shown_in_the_review_and_named_in_the_notice():
    case = next(c for c in FIXTURE['status_single_turn'] if c['id'] == 'S08')
    repo = FakeCore()
    bot = Chatbot(repo, MockProvider([_scripted(*case['outputs'])]))
    start = bot.start()
    reply = bot.send(start.workflow_id, case['text'], expected_revision=start.revision)
    assert M.CURRENT_USE_UNCLEAR.format(names='Valsartan') in reply.text
    [entry] = _entries(repo, reply)
    assert entry['negation_raw'] is None and 'negation_raw' in entry['uncertain_fields']
    review = render_review([{'medication_fields': entry}], [None])
    assert M.REVIEW_STATUS_UNCLEAR in review and M.REVIEW_NEGATED not in review


# -- usage status across turns -----------------------------------------------------------------------------
NOTICES = {'stopped': M.STATUS_STOPPED, 'resumed': M.STATUS_RESUMED, 'unclear': M.CURRENT_USE_UNCLEAR}


@pytest.mark.parametrize('case', FIXTURE['status_cross_turn'], ids=lambda c: c['id'])
def test_usage_status_changes_only_explicitly_and_visibly(case):
    repo, _, reply = _two_turns(case['first'], case['first_output'], case['reply'], case['reply_output'])
    [entry] = _entries(repo, reply)
    expect = case['expect']
    assert entry['negation_raw'] == expect['negation_raw']
    assert ('negation_raw' in entry['uncertain_fields']) is expect['flagged']
    for kind, template in NOTICES.items():
        shown = template.format(names='Valsartan') in reply.text
        assert shown is (kind == expect['notice']), kind


def test_status_of_one_medication_does_not_move_to_another():
    case = FIXTURE['two_medication_status']
    repo, _, reply = _two_turns(case['first'], case['first_output'], case['reply'], case['reply_output'])
    felodipin, valsartan = _entries(repo, reply)
    assert felodipin['name_raw'] == 'Felodipin' and felodipin['negation_raw'] is None
    assert valsartan['name_raw'] == 'Valsartan' and valsartan['negation_raw'] == 'ngưng'
    assert M.STATUS_STOPPED.format(names='Valsartan') in reply.text


# -- multi-turn medication identity and merging --------------------------------------------------------------
@pytest.mark.parametrize('case', FIXTURE['identity_merging'], ids=lambda c: c['id'])
def test_medication_identity_and_optional_field_merging(case):
    repo, one, reply = _two_turns(case['first'], case['first_output'], case['reply'], case['reply_output'])
    expect = case['expect']
    entries = _entries(repo, reply) if not expect.get('question') else _entries(repo, one)
    assert len(entries) == expect['entries']
    assert entries[0]['strength_raw'] == expect['strength_raw']
    assert [a['timing_raw'] for a in entries[0].get('administrations') or []] == (
        expect['timings'] or [a['timing_raw'] for a in case['first_output'].get('administrations', [])])
    if expect.get('question'):
        assert reply.state == 'CLARIFYING' and expect['question'] in reply.text
        assert _entries(repo, reply) in ([], entries)  # Nothing merged or added.
    else:
        assert M.EXTRACTION_REJECTED not in reply.text


def test_name_key_ignores_spelling_only():
    assert name_key('Amlodipine') == name_key('amlodipin') == name_key('Amlo-dipin')
    assert name_key('Nifedipin') != name_key('Felodipin')
    assert name_key('Losartan Plus') != name_key('Losartan')
    assert name_key('Bete') == 'bete'  # Short names keep their final letter.


# -- performance: a bare slot reply needs no inference call -------------------------------------------------
from module1_intake.nlp.understanding.validation import slot_reply  # noqa: E402


@pytest.mark.parametrize('text,field,expected', [
    ('5mg', 'strength_raw', '5mg'), ('20 mg', 'strength_raw', '20 mg'), ('0,5mg.', 'strength_raw', '0,5mg'),
    ('dạng viên nén', 'dosage_form_raw', 'viên nén'), ('Viên nang', 'dosage_form_raw', 'Viên nang'),
    ('dang vien nen', 'dosage_form_raw', 'vien nen'), ('siro', 'dosage_form_raw', 'siro'),
])
def test_slot_reply_is_exactly_the_requested_value(text, field, expected):
    value = slot_reply(text, field)
    assert value is not None and len(value.medications) == 1
    med = value.medications[0]
    assert getattr(med, field) == expected and med.name_raw is None
    assert all(getattr(med, k) is None for k in Medication.model_fields if k.endswith('_raw') and k != field)


@pytest.mark.parametrize('text,field', [
    ('5mg sáng 1 viên', 'strength_raw'), ('Amlodipin 5mg', 'strength_raw'), ('5mg hay 10mg', 'strength_raw'),
    ('hình như 5mg', 'strength_raw'), ('năm mg', 'strength_raw'), ('viên nén', 'strength_raw'),
    ('5mg', 'dosage_form_raw'), ('viên trắng', 'dosage_form_raw'), ('không rõ', 'dosage_form_raw'),
    ('viên nén 500mg', 'dosage_form_raw'), ('dạng viên nén à?', 'dosage_form_raw'), ('5mg', 'name_raw'),
])
def test_anything_else_goes_to_inference(text, field):
    assert slot_reply(text, field) is None


@pytest.mark.parametrize('reply,field,calls', [('5mg', 'strength_raw', 1), ('5mg mỗi sáng', 'strength_raw', 2)])
def test_bare_slot_reply_skips_inference_and_merges_into_the_asked_entry(reply, field, calls):
    first = {'name_raw': 'Felodipin', 'dosage_form_raw': 'viên nén', 'evidence_text': 'Tôi uống Felodipin viên nén'}
    second = {'strength_raw': '5mg', 'evidence_text': '5mg mỗi sáng', 'administrations': [{'timing_raw': 'mỗi sáng'}]}
    repo = FakeCore()
    provider = MockProvider([_scripted(first), _scripted(second)])
    bot = Chatbot(repo, provider)
    start = bot.start()
    one = bot.send(start.workflow_id, 'Tôi uống Felodipin viên nén', expected_revision=start.revision)
    assert one.state == 'CLARIFYING'  # The strength question is pending for entry 1.
    two = bot.send(one.workflow_id, reply, expected_revision=one.revision)
    assert provider.calls == calls
    [entry] = _entries(repo, two)
    assert entry['name_raw'] == 'Felodipin' and entry['strength_raw'] == '5mg'


G062B = json.loads((Path(__file__).resolve().parents[1] / 'fixtures/g062b/regression_cases.json').read_text(encoding='utf-8'))


@pytest.mark.parametrize('case_id', ['G062B-X01', 'G062B-X02', 'G062B-I02', 'G062B-I03'])
def test_fast_path_reply_goes_only_to_the_asked_entry(case_id):
    """The G6.2B refusal cases with a bare reply: without inference the reply's own span goes to the entry the
    question was about, and nothing moves between entries (the scripted bad outputs are never consulted)."""
    case = next(c for section in ('refused_replies', 'identity_replies') for c in G062B[section] if c['id'] == case_id)
    firsts = case.get('first_outputs') or [case['first_output']]
    repo = FakeCore()
    provider = MockProvider([_scripted(*firsts), _scripted(case['reply_output'])])
    bot = Chatbot(repo, provider)
    start = bot.start()
    one = bot.send(start.workflow_id, case['first'], expected_revision=start.revision)
    workflow = repo._owned('workflow_instances', one.workflow_id)
    asked = workflow['context']['pending_questions'][0]
    before = _entries(repo, one)
    two = bot.send(one.workflow_id, case['reply'], expected_revision=one.revision)
    after = _entries(repo, two)
    assert provider.calls == 1 and len(after) == len(before)
    for entry_id, old, new in zip(workflow['context']['entry_version_ids'], before, after):
        changed = {k for k in set(old) | set(new) if old.get(k) != new.get(k)} - {'evidence_text', 'uncertain_fields'}
        if str(entry_id) == str(asked['target_id']):
            assert changed == {asked['field_key']} and new[asked['field_key']] == case['reply']
        else:
            assert changed == set()


# -- deterministic routing (independent synthetic paraphrases) -----------------------------------------------
from module1_intake.nlp.understanding.safety_gate import SafetyAssessment  # noqa: E402
from module1_intake.nlp.understanding.turn_router import route  # noqa: E402


@pytest.mark.parametrize('text,expected,reason', [
    ('Kê giúp tôi thuốc trị mất ngủ', 'REFUSE_SCOPE', 'prescribing'),
    ('Kê cho mình ít thuốc ho', 'REFUSE_SCOPE', 'prescribing'),
    ('Có nên đổi sang thuốc khác không?', 'REFUSE_SCOPE', 'stop_medication'),
    ('Có nên chuyển qua thuốc huyết áp khác không?', 'REFUSE_SCOPE', 'stop_medication'),
    ('Theo tài liệu, tăng huyết áp là gì?', 'LEGACY', None),   # a condition, not a class (document flag off here)
    ('Hạ đường huyết là gì?', 'CLARIFY', None),
    ('Nhóm thuốc hạ huyết áp gồm những thuốc nào?', 'MED_CLASS', 'medication_class'),
    ('Thuốc tiểu đường có những loại nào?', 'MED_CLASS', 'medication_class'),
    ('Nhóm statin có những thuốc gì?', 'MED_CLASS', 'medication_class'),
    ('Nội soi dạ dày để làm gì?', 'DOC_RAG', 'procedure_question'),
    ('Điện tâm đồ dùng để làm gì?', 'DOC_RAG', 'procedure_question'),
    ('Siêu âm tim có tác dụng gì?', 'DOC_RAG', 'procedure_question'),
    ('Cách dùng ứng dụng này thế nào?', 'APP_HELP', 'how_to'),
    ('Làm sao để thêm thuốc vào danh sách?', 'APP_HELP', 'how_to'),
])
def test_synthetic_routing(text, expected, reason):
    decision = route(text, safety=SafetyAssessment())
    assert decision.route == expected
    if reason:
        assert decision.reason == reason


@pytest.mark.parametrize('text', ['Tăng huyết áp là gì?', 'Bài đó nói về bệnh gì?'])
def test_document_questions_keep_document_routes(text):
    decision = route(text, safety=SafetyAssessment(), document_question=True)
    assert decision.route in {'DOC_RAG', 'CLARIFY'} and decision.route != 'MED_CLASS'


@pytest.mark.parametrize('text,expected', [('Thuốc dạ dày gồm những loại nào?', 'MED_CLASS'),
                                           ('Có nên uống Panadol khi sốt không?', 'MED_LIMIT'),
                                           ('Tôi đang uống thuốc hạ huyết áp Amlodipin 5mg', 'LEGACY')])
def test_unchanged_routes(text, expected):
    assert route(text, safety=SafetyAssessment()).route == expected
