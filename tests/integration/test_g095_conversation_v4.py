"""G9.5 on real PostgreSQL and the real catalogue: everyday talk beside the medication workflow.

Opt-in (MODULE2_TEST_DSN). The provider refuses every call: what is kept, asked and stored here needs no language model."""
from uuid import uuid4

import pytest

from module1_intake.nlp.interfaces.application import TurnRequest
from module1_intake.nlp.presentation import messages_vi as M
from module1_intake.nlp.understanding import turn_router as router
from tests.db_cleanup import isolated_core_owner
from tests.integration.test_g094_check_conversation_v4 import TWO, Patient, catalog, patient  # noqa: F401 (fixtures)
from tests.integration.test_module2_core import postgres_repo  # noqa: F401
from tests.integration.test_module3_real_e2e import ddinter  # noqa: F401


def test_a_talk_about_symptoms_stores_messages_and_nothing_else(patient):  # noqa: F811
    patient.say('Tôi bị ho từ hôm qua', 'Tôi buồn quá', 'Mẹ tôi bị đau đầu', 'Mẹ tôi đang uống Clopida 75mg')
    assert patient.count('medication_entry_versions') == 0 and patient.checks == 0
    assert patient.count('conversation_messages') >= 8
    assert 'Clopida' in patient.reply.assistant_message and 'mẹ bạn' in patient.reply.assistant_message


def test_a_symptom_leaves_the_list_and_its_confirmation_as_they_were(patient):  # noqa: F811
    patient.say(TWO)
    assert patient.reply.state == 'AWAITING_CONFIRMATION'
    patient.say('Tôi bị ho')
    assert patient.reply.route == router.HEALTH and patient.reply.state == 'AWAITING_CONFIRMATION'
    assert patient.names == ['Clopida', 'Ometift'] and patient.checks == 0 and patient.count('medication_entry_versions') == 2
    assert patient.say('xác nhận') and patient.reply.state == 'COMPLETED' and patient.checks == 1


def test_the_visit_question_after_a_check_is_answered_from_the_check(patient):  # noqa: F811
    patient.say(TWO, 'xác nhận')
    reply = patient.say('Có cần đi khám ngay không?')
    assert 'bác sĩ' in reply and M.HEALTH_WHAT.format(who='Bạn') not in reply and patient.checks == 1


@pytest.mark.parametrize('prepare', [(), ('Tôi bị ho',), (TWO,), (TWO, 'xác nhận'), ('Tôi hỏi cho mẹ tôi',)])
def test_an_emergency_is_answered_first_in_every_state(patient, prepare):  # noqa: F811
    patient.say(*prepare)
    before = patient.count('medication_entry_versions'), patient.checks
    patient.say('Tôi đang khó thở và đau ngực')
    assert patient.reply.route == router.EMERGENCY and patient.reply.next_action == 'SEEK_EMERGENCY_CARE'
    assert (patient.count('medication_entry_versions'), patient.checks) == before


def test_the_same_symptom_message_twice_gives_the_stored_answer(patient):  # noqa: F811
    request = patient.request('Tôi bị ho')
    first = patient.app().send(request)
    stored = patient.count('conversation_messages')
    assert patient.app().send(request) == first and patient.count('conversation_messages') == stored


def test_nothing_is_remembered_in_a_new_conversation_or_by_another_user(patient, ddinter, catalog):  # noqa: F811
    patient.say('Tôi bị ho', 'Coversyl là thuốc gì?')
    talk = patient.reply
    questions = ('Còn thuốc lúc nãy thì sao?', 'Có cần đi khám ngay không?')
    patient.new()
    for text in questions:
        reply = patient.say(text)
        assert 'Coversyl' not in reply and 'bị ho' not in reply
    with isolated_core_owner(patient.db) as owner:
        other = Patient(patient.db, owner, patient.values['dataset_build'], ddinter, catalog)
        for text in questions:
            reply = other.say(text)
            assert 'Coversyl' not in reply and 'bị ho' not in reply
        with pytest.raises((PermissionError, ValueError, LookupError)):  # Nor can the other user's conversation be opened.
            other.app().send(TurnRequest(workflow_id=talk.workflow_id, revision=talk.revision, text=questions[0], request_key=uuid4()))
    patient.reply = talk
    assert 'Coversyl' in patient.say(questions[0])


@pytest.mark.parametrize('text,name', [('Tôi còn uống vitamin nữa', 'vitamin'), ('tôi uống thêm dầu cá', 'dầu cá')])
def test_an_unnamed_supplement_beside_the_list_is_asked_about(patient, text, name):  # noqa: F811
    patient.say(TWO)
    reply = patient.say(text)
    assert name in reply.lower() and patient.names == ['Clopida', 'Ometift'] and patient.checks == 0


def test_a_possible_stop_is_asked_about_and_not_recorded(patient):  # noqa: F811
    patient.say(TWO)
    reply = patient.say('Tôi uống hết Ometift rồi')
    assert 'Ometift' in reply and '?' in reply and patient.checks == 0
    assert not [e for e in patient.reply.entries if e.medication.negation_raw]
