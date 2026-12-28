"""G9 phase 1: an answer is about the medicines the user named, all of them and no other (B026, B023, B015).
Synthetic conversations, in-memory core, read-only catalogue snapshot. "Zorbinex", "Quxbrik" ... are invented names."""
import json

import pytest

from module1_intake.nlp.interfaces.application import ApplicationService
from module1_intake.nlp.models import Intent
from module1_intake.nlp.qa_pipeline.catalog import CatalogLookup
from module1_intake.nlp.understanding import turn_router as router
from module1_intake.nlp.understanding.providers import MockProvider
from module1_intake.nlp.understanding.validation import fold
from tests.unit.test_chat_stabilization import INDEX, assistant_messages, needs_snapshot, say, service
from tests.unit.test_nlp import FakeCore


ADD = Intent.ADD_MEDICATION


def talk(*turns):
    _, app, r = service()
    for turn in turns:
        r = say(app, r, turn)
    return r


def chips(response):
    return [option for b in response.display_blocks if b['type'] == 'chips' for option in b['options']]


# -- B026: the previous medicine never answers a question about something else ---------------
@needs_snapshot
@pytest.mark.parametrize('question', [
    'Zorbinex dùng để làm gì?', 'Zorbinex có hoạt chất gì?', 'Zorbinex uống mấy viên một ngày?', 'Hàm lượng của Zorbinex là bao nhiêu?',
    'thuoc zorbinex tri benh gi', 'Còn Zorbinex thì sao?', 'Zorbinex 20mg là thuốc gì?'])
def test_an_unknown_name_is_reported_and_not_answered_with_the_previous_medicine(question):
    r = talk('Vascam có hoạt chất gì?', question)
    assert 'zorbinex' in r.assistant_message.lower()
    assert 'vascam' not in r.assistant_message.lower() and 'amlodipin' not in fold(r.assistant_message)
    assert not [f for f in r.qa_results[0].facts if f['kind'] == 'catalog_product']


@needs_snapshot
@pytest.mark.parametrize('question', ['Hoạt huyết dưỡng não dùng để làm gì?', 'Kim tiền thảo có thành phần gì?', 'Bệnh tiểu đường nên ăn uống thế nào?',
                                      'Mật ong uống lúc nào thì tốt?', 'Sốt xuất huyết điều trị thế nào?'])
def test_a_question_with_its_own_subject_is_not_a_follow_up(question):
    r = talk('Vascam có hoạt chất gì?', question)
    assert 'vascam' not in r.assistant_message.lower() and 'amlodipin' not in fold(r.assistant_message)


@needs_snapshot
def test_a_reference_after_an_unknown_name_does_not_reach_back_to_the_older_medicine():
    r = talk('Vascam có hoạt chất gì?', 'Zorbinex dùng để làm gì?', 'Nó có hoạt chất gì?')
    assert 'vascam' not in r.assistant_message.lower() and r.next_action == 'ASK_CLARIFICATION'


@needs_snapshot
def test_a_reference_after_two_medicines_is_asked_back_instead_of_taking_the_first():
    r = talk('Vascam và Hatacil 500 là thuốc gì?', 'Thuốc này dùng để làm gì?')
    assert r.next_action == 'ASK_CLARIFICATION' and not r.qa_results[0].evidence_refs
    assert [c for c in chips(r) if 'Vascam' in c] and [c for c in chips(r) if 'Hatacil 500' in c]


@needs_snapshot
@pytest.mark.parametrize('question', [
    'Dùng để làm gì?', 'Nó dùng để làm gì?', 'Thuốc này có hoạt chất gì?', 'Có hoạt chất gì vậy bạn?', 'Hàm lượng bao nhiêu?', 'Vậy công dụng là gì?',
    'Thế thuốc này của hãng nào?', 'Thuốc đó dạng gì?', 'Cho mình hỏi thành phần của nó?'])
def test_real_follow_ups_still_use_the_previous_medicine(question):
    assert 'Vascam' in talk('Vascam là thuốc gì?', question).assistant_message


