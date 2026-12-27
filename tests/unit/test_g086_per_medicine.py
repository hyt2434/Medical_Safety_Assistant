"""G8.6 B1: one unreadable medicine or detail no longer refuses the whole message, and never disappears silently."""
from functools import partial
import json
from types import SimpleNamespace

import pytest

from module1_intake.nlp.dialogue_management.manager import Chatbot
from module1_intake.nlp.models import Administration, Medication, Understanding
from module1_intake.nlp.presentation import messages_vi as M
from module1_intake.nlp.qa_pipeline.catalog import key
from module1_intake.nlp.understanding.per_medication import unread_names, validate_each
from module1_intake.nlp.understanding.providers import InferenceError, MockProvider, understand
from module1_intake.nlp.understanding.validation import (EvidenceError, align_medication_evidence, validate_medication,
                                                         validate_understanding)
from tests.unit.test_nlp import FakeCore, scripted, send

NAMES = {'alphaxon', 'betamin', 'gammaril', 'deltacor', 'milurit', 'alphaxon 40'}


def known(name):
    return key(name) in NAMES


def med(name, strength=None, form='viên nén', *, dose=None, timing=None, evidence, **extra):
    return Medication(name_raw=name, strength_raw=strength, dosage_form_raw=form, dose_raw=dose, evidence_text=evidence,
                      administrations=[Administration(timing_raw=timing, dose_raw=dose)] if timing else [], **extra)


def each(text, *meds):
    decisions = []
    value = align_medication_evidence(Understanding(medications=list(meds)), text)
    return validate_each(value, text, decisions, known).medications, decisions


def strict(text, *meds):
    return validate_understanding(align_medication_evidence(Understanding(medications=list(meds)), text), text)


def unread(decisions):
    return [d['target'] for d in decisions if d['action'] == 'unread']


def times(medicine):
    return [(a.timing_raw, a.dose_raw) for a in medicine.administrations]


# -- The recorded refusals -----------------------------------------------------------------------------------
FOUR = ('Mình dùng Alphaxon 50mg viên nén mỗi tối 1 viên, Betamin 5 5mg viên nén sáng 1 viên tối 1 viên, '
        'Gammaril 200mg viên nén ngày 2 lần và Deltacor 100mg viên nén sau ăn trưa 1 viên')


def test_four_medicines_quoted_as_one_sentence_are_each_read_from_their_own_words():
    meds = [med('Alphaxon', '50mg', dose='1 viên', timing='mỗi tối', evidence=FOUR),
            med('Betamin', '5mg', dose='1 viên', timing='sáng và tối', evidence=FOUR),  # The model's summary, not the user's words.
            med('Gammaril', '200mg', timing='ngày 2 lần', evidence=FOUR),
            med('Deltacor', '100mg', dose='1 viên', timing='sau ăn trưa', evidence=FOUR)]
    with pytest.raises(EvidenceError):
        strict(FOUR, *meds)
    kept, decisions = each(FOUR, *meds)
    assert [(m.name_raw, m.strength_raw) for m in kept] == [('Alphaxon', '50mg'), ('Betamin', '5mg'), ('Gammaril', '200mg'),
                                                            ('Deltacor', '100mg')]
    assert [times(m) for m in kept] == [[('mỗi tối', '1 viên')], [('sáng', '1 viên'), ('tối', '1 viên')], [],
                                        [('sau ăn trưa', '1 viên')]]
    assert kept[2].frequency_raw == 'ngày 2 lần' and not unread(decisions)
    assert M.details_not_recorded(decisions) is None
    assert all(m.evidence_text in FOUR for m in kept) and 'Betamin' not in kept[0].evidence_text


def test_a_repeated_strength_is_not_an_unread_detail():
    text = 'Mình dùng Alphaxon 5mg 5mg viên nén sáng 1 viên, Betamin 5mg viên nén trưa 1 viên'
    kept, decisions = each(text, med('Alphaxon', '5mg', dose='1 viên', timing='sáng', evidence=text),
                           med('Betamin', '5mg', dose='1 viên', timing='trưa', evidence=text))
    assert [m.name_raw for m in kept] == ['Alphaxon', 'Betamin'] and decisions == []


def test_a_name_misspelled_by_the_model_is_read_as_the_user_wrote_it():
    text = 'Thêm Milurit 200mg viên nén mỗi tối 1 viên'
    kept, _ = each(text, med('Militur', '200mg', dose='1 viên', timing='mỗi tối', evidence=text))
    assert kept[0].name_raw == 'Milurit'
    # Never the model's word, and never a user's word that is not a registered name or is plainly another one.
    for written in ('Mirulit', 'Betamin'):
        other = text.replace('Milurit', written)
        with pytest.raises(EvidenceError):
            each(other, med('Militur', '200mg', dose='1 viên', timing='mỗi tối', evidence=other))


