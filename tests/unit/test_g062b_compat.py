"""G6.2B: model-independent multi-turn compatibility (restated recorded values, record-request markers,
naming replies). Scripted model outputs; no Ollama."""
import json
from pathlib import Path

import pytest

from module1_intake.nlp.dialogue_management.manager import Chatbot
from module1_intake.nlp.models import Administration, Intent, IntentCandidate, Medication, Understanding
from module1_intake.nlp.presentation import messages_vi as M
from module1_intake.nlp.understanding.providers import InferenceError, MockProvider, understand
from module1_intake.nlp.understanding.validation import EvidenceError, drop_restated_values, validate_understanding
from tests.unit.test_nlp import FakeCore

FIXTURE = json.loads((Path(__file__).resolve().parents[1] / 'fixtures/g062b/regression_cases.json').read_text(encoding='utf-8'))


@pytest.fixture(autouse=True)
def _inference_path(monkeypatch):
    """These cases test validation of MODEL output for replies; G6.4 answers a bare strength/form reply without
    inference (manager.slot_reply, tested in test_g064_status_identity), so it is disabled here."""
    monkeypatch.setattr('module1_intake.nlp.dialogue_management.manager.slot_reply', lambda *args: None)


def _med(spec):
    spec = dict(spec)
    admins = [Administration(**a) for a in spec.pop('administrations', [])]
    return Medication(administrations=admins, **spec)


def _scripted(*specs, intents=None):
    return Understanding(medications=[_med(s) for s in specs], intents=intents or []).model_dump_json()


class Capturing(MockProvider):
    def __init__(self, responses):
        super().__init__(responses)
        self.contexts = []

    def infer(self, text, context):
        self.contexts.append(json.loads(json.dumps(context, default=str)))
        return super().infer(text, context)


def _two_turns(case):
    repo = FakeCore()
    provider = Capturing([_scripted(case['first_output']), _scripted(case['reply_output'])])
    bot = Chatbot(repo, provider)
    start = bot.start()
    first = bot.send(start.workflow_id, case['first'], expected_revision=start.revision)
    reply = bot.send(first.workflow_id, case['reply'], expected_revision=first.revision)
    return repo, bot, provider, first, reply


def _entries(repo, reply):
    workflow = repo._owned('workflow_instances', reply.workflow_id)
    return [repo._owned('medication_entry_versions', i)['medication_fields'] for i in workflow['context'].get('entry_version_ids', [])]


# -- restated recorded values -------------------------------------------------------------------------
@pytest.mark.parametrize('case', FIXTURE['restated_replies'], ids=lambda c: c['id'])
def test_a_reply_restating_the_recorded_entry_is_merged_into_it(case):
    repo, _, provider, first, reply = _two_turns(case)
    assert first.state == 'CLARIFYING'
    entries = _entries(repo, reply)
    assert len(entries) == 1
    for key, value in case['expect'].items():
        assert entries[0].get(key) == value
    assert M.EXTRACTION_REJECTED not in reply.text
    # The provider request is unchanged: no extra key is sent to any model.
    assert all(set(ctx) == {'entries', 'pending_question'} for ctx in provider.contexts)


@pytest.mark.parametrize('case', FIXTURE['refused_replies'], ids=lambda c: c['id'])
def test_values_that_are_not_restatements_are_still_refused(case):
    repo, _, _, first, reply = _two_turns(case)
    entries = _entries(repo, reply)
    assert M.EXTRACTION_REJECTED in reply.text
    assert len(entries) == 1 and entries[0] == _entries(repo, first)[0]  # Draft unchanged.


def test_drop_restated_values_rules():
    recorded = [{'name_raw': 'Lisinopril', 'strength_raw': '10mg', 'negation_raw': None}]
    restated = Understanding(medications=[Medication(name_raw='Lisinopril', strength_raw='10mg', dosage_form_raw='viên nén',
                                                     evidence_text='Tôi uống Lisinopril 10mg viên nén')])
    decisions = []
    value = drop_restated_values(restated, 'viên nén', recorded, decisions)
    med = value.medications[0]
    assert (med.name_raw, med.strength_raw, med.dosage_form_raw, med.evidence_text) == (None, None, 'viên nén', 'viên nén')
    assert {d['action'] for d in decisions} == {'restated', 'anchored'}
    assert M.details_not_recorded(decisions) is None  # Restated values are already recorded: no notice.
    validate_understanding(value, 'viên nén')
    # A value present in the current message is the user's own span and is kept.
    kept = drop_restated_values(Understanding(medications=[Medication(name_raw='Lisinopril', evidence_text='Lisinopril 20mg',
                                                                      strength_raw='20mg')]), 'Lisinopril 20mg', recorded)
    assert kept.medications[0].name_raw == 'Lisinopril'
    # Without recorded entries (single-turn) nothing changes and the unsupported value is refused.
    untouched = drop_restated_values(restated, 'viên nén', None)
    assert untouched is restated
    with pytest.raises(EvidenceError):
        validate_understanding(untouched, 'viên nén')