@needs_snapshot
@pytest.mark.parametrize('question', ['Uống mấy viên một ngày?', 'Bà bầu uống được không?', 'Tôi uống lúc nào?', 'Trẻ em dùng được không ạ?', 'Uống trước ăn hay sau ăn?'])
def test_dose_follow_ups_still_get_the_limitation_for_the_previous_medicine(question):
    r = talk('Vascam là thuốc gì?', question)
    assert r.route == router.MED_LIMIT and 'liều dùng' in r.assistant_message
    assert [f['brand_name'] for f in r.qa_results[0].facts if f['kind'] == 'catalog_product'] == ['Vascam']


# -- B023: every medicine named is answered or named as not answered -------------------------
@needs_snapshot
@pytest.mark.parametrize('question, names', [
    ('Vascam và Zorbinex dùng để làm gì?', ('Vascam', 'Zorbinex')),
    ('Zorbinex và Vascam dùng để làm gì?', ('Vascam', 'Zorbinex')),
    ('vascam va zorbinex la thuoc gi', ('Vascam', 'zorbinex')),
    ('Vascam và hoạt huyết dưỡng não dùng để làm gì?', ('Vascam', 'hoạt huyết dưỡng não')),
    ('Vascam, Zorbinex với Quxbrik có hoạt chất gì?', ('Vascam', 'Zorbinex', 'Quxbrik')),
    ('Vascam dùng để làm gì, còn Hatacil 500 thì sao?', ('Vascam', 'Hatacil 500')),
    ('Vascam dùng để làm gì? Hatacil 500 dùng để làm gì?', ('Vascam', 'Hatacil 500')),
    ('Vascam là thuốc gì, còn Zorbinex?', ('Vascam', 'Zorbinex')),
    ('Vascam khác Hatacil 500 thế nào, hoạt chất là gì?', ('Vascam', 'Hatacil 500')),
    ('Panadol Extra, Hatacil 500, Vascam và Clopida dùng để làm gì?', ('Panadol Extra', 'Hatacil 500', 'Vascam', 'Clopida')),
    ('Panadol Extra, Hatacil 500, Vascam, Clopida, Stavid có hoạt chất gì?', ('Panadol Extra', 'Hatacil 500', 'Vascam', 'Clopida', 'Stavid')),
    ('Vascam với Hatacil 500 uống mấy viên một ngày?', ('Vascam', 'Hatacil 500')),
    ('Vascam và Zorbinex uống mấy viên một ngày?', ('Vascam', 'Zorbinex')),
    ('Vascam và Zorbinex uống chung được không?', ('Vascam', 'Zorbinex')),
    ('Zorbinex với Vascam có tương tác không?', ('Vascam', 'Zorbinex'))])
def test_no_name_is_left_out_without_a_word(question, names):
    r = talk(question)
    assert not [n for n in names if n not in r.assistant_message], r.assistant_message
    assert r.entries == []


@needs_snapshot
def test_an_unknown_name_is_never_replaced_or_answered():
    r = talk('Vascam và Zorbinex dùng để làm gì?')
    answer, = r.qa_results
    assert answer.status == 'PARTIAL'
    assert [f for f in answer.facts if f['kind'] == 'names_not_answered'] == [
        {'kind': 'names_not_answered', 'names': ['Zorbinex'], 'reason': 'NOT_IN_CATALOG'}]
    assert {f['brand_name'] for f in answer.facts if f['kind'] == 'catalog_product'} == {'Vascam'}


@needs_snapshot
def test_the_medicines_beyond_one_reply_are_named_and_one_click_away():
    r = talk('Panadol Extra, Hatacil 500, Vascam và Clopida dùng để làm gì?')
    assert 'Clopida dùng để làm gì?' in chips(r)


@needs_snapshot
def test_a_pair_with_an_unknown_name_is_not_offered_as_a_checked_pair():
    r = talk('Vascam và Zorbinex uống chung được không?')
    answer, = r.qa_results
    assert 'với thuốc nào khác' not in answer.text and 'chưa kiểm tra' in answer.text
    assert answer.facts[0]['assessed'] is False and answer.facts[0]['medications'] == ['Vascam']