# -- Details ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize('field, value', [('strength_raw', '500mg'), ('strength_raw', '5mg'), ('dosage_form_raw', 'viên nang'),
                                          ('route_raw', 'tiêm')])
def test_an_identity_detail_that_was_not_written_is_left_out_and_asked(field, value):
    text = 'Tôi đang uống Alphaxon 25mg viên nén'
    fields = {'strength_raw': '25mg', 'dosage_form_raw': 'viên nén', field: value}
    with pytest.raises(EvidenceError):  # "5mg" is not what "25mg" says.
        validate_understanding(Understanding(medications=[Medication(name_raw='Alphaxon', evidence_text=text, **fields)]), text)
    kept, decisions = each(text, Medication(name_raw='Alphaxon', evidence_text=text, **fields))
    assert kept[0].name_raw == 'Alphaxon' and getattr(kept[0], field) is None
    notice = M.details_not_recorded(decisions)
    assert 'Alphaxon' in notice and value not in notice and '25mg' not in notice


def test_strengths_swapped_between_two_medicines_are_asked_never_exchanged():
    text = 'Alphaxon 500mg sáng 1 viên và Betamin 20mg tối 1 viên'
    kept, decisions = each(text, med('Alphaxon', '20mg', None, dose='1 viên', timing='sáng', evidence=text),
                           med('Betamin', '500mg', None, dose='1 viên', timing='tối', evidence=text))
    assert [(m.name_raw, m.strength_raw) for m in kept] == [('Alphaxon', None), ('Betamin', None)]
    assert M.details_not_recorded(decisions).count('hàm lượng') == 2


def test_a_schedule_written_once_is_not_given_to_the_other_medicine_and_is_mentioned():
    text = 'Tôi uống Alphaxon 10mg và Betamin 5mg mỗi sáng 1 viên'
    kept, decisions = each(text, med('Alphaxon', '10mg', None, evidence=text),
                           med('Betamin', '5mg', None, dose='1 viên', timing='sáng', evidence=text))
    assert kept[0].dose_raw is None and kept[0].administrations == [] and times(kept[1]) == [('sáng', '1 viên')]
    assert 'Alphaxon' in M.details_not_recorded(decisions)


def test_a_detail_the_model_left_out_is_mentioned():
    text = 'Tôi uống Alphaxon 10mg 2 viên và Betamin 5mg'
    kept, decisions = each(text, med('Alphaxon', '10mg', None, evidence=text), med('Betamin', '5mg', None, evidence=text))
    assert len(kept) == 2 and kept[0].dose_raw is None
    assert 'liều mỗi lần của Alphaxon' in M.details_not_recorded(decisions)


@pytest.mark.parametrize('text, summary, expected, dose', [
    ('Alphaxon 5mg sáng 1 viên tối 2 viên', 'sáng và tối', [('sáng', '1 viên'), ('tối', '2 viên')], None),
    ('Tôi uống Alphaxon 5mg mỗi sáng 1 viên, tối 1 viên', 'sáng, tối', [('mỗi sáng', '1 viên'), ('tối', '1 viên')], '1 viên'),
])
def test_times_are_read_as_written(text, summary, expected, dose):
    value = validate_medication(med('Alphaxon', '5mg', None, dose='1 viên', timing=summary, evidence=text), text)
    assert times(value) == expected and value.dose_raw == dose


@pytest.mark.parametrize('text, summary', [
    ('Alphaxon 5mg sáng 1 viên', 'sáng và tối'),                  # a time the user never wrote
    ('Tôi uống Alphaxon 5mg sáng 1 viên', 'sáng và tối'),         # "Tôi" is not "tối"
    ('Alphaxon 5mg sáng 1 viên hoặc tối 1 viên', 'sáng và tối'),  # an alternative
    ('Alphaxon 5mg sáng 1 viên, trưa 1 viên, tối 1 viên', 'sáng và tối'),
    ('Alphaxon 5mg sáng 1 viên tối', 'sáng và tối')])
def test_a_summary_of_times_that_does_not_match_the_text_is_dropped(text, summary):
    decisions = []
    value = validate_medication(med('Alphaxon', '5mg', None, timing=summary, evidence=text), text, decisions)
    assert value.administrations == []
    assert any(d['action'] == 'dropped' for d in decisions)