def test_two_medications_are_never_anchored_to_the_whole_message():
    recorded = [{'name_raw': 'Lisinopril'}]
    value = Understanding(medications=[
        Medication(name_raw='Lisinopril', strength_raw='10mg', evidence_text='Lisinopril 10mg'),
        Medication(name_raw='Losartan', evidence_text='Losartan')])
    out = drop_restated_values(value, '10mg', recorded)
    assert out.medications[0].evidence_text == 'Lisinopril 10mg'  # Not anchored: validation refuses it.
    with pytest.raises(EvidenceError):
        validate_understanding(out, '10mg')


def test_only_the_entry_being_asked_about_can_be_restated():
    rows = [{'id': 'a', 'medication_fields': {'name_raw': 'Alpha'}}, {'id': 'b', 'medication_fields': {'name_raw': 'Beta'}}]
    import module1_intake.nlp.dialogue_management.manager as manager
    original = manager.medication
    manager.medication = lambda row: Medication(name_raw=row['medication_fields']['name_raw'], evidence_text='x')
    try:
        chosen = Chatbot._restatable(rows, [{'field_key': 'strength_raw', 'target_id': 'b'}])
        assert [c['name_raw'] for c in chosen] == ['Beta']
        assert [c['name_raw'] for c in Chatbot._restatable(rows, [])] == ['Alpha', 'Beta']
        assert Chatbot._restatable([], []) is None
    finally:
        manager.medication = original


def test_single_turn_understand_is_unchanged_by_restatement_rule():
    provider = MockProvider([_scripted({'name_raw': 'Lisinopril', 'strength_raw': '10mg', 'evidence_text': 'Tôi uống Lisinopril 10mg'})])
    with pytest.raises(InferenceError):
        understand(provider, '10mg', {})


# -- record request markers ---------------------------------------------------------------------------
@pytest.mark.parametrize('case', FIXTURE['record_requests'], ids=lambda c: c['id'])
def test_truncated_record_request_marker_is_rebound_only_to_a_real_marker(case):
    text = case['text']
    value = Understanding(intents=[IntentCandidate(intent=Intent.ADD_MEDICATION, evidence_text=text,
                                                   record_request_raw=case['record_request_raw'])],
                          medications=[Medication(name_raw='Furosemide', strength_raw='40mg', evidence_text=text)])
    if case['accepted']:
        checked = validate_understanding(value, text)
        assert checked.intents[0].record_request_raw == case['rebound']
        assert checked.medications[0].name_raw == 'Furosemide'
    else:
        with pytest.raises(EvidenceError):
            validate_understanding(value, text)


# -- naming replies -----------------------------------------------------------------------------------
@pytest.mark.parametrize('case', FIXTURE['naming_replies'], ids=lambda c: c['id'])
def test_naming_reply_names_the_entry_being_asked_about(case):
    repo, _, _, first, reply = _two_turns(case)
    entries = _entries(repo, reply)
    # G9 (B015): "thuốc tiểu đường" is not a name, so it waits to be named instead of being an entry without one.
    waiting = [{'name_raw': t} for t in repo._owned('workflow_instances', reply.workflow_id)['context'].get('unread_medications', [])]
    entries = waiting + entries
    assert len(entries) == len(case['expect_entries'])
    for got, want in zip(entries, case['expect_entries']):
        for key, value in want.items():
            assert got.get(key) == value