@needs_snapshot
@pytest.mark.parametrize('question', [
    'Vascam có tốt cho người đặt stent không?', 'Vascam dùng cho người bị gout được không?', 'Vascam 5mg viên nén dùng để làm gì?',
    'Tôi bị covid thì Vascam uống được không?', 'Panadol Extra có paracetamol không?', 'Vascam của hãng nào sản xuất?', 'Vascam dùng để làm gì vậy admin?',
    'Vascam và thuốc này dùng để làm gì?', 'Vascam và Hatacil 500 dùng để làm gì?'])
def test_ordinary_words_are_not_reported_as_medicines(question):
    assert not [f for f in talk(question).qa_results[0].facts if f['kind'] == 'names_not_answered']


@needs_snapshot
def test_a_strength_given_for_one_name_is_not_compared_with_another():
    assert 'hàm lượng bạn nêu' not in talk('Vascam và Zorbinex 20mg là thuốc gì?').assistant_message
    assert 'hàm lượng bạn nêu (20mg)' in talk('Vascam 20mg và Zorbinex là thuốc gì?').assistant_message


@needs_snapshot
@pytest.mark.parametrize('state', ['AWAITING_CONFIRMATION', 'COMPLETED'])
def test_the_medicine_meant_follows_the_talk_while_the_list_is_frozen(state):
    _, app, _ = service()
    r = app.start(task=ADD)
    r = say(app, r, 'Vascam là thuốc gì?')
    r = say(app, r, 'Tôi đang uống Clopida 75mg, dạng viên nén, mỗi sáng 1 viên')
    if state == 'COMPLETED':
        r = say(app, r, 'xác nhận')
    assert r.state == state, r.assistant_message
    assert 'Vascam' not in say(app, r, 'Nó dùng để làm gì?').assistant_message
    r = say(app, r, 'Hatacil 500 là thuốc gì?')
    r = say(app, r, 'Thuốc này có hoạt chất gì?')
    assert 'Hatacil 500' in r.assistant_message and 'Vascam' not in r.assistant_message
    r = say(app, r, 'Zorbinex là thuốc gì?')
    assert 'Hatacil' not in say(app, r, 'Nó có hoạt chất gì?').assistant_message


# -- B015: a class or a purpose is not a medicine name ---------------------------------------
def med(name, evidence, **fields):
    return {'name_raw': name, 'evidence_text': evidence, **fields}


def tell(*steps, task=None):
    """steps: (user text, medicines the model returns)."""
    replies = [json.dumps({'intents': [{'intent': 'ADD_MEDICATION', 'evidence_text': text, 'record_request_raw': None}], 'medications': meds},
                          ensure_ascii=False) for text, meds in steps]
    repo = FakeCore()
    app = ApplicationService(repo, MockProvider(replies), catalog=CatalogLookup(INDEX) if INDEX else None)
    r = app.start(task=task)
    for text, _ in steps:
        r = say(app, r, text)
    return repo, app, r


VAGUE = [('Tôi uống thuốc huyết áp mỗi sáng', 'thuốc huyết áp'), ('Mình đang dùng thuốc tiểu đường ngày 2 lần', 'thuốc tiểu đường'),
         ('Tôi đang uống thuốc đau đầu', 'thuốc đau đầu'), ('Tôi uống thuốc bổ mỗi ngày', 'thuốc bổ'), ('Tôi uống kháng sinh', 'kháng sinh'),
         ('Tôi uống thuốc hạ huyết áp buổi tối', 'thuốc hạ huyết áp'), ('toi uong thuoc da day moi sang', 'thuoc da day'),
         ('Tôi uống viên màu trắng', 'viên màu trắng')]


@pytest.mark.parametrize('text, name', VAGUE)
def test_a_class_or_purpose_is_not_stored_as_a_medicine(text, name):
    repo, _, r = tell((text, [med(name, text)]))
    assert r.entries == [] and 'medication_entry_versions' not in repo.tables
    assert r.missing_blockers and name in r.assistant_message and 'tên' in r.assistant_message
    assert r.state == 'CLARIFYING'