# -- Medicines that cannot be read --------------------------------------------------------------------------------
def test_a_readable_medicine_is_kept_and_the_other_is_named():
    text = 'Tôi uống Alphaxon 10mg viên nén; Betamon 5mg viên nén'
    kept, decisions = each(text, med('Alphaxon', '10mg', evidence='Tôi uống Alphaxon 10mg viên nén'),
                           med('Zetacol', '5mg', evidence='Betamon 5mg viên nén'))
    assert [m.name_raw for m in kept] == ['Alphaxon'] and unread(decisions) == ['Betamon 5mg viên nén']


def test_a_list_after_a_negation_keeps_the_stopped_one_and_asks_about_the_other():
    text = 'Không dùng Alphaxon, Betamin 500mg'
    kept, decisions = each(text, Medication(name_raw='Alphaxon', negation_raw='Không dùng', evidence_text='Không dùng Alphaxon'),
                           Medication(name_raw='Betamin', strength_raw='500mg', evidence_text='Betamin 500mg'))
    assert [(m.name_raw, m.negation_raw) for m in kept] == [('Alphaxon', 'Không dùng')]
    assert unread(decisions) == ['Betamin 500mg']


@pytest.mark.parametrize('text', [
    'Tôi uống Alphaxon 10mg và đã ngừng uống Betamin 5mg', 'Trước đây tôi uống Alphaxon 10mg và Betamin 5mg',
    'Hình như tôi uống Alphaxon 10mg và Betamin 5mg', 'Tôi uống Alphaxon 10mg hoặc Betamin 5mg',
    'Tôi uống Alphaxon 10mg thay bằng Betamin 5mg', 'Tôi uống Alphaxon 10mg và Betamin 5mg, Alphaxon buổi tối'])
def test_a_sentence_whose_meaning_depends_on_more_than_position_is_still_refused(text):
    with pytest.raises(EvidenceError):
        each(text, med('Alphaxon', '10mg', None, evidence=text), med('Betamin', '5mg', None, evidence=text))


def test_nothing_readable_is_still_a_refusal():
    with pytest.raises(EvidenceError):
        each('Tôi uống thuốc giảm đau', med('Paracetamol', None, None, evidence='Tôi uống thuốc giảm đau'))


def test_what_the_strict_rules_accept_is_returned_unchanged():
    text = 'Tôi uống Alphaxon 10mg viên nén mỗi tối 1 viên và Betamin 5mg viên nén ngày 2 lần'
    meds = [med('Alphaxon', '10mg', dose='1 viên', timing='mỗi tối', evidence='Tôi uống Alphaxon 10mg viên nén mỗi tối 1 viên'),
            med('Betamin', '5mg', frequency_raw='ngày 2 lần', evidence='Betamin 5mg viên nén ngày 2 lần')]
    assert each(text, *meds)[0] == strict(text, *meds).medications


def test_a_caller_that_cannot_ask_still_gets_the_strict_rules():
    text = 'Tôi uống Alphaxon 10mg viên nén; Betamon 5mg viên nén'
    raw = scripted(med('Alphaxon', '10mg', evidence='Tôi uống Alphaxon 10mg viên nén'), med('Zetacol', '5mg', evidence='Betamon 5mg viên nén'))
    with pytest.raises(InferenceError):
        understand(MockProvider([raw]), text, {})
    assert len(understand(MockProvider([raw]), text, {}, each=partial(validate_each, known=known)).medications) == 1


# -- Names the model left out altogether -------------------------------------------------------------------------
def test_a_registered_name_with_a_strength_that_the_model_left_out_is_found():
    alphaxon = med('Alphaxon', '10mg', None, evidence='Alphaxon 10mg')
    assert unread_names('Tôi uống Alphaxon 10mg và Betamin 5mg', [alphaxon], [], known) == ['Betamin 5mg']
    assert unread_names('Tôi uống Alphaxon 10mg và Betamin 5mg', [alphaxon], [{'name_raw': 'Betamin'}], known) == []
    assert unread_names('Alphaxon 10mg (Betamin 5mg)', [alphaxon], [], known) == []
    assert unread_names('Tôi uống Alphaxon 10mg, không phải Betamin', [alphaxon], [], known) == []
    assert unread_names('Alphaxon 40 40mg', [med('Alphaxon 40', '40mg', None, evidence='Alphaxon 40 40mg')], [], known) == []


# -- The dialogue ----------------------------------------------------------------------------------------------
TWO = 'Tôi đang uống Alphaxon 10mg viên nén; Betamon 5mg viên nén'
PARTLY = scripted(med('Alphaxon', '10mg', evidence='Tôi đang uống Alphaxon 10mg viên nén'),
                  med('Zetacol', '5mg', evidence='Betamon 5mg viên nén'))