def test_naming_wording_requires_a_pending_target():
    rows = [{'id': 'a', 'medication_fields': {'name_raw': 'thuốc tiểu đường'}}]
    med = [Medication(name_raw='Gliclazide', evidence_text='tên là Gliclazide')]
    assert Chatbot._targets(None, 'tên là Gliclazide', med, rows, pending_target='a') == {0: med[0]}
    assert Chatbot._targets(None, 'tên là Gliclazide', med, rows) == {}  # No pending question: a new entry.
    assert Chatbot._targets(None, 'thêm thuốc tên là Gliclazide', med, rows, pending_target='a') == {}


# -- medication identity (G6.2B finalization) ---------------------------------------------------------
def _flow(case):
    repo = FakeCore()
    provider = Capturing([_scripted(*case['first_outputs']), _scripted(case['reply_output'])])
    bot = Chatbot(repo, provider)
    start = bot.start()
    first = bot.send(start.workflow_id, case['first'], expected_revision=start.revision)
    reply = bot.send(first.workflow_id, case['reply'], expected_revision=first.revision)
    return repo, first, reply


@pytest.mark.parametrize('case', FIXTURE['identity_replies'], ids=lambda c: c['id'])
def test_no_value_moves_between_medications(case):
    repo, first, reply = _flow(case)
    before, after = _entries(repo, first), _entries(repo, reply)
    assert first.state == 'CLARIFYING'
    if case['accepted']:
        assert M.EXTRACTION_REJECTED not in reply.text
        assert len(after) == len(case['expect_entries'])
        for got, want in zip(after, case['expect_entries']):
            for key, value in want.items():
                assert got.get(key) == value
    else:
        assert M.EXTRACTION_REJECTED in reply.text
        assert after == before  # Nothing merged, moved or created.


def test_restated_values_must_all_belong_to_one_entry():
    recorded = [{'name_raw': 'Lisinopril', 'strength_raw': '10mg'}, {'name_raw': 'Metformin', 'strength_raw': '500mg'}]
    mixed = Understanding(medications=[Medication(name_raw='Lisinopril', strength_raw='500mg', dose_raw='1 viên',
                                                  evidence_text='Lisinopril 500mg 1 viên')])
    decisions = []
    out = drop_restated_values(mixed, '1 viên', recorded, decisions)
    assert out is mixed and decisions == []  # Name of one entry + strength of another: nothing removed.
    with pytest.raises(EvidenceError):
        validate_understanding(out, '1 viên')
    # A medication named in the current message never loses a value to (or takes one from) another entry.
    other = Understanding(medications=[Medication(name_raw='Losartan', strength_raw='10mg', evidence_text='Losartan 10mg')])
    assert drop_restated_values(other, 'Losartan buổi sáng', recorded) is other
    # The same entry's own values are removed together.
    same = drop_restated_values(Understanding(medications=[Medication(name_raw='Metformin', strength_raw='500mg', dose_raw='1 viên',
                                                                      evidence_text='Metformin 500mg 1 viên')]), '1 viên', recorded)
    assert (same.medications[0].name_raw, same.medications[0].strength_raw, same.medications[0].dose_raw) == (None, None, '1 viên')


def test_restatement_keeps_uncertainty_of_the_new_value_and_never_touches_flags():
    recorded = [{'name_raw': 'Lisinopril', 'uncertainty_raw': None}]
    value = Understanding(medications=[Medication(name_raw='Lisinopril', strength_raw='10mg', uncertainty_raw='hình như',
                                                  uncertain_fields=['name_raw', 'strength_raw'],
                                                  evidence_text='Lisinopril hình như 10mg')])
    out = drop_restated_values(value, 'hình như 10mg', recorded).medications[0]
    assert out.name_raw is None and out.strength_raw == '10mg' and out.uncertainty_raw == 'hình như'
    assert out.uncertain_fields == ['strength_raw']  # Only the removed field's flag is cleared.
    validate_understanding(Understanding(medications=[out]), 'hình như 10mg')


def test_naming_never_renames_an_entry_that_has_a_medication_name():
    rows = [{'id': 'a', 'medication_fields': {'name_raw': 'Lisinopril'}},
            {'id': 'b', 'medication_fields': {'name_raw': 'viên màu trắng'}}]
    med = [Medication(name_raw='Losartan', evidence_text='tên là Losartan')]
    assert Chatbot._targets(None, 'tên là Losartan', med, rows, pending_target='a') == {}
    assert Chatbot._targets(None, 'tên là Losartan', med, rows, pending_target='b') == {1: med[0]}