def test_a_class_taken_by_a_relative_is_asked_about_and_kept_out_of_the_users_list():
    """Was a case of the test above. G9.5: a relative's medicine is not the user's, so it is not put on the user's list to be completed."""
    text, name = 'Mẹ tôi uống thuốc trị tiểu đường', 'thuốc trị tiểu đường'
    repo, app, r = tell((text, [med(name, text)]))
    assert r.entries == [] and 'medication_entry_versions' not in repo.tables
    assert name in r.assistant_message and 'gõ' in r.assistant_message and 'tên' in r.assistant_message and 'mẹ bạn' in r.assistant_message
    r = say(app, r, 'Vascam')  # The answer is still about the mother.
    assert r.entries == [] and 'medication_entry_versions' not in repo.tables and 'Vascam' in r.assistant_message


def test_a_medicine_without_any_name_or_strength_is_asked_about_and_not_stored():
    text = 'Sáng nay tôi uống một viên thuốc màu trắng'
    repo, _, r = tell((text, [med(None, text, dose_raw='một viên')]))
    assert r.entries == [] and 'medication_entry_versions' not in repo.tables and r.missing_blockers


def test_the_real_name_given_afterwards_is_recorded_and_settles_the_question():
    second = 'Vascam 5mg viên nén'
    _, _, r = tell(('Tôi uống thuốc huyết áp mỗi sáng', [med('thuốc huyết áp', 'Tôi uống thuốc huyết áp mỗi sáng')]),
                   (second, [med('Vascam', second, strength_raw='5mg', dosage_form_raw='viên nén')]))
    assert [e.medication.name_raw for e in r.entries] == ['Vascam']
    assert r.state == 'AWAITING_CONFIRMATION' and 'huyết áp' not in r.assistant_message


def test_naming_another_medicine_does_not_settle_the_vague_one():
    second = 'còn một thuốc khác tên là Vascam 5mg viên nén'
    _, _, r = tell(('Tôi uống thuốc tiểu đường', [med('thuốc tiểu đường', 'Tôi uống thuốc tiểu đường')]),
                   (second, [med('Vascam', second, strength_raw='5mg', dosage_form_raw='viên nén')]))
    assert [e.medication.name_raw for e in r.entries] == ['Vascam']
    assert r.state == 'CLARIFYING' and 'thuốc tiểu đường' in r.assistant_message


def test_a_named_medicine_is_kept_and_the_vague_one_is_asked_before_confirmation():
    text = 'Tôi đang uống Vascam 5mg viên nén và thuốc mỡ máu'
    _, app, r = tell((text, [med('Vascam', 'Vascam 5mg viên nén', strength_raw='5mg', dosage_form_raw='viên nén'), med('thuốc mỡ máu', 'thuốc mỡ máu')]), task=ADD)
    assert [e.medication.name_raw for e in r.entries] == ['Vascam']
    assert r.state == 'CLARIFYING' and 'thuốc mỡ máu' in r.assistant_message
    r = say(app, r, 'bỏ qua thuốc này')
    assert r.state == 'AWAITING_CONFIRMATION' and [e.medication.name_raw for e in r.entries] == ['Vascam']


def test_a_vague_answer_to_the_name_question_is_not_taken_as_the_name():
    first, second = 'Tôi đang uống 5mg viên nén mỗi sáng', 'thuốc huyết áp'
    _, _, r = tell((first, [med(None, first, strength_raw='5mg', dosage_form_raw='viên nén')]), (second, [med(second, second)]), task=ADD)
    assert [e.medication.name_raw for e in r.entries] == [None]
    assert r.missing_blockers[0]['field_key'] == 'name_raw' and 'thuốc huyết áp' in r.assistant_message


@pytest.mark.parametrize('name', ['Vascam', 'Zorbinex', 'Hoạt huyết dưỡng não', 'An thần bổ tâm', 'Paracetamol', 'Vitamin C', 'Panadol Cảm Cúm', 'Kim tiền thảo'])
def test_a_real_or_unknown_name_is_still_recorded_as_written(name):
    text = f'Tôi đang uống {name} 5mg viên nén'
    _, _, r = tell((text, [med(name, text, strength_raw='5mg', dosage_form_raw='viên nén')]))
    assert [e.medication.name_raw for e in r.entries] == [name]