CATALOG = SimpleNamespace(index=SimpleNamespace(by_name={name: ('p',) for name in NAMES}))


def dialogue(*outputs):
    repo = FakeCore()
    bot = Chatbot(repo, MockProvider(list(outputs)), catalog=CATALOG)
    return repo, bot, bot.start()


def names(bot, reply):
    return [r['medication_fields']['name_raw'] for r in bot.store.entries(bot.store.workflow(reply.workflow_id))]


def context(bot, reply):
    return bot.store.workflow(reply.workflow_id)['context']


def test_the_list_cannot_be_confirmed_while_a_medicine_is_missing():
    repo, bot, start = dialogue(PARTLY)
    reply = send(bot, start, TWO)
    assert reply.state == 'CLARIFYING' and names(bot, reply) == ['Alphaxon']
    assert 'Betamon 5mg viên nén' in reply.text and M.SKIP_UNREAD in reply.text and 'Zetacol' not in reply.text
    with pytest.raises(ValueError):
        send(bot, reply, 'xác nhận')
    assert all(r['confirmed_at'] is None for r in repo.tables['medication_entry_versions'].values())


def test_the_user_can_leave_the_unread_medicine_out():
    _, bot, start = dialogue(PARTLY)
    reply = send(bot, send(bot, start, TWO), 'Bỏ qua thuốc này.')
    assert reply.state == 'AWAITING_CONFIRMATION' and names(bot, reply) == ['Alphaxon']
    assert send(bot, reply, 'xác nhận').state == 'COMPLETED'


def test_the_user_can_write_the_unread_medicine_again():
    _, bot, start = dialogue(PARTLY, scripted(med('Betamin', '5mg', evidence='Betamin 5mg viên nén')))
    reply = send(bot, send(bot, start, TWO), 'Betamin 5mg viên nén')
    assert reply.state == 'AWAITING_CONFIRMATION' and names(bot, reply) == ['Alphaxon', 'Betamin']


@pytest.mark.parametrize('answer, output', [('không rõ', None), ('đổi hàm lượng thuốc 1 thành 20mg', None),
                                            ('Alphaxon mỗi tối 1 viên', scripted(med('Alphaxon', None, None, dose='1 viên', timing='mỗi tối',
                                                                                     evidence='Alphaxon mỗi tối 1 viên')))])
def test_an_answer_about_something_else_does_not_settle_it(answer, output):
    _, bot, start = dialogue(PARTLY, *([output] if output else []))
    reply = send(bot, start, TWO)
    for _ in range(4 if output is None else 1):  # Never exhausted into a confirmable list.
        reply = send(bot, reply, answer)
        assert reply.state == 'CLARIFYING' and 'Betamon 5mg viên nén' in reply.text
        if 'đổi' in answer:
            break
    assert names(bot, reply) == ['Alphaxon']


def test_a_medicine_the_model_did_not_mention_is_asked_too():
    text = 'Tôi đang uống Alphaxon 10mg viên nén và Betamin 5mg viên nén'
    _, bot, start = dialogue(scripted(med('Alphaxon', '10mg', evidence='Tôi đang uống Alphaxon 10mg viên nén')))
    reply = send(bot, start, text)
    assert reply.state == 'CLARIFYING' and 'Betamin 5mg' in reply.text
    assert context(bot, reply)['unread_medications'] == ['Betamin 5mg']


# The live model once returned a single empty medicine for a message with three (G3-10).
THREE = ('Mình dùng Alphaxon 10mg viên nén mỗi tối 1 viên, Betamin 600mg viên nén mỗi tối 1 viên và '
         'Gammaril 100mg viên nén mỗi tối 1 viên')
NOTHING = scripted(Medication(evidence_text=THREE))
LEFT = ['Alphaxon 10mg', 'Betamin 600mg', 'Gammaril 100mg']


def single(name, strength):
    text = f'{name} {strength} viên nén'
    return text, scripted(med(name, strength, evidence=text))


def test_a_message_from_which_nothing_was_read_names_every_medicine():
    (a, first), (b, second) = single('Alphaxon', '10mg'), single('Betamin', '600mg')
    _, bot, start = dialogue(NOTHING, first, second)
    reply = send(bot, start, THREE)
    assert reply.state == 'CLARIFYING' and all(name in reply.text for name in LEFT) and names(bot, reply) == []
    assert 'đã ghi' not in reply.text
    reply = send(bot, send(bot, reply, a), b)
    assert reply.state == 'CLARIFYING' and context(bot, reply)['unread_medications'] == ['Gammaril 100mg']
    reply = send(bot, reply, 'bỏ qua thuốc này')
    assert reply.state == 'AWAITING_CONFIRMATION' and names(bot, reply) == ['Alphaxon', 'Betamin']


def test_nothing_read_beside_an_existing_list_still_blocks_confirmation():
    text, first = single('Milurit', '200mg')
    repo, bot, start = dialogue(first, NOTHING)
    reply = send(bot, send(bot, start, text), THREE)
    assert reply.state == 'CLARIFYING' and context(bot, reply)['unread_medications'] == LEFT
    with pytest.raises(ValueError):
        send(bot, reply, 'xác nhận')
    assert all(r['confirmed_at'] is None for r in repo.tables['medication_entry_versions'].values())


def test_writing_the_whole_message_again_settles_what_was_read():
    parts = [p.strip() for p in THREE.replace(' và ', ', ').split(', ')]
    again = scripted(*(med(n, s, dose='1 viên', timing='mỗi tối', evidence=p) for (n, s), p in
                       zip([t.split() for t in LEFT], parts)))
    _, bot, start = dialogue(NOTHING, again)
    reply = send(bot, send(bot, start, THREE), THREE)
    assert reply.state == 'AWAITING_CONFIRMATION' and names(bot, reply) == ['Alphaxon', 'Betamin', 'Gammaril']


def test_leaving_every_medicine_out_asks_for_one_instead_of_an_empty_review():
    _, bot, start = dialogue(NOTHING)
    reply = send(bot, start, THREE)
    for _ in LEFT:
        reply = send(bot, reply, 'bỏ qua thuốc này')
    assert reply.state == 'CLARIFYING' and M.PROVIDE_MEDICATION in reply.text


def test_a_dropped_strength_is_asked_before_confirmation():
    text = 'Alphaxon 500mg viên nén và Betamin 20mg viên nén'
    _, bot, start = dialogue(scripted(med('Alphaxon', '20mg', evidence=text), med('Betamin', '500mg', evidence=text)))
    reply = send(bot, start, text)
    assert reply.state == 'CLARIFYING' and context(bot, reply)['pending_questions'][0]['field_key'] == 'strength_raw'
    assert names(bot, reply) == ['Alphaxon', 'Betamin']


@pytest.mark.parametrize('route, kept, timing', [('sau ăn trưa', None, ['sau ăn trưa']), ('mỗi tối', None, ['mỗi tối']),
                                                 ('uống', 'uống', []), ('uống sau ăn', 'uống sau ăn', []), ('đặt dưới lưỡi', 'đặt dưới lưỡi', [])])
def test_a_time_of_use_is_never_kept_as_a_route(route, kept, timing):
    text = f'Alphaxon 100mg viên nén {route} 1 viên'
    log = []
    result = validate_medication(med('Alphaxon', '100mg', dose='1 viên', evidence=text, route_raw=route), text, log)
    assert result.route_raw == kept and [a.timing_raw for a in result.administrations] == timing and result.dose_raw == '1 viên'
    assert [d['field'] for d in log if d['action'] == 'reassigned'] == ([] if kept else ['route_raw'])


def test_a_time_beside_another_time_is_kept_as_an_instruction():
    text = 'Alphaxon 100mg viên nén mỗi sáng 1 viên sau ăn'
    result = validate_medication(med('Alphaxon', '100mg', dose='1 viên', timing='mỗi sáng', evidence=text, route_raw='sau ăn'), text, [])
    assert (result.route_raw, result.instructions_raw, times(result)) == (None, 'sau ăn', [('mỗi sáng', '1 viên')])


@pytest.mark.parametrize('stated, name, strength', [('Cefuroxim 250 250mg', 'Cefuroxim 250', '250mg'), ('Azlobal 4 4 mg', 'Azlobal 4', '4 mg'),
                                                    ('Cefuroxim 250, 250mg', 'Cefuroxim 250', '250mg'), ('Unknownex 250 250mg', 'Unknownex', '250 250mg')])
def test_the_number_of_a_registered_name_is_not_left_in_the_strength(stated, name, strength):
    from module1_intake.nlp.understanding.brand_names import restore_brand_names
    short = stated.split()[0]
    value = Understanding(medications=[med(short, stated[len(short) + 1:], evidence=f'{stated} viên nén')])
    [result] = restore_brand_names(value, f'{stated} viên nén', {'Cefuroxim', 'Cefuroxim 250', 'Azlobal 4'}.__contains__).medications
    assert (result.name_raw, result.strength_raw) == (name, strength)
