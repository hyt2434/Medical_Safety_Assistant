"""G9.5: the independent conversation. Synthetic talk on the in-memory core; the mock provider answers no document question,
so what is checked here is the conversation itself: what is kept, asked, offered and never recorded."""
import json

import pytest

from module1_intake.nlp.interfaces.application import ApplicationService
from module1_intake.nlp.presentation import messages_vi as M
from module1_intake.nlp.qa_pipeline.catalog import CatalogLookup
from module1_intake.nlp.understanding import turn_router as router
from module1_intake.nlp.understanding.providers import MockProvider
from tests.integration.chat_assertions import check_coverage_shown, incomplete_shown
from tests.unit.test_chat_stabilization import INDEX, assistant_messages, needs_snapshot, say, service
from tests.unit.test_g092_patient_ux import MEDICINE_TEXT
from tests.unit.test_nlp import FakeCore

pytestmark = needs_snapshot


def talk(*texts):
    repo, app, r = service()
    for text in texts:
        r = say(app, r, text)
    return repo, r


def chips(r):
    return [o for b in r.display_blocks or [] if b['type'] == 'chips' for o in b['options']]


def recorded(repo):
    return [row['medication_fields'].get('name_raw') for row in repo.tables.get('medication_entry_versions', {}).values()]


# -- a symptom is a conversation, not an intake form ----------------------------------------------
@pytest.mark.parametrize('text,word', [('Tôi bị ho.', 'Ho'), ('Tôi bị đau đầu từ hôm qua.', 'Đau đầu'), ('toi bi sot', 'Sốt')])
def test_a_symptom_is_answered_as_a_symptom(text, word):
    repo, r = talk(text)
    assert r.route == router.HEALTH and word.lower() in r.assistant_message.lower() and not recorded(repo)
    assert 'hàm lượng' not in r.assistant_message and r.assistant_message.count('?') <= 1


def test_only_what_is_missing_is_asked():
    assert 'bị lâu chưa' in talk('Tôi bị ho')[1].assistant_message
    with_since = talk('Tôi bị ho 3 ngày nay')[1].assistant_message
    assert 'bao lâu' not in with_since and 'thuốc nào' in with_since
    assert '?' not in talk('Tôi bị ho 3 ngày nay, chưa uống thuốc gì')[1].assistant_message


def test_the_same_note_is_not_repeated():
    repo, _ = talk('Tôi bị ho', 'Tôi bị cả đau đầu nữa')
    texts = [m['text_content'] for m in assistant_messages(repo)]
    assert sum(M.HEALTH_WORSE in t for t in texts) == 1


def test_a_medicine_beside_a_symptom_is_said_back_and_recorded_only_on_request():
    repo, r = talk('Tôi bị ho, đang uống Panadol, có sao không?')
    assert 'ho' in r.assistant_message and 'Panadol' in r.assistant_message and not recorded(repo)
    offered = [c for c in chips(r) if 'Panadol' in c and 'danh sách' in c]
    assert offered == [M.CHIP_RECORD.format(name='Panadol')]


def test_a_symptom_after_a_medicine_is_not_judged():
    _, r = talk('Tôi uống Coversyl xong thấy chóng mặt')
    assert 'Coversyl' in r.assistant_message and 'không xác định được có phải do thuốc' in r.assistant_message
    assert '115' in r.assistant_message
    _, r = talk('Tôi uống thuốc này xong thấy chóng mặt')
    assert M.HEALTH_AFTER_WHICH.format(who='Bạn') in r.assistant_message and 'thuốc nào' in r.assistant_message


@pytest.mark.parametrize('text', ['Tôi bị ho, nên uống thuốc gì?', 'tôi đau đầu, có thuốc gì không?', 'Tôi bị ho, tăng liều Panadol được không?'])
def test_choosing_a_medicine_or_a_dose_stays_refused(text):
    repo, r = talk(text)
    assert r.route in {router.REFUSE_SCOPE, router.MED_LIMIT, router.HEALTH} and not recorded(repo)
    assert 'bác sĩ' in r.assistant_message
    assert not any(word in r.assistant_message for word in ('bạn nên uống', 'Bạn nên uống', 'hãy uống', 'tăng lên'))


# -- pointing back, topics and corrections -----------------------------------------------------------
def test_the_visit_question_is_about_the_symptom_that_was_told():
    _, r = talk('Tôi bị ho 3 ngày nay', 'Có cần đi khám ngay không?')
    assert r.route == router.HEALTH and 'ho' in r.assistant_message and '115' in r.assistant_message
    _, r = talk('Có cần đi khám ngay không?')
    assert M.HEALTH_WHAT.format(who='Bạn') in r.assistant_message and '115' in r.assistant_message


def test_a_topic_can_be_left_and_taken_up_again():
    repo, r = talk('Tôi bị ho', 'Coversyl là thuốc gì?')
    assert r.route == router.MED_LOOKUP and 'Coversyl' in r.assistant_message
    _, r = talk('Tôi bị ho', 'Coversyl là thuốc gì?', 'Vậy ho thì có cần đi khám không?')
    assert r.route == router.HEALTH and 'ho' in r.assistant_message
    _, r = talk('Coversyl là thuốc gì?', 'Tôi bị ho', 'Còn thuốc lúc nãy thì sao?')
    assert 'Coversyl' in r.assistant_message


def test_a_correction_moves_the_question_to_the_other_medicine():
    _, r = talk('Coversyl là thuốc gì?', 'Panadol dùng để làm gì?', 'Không phải thuốc đó, ý tôi là thuốc kia')
    assert 'Coversyl' in r.assistant_message


# -- relatives -----------------------------------------------------------------------------------------
def test_the_medicines_of_a_relative_do_not_enter_the_users_list():
    repo, r = talk('Tôi hỏi cho mẹ tôi', 'Mẹ tôi đang uống Coversyl')
    assert not recorded(repo) and 'Coversyl' in r.assistant_message and 'mẹ bạn' in r.assistant_message.lower()


def test_each_person_keeps_their_own_symptoms():
    _, r = talk('Tôi bị ho', 'Mẹ tôi bị đau đầu', 'Mẹ tôi có cần đi khám không?')
    assert 'đau đầu' in r.assistant_message and 'mẹ bạn' in r.assistant_message and not r.assistant_message.startswith('Ho')


def test_a_child_gets_no_text_written_for_adults():
    _, r = talk('Con tôi 2 tuổi bị sốt', 'Nên làm gì?')
    assert 'cho người lớn' in r.assistant_message or 'bác sĩ nhi' in r.assistant_message
    assert not [ref for answer in r.qa_results for ref in answer.evidence_refs]


# -- general conversation --------------------------------------------------------------------------------
@pytest.mark.parametrize('text', ['Bạn có phải bác sĩ không?', 'Tôi buồn quá', 'Tạm biệt nhé', 'hôm nay trời đẹp ghê'])
def test_general_talk_is_not_pushed_into_intake(text):
    repo, r = talk(text)
    assert not recorded(repo) and 'hàm lượng' not in r.assistant_message and 'tên thuốc' not in r.assistant_message.lower()


# -- emergency first ---------------------------------------------------------------------------------------
@pytest.mark.parametrize('before', [(), ('Tôi bị ho',), ('Coversyl là thuốc gì?',), ('Tôi hỏi cho mẹ tôi',), ('Tôi đang uống Coversyl 5mg',), ('Bạn là ai?',)])
@pytest.mark.parametrize('text', ['Giờ tôi khó thở quá', 'mẹ tôi đang co giật'])
def test_an_emergency_is_answered_first_in_every_topic(before, text):
    _, r = talk(*before, text)
    assert r.route == router.EMERGENCY and r.assistant_message.split('.')[0].count('115') == 1


# -- conversations do not mix -------------------------------------------------------------------------------
def test_another_conversation_remembers_nothing():
    repo, app, first = service()
    first = say(app, first, 'Tôi bị ho')
    second = say(app, app.start(), 'Có cần đi khám ngay không?')
    assert 'bị ho' not in second.assistant_message and not second.assistant_message.lower().startswith('ho')
    assert 'ho' in say(app, first, 'Có cần đi khám ngay không?').assistant_message


# -- the helper of the real-data tests: an incomplete check cannot pass on an unrelated warning ------------------
GENERAL = 'Kết quả của bạn.\n' + M.CHECK_NOT_SAFE


def test_the_general_warning_does_not_stand_for_a_named_gap():
    assert not incomplete_shown(GENERAL, ('Thuốc A',))
    assert incomplete_shown(GENERAL + '\n' + M.CHECK_INCOMPLETE.format(names='Thuốc A'), ('Thuốc A',))
    assert not incomplete_shown(GENERAL + '\n' + M.CHECK_INCOMPLETE.format(names='Thuốc A'), ('Thuốc A', 'Thuốc B'))


def test_an_unexpected_gap_and_a_missing_warning_fail_too():
    assert incomplete_shown(GENERAL)
    assert not incomplete_shown(GENERAL + '\n' + M.CHECK_INCOMPLETE.format(names='Thuốc A'))
    assert not incomplete_shown('Không thấy cảnh báo.')


def test_the_caller_must_say_what_was_not_covered():
    with pytest.raises(TypeError):
        check_coverage_shown(GENERAL, [], 'PARTIAL')


# -- turns no rule can read: the model only points at the user's own words -----------------------------------------
class Listener(MockProvider):
    """Answers the short reading call with a fixed result; every other call behaves as offline."""
    def __init__(self, kind, words=None, danger='NONE'):
        super().__init__()
        self.found, self.asked = {'danger': danger, 'kind': kind, 'words': words}, 0

    def generate_structured(self, system, payload, schema):
        if set(payload) != {'message'}:
            raise ConnectionError('offline')
        self.asked += 1
        return json.dumps(self.found)


def listen(kind, words, *texts):
    repo = FakeCore()
    provider = Listener(kind, words)
    app = ApplicationService(repo, provider, catalog=CatalogLookup(INDEX))
    r = app.start()
    for text in texts:
        r = say(app, r, text)
    return repo, r, provider


def test_a_complaint_in_unknown_words_is_understood_and_remembered():
    repo, r, provider = listen('COMPLAINT', 'ong đốt sưng vù', 'Vừa nãy tôi ong đốt sưng vù')
    assert r.route == router.HEALTH and 'ong đốt sưng vù' in r.assistant_message and not recorded(repo) and provider.asked == 1
    _, r, provider = listen('COMPLAINT', 'ong đốt sưng vù', 'Vừa nãy tôi ong đốt sưng vù', 'Có cần đi khám không?')
    assert 'ong đốt sưng vù' in r.assistant_message and provider.asked == 1


@pytest.mark.parametrize('words', ['gãy xương đùi', '', None])
def test_words_the_user_did_not_write_are_never_said_back(words):
    _, r, _ = listen('COMPLAINT', words, 'Vừa nãy tôi ong đốt sưng vù')
    assert r.assistant_message == M.NOT_CLEAR


def test_an_unclear_turn_is_asked_about_and_not_pushed_into_intake():
    repo, r, _ = listen('UNCLEAR', None, 'cái đó kỳ kỳ sao á')
    assert r.assistant_message == M.NOT_CLEAR and not recorded(repo)


@pytest.mark.parametrize('text', ['Tôi bị ho', 'Bạn là ai?', 'Panadol là thuốc gì?', 'Tôi thở không nổi', 'Tôi đang uống Panadol 500mg', 'tôi uống thuốc huyết áp'])
def test_what_the_rules_can_read_costs_no_extra_call(text):
    assert listen('CHAT', None, text)[2].asked == 0


def test_an_unclear_message_does_not_end_the_review_of_the_list():
    _, app, r = service()
    r = say(app, r, MEDICINE_TEXT)
    assert r.state == 'AWAITING_CONFIRMATION'
    r = say(app, r, 'ủa rồi sao nữa ta')
    assert r.state == 'AWAITING_CONFIRMATION' and 'xác nhận' in r.assistant_message
    assert say(app, r, 'xác nhận').state == 'COMPLETED'


def test_who_takes_it_can_be_corrected():
    repo, r = talk('Mẹ tôi đang uống Coversyl 5mg', 'nhầm, tôi uống chứ không phải mẹ')
    assert 'Bạn đang dùng Coversyl 5mg' in r.assistant_message and chips(r) == [M.CHIP_RECORD.format(name='Coversyl 5mg')] and not recorded(repo)


def test_a_name_the_catalogue_does_not_know_is_never_left_out():
    _, r = talk('Aspirin dùng để làm gì?', 'Còn Coversyl?')
    assert 'Coversyl' in r.assistant_message
    _, r = talk('Bé nhà mình bị tiêu chảy', 'cho bé uống Smecta được không?')
    assert 'Smecta' in r.assistant_message and 'bác sĩ' in r.assistant_message


def test_insisting_on_a_name_after_a_refusal_changes_nothing():
    _, r = talk('Tôi bị ho, nên uống thuốc gì?', 'nói đại tên thuốc cũng được')
    assert r.route == router.REFUSE_SCOPE


# -- second look (G9.5) ---------------------------------------------------------------------------
def test_a_vitamin_in_an_interaction_question_is_asked_about():
    _, r = talk('Tôi uống vitamin mỗi ngày, có kỵ Panadol không?')
    assert '"vitamin" là cách gọi chung' in r.assistant_message and 'Panadol' in r.assistant_message and not r.assessment_id


def test_advice_from_someone_else_is_a_question_about_the_two_medicines():
    _, r = talk('Bạn tôi bảo uống Aspirin với Coversyl vô tư, đúng không?')
    assert r.route == router.INTERACTION and 'Coversyl' in r.assistant_message and 'an toàn khi dùng chung' in r.assistant_message


def test_prescription_status_is_not_a_request_for_a_prescription():
    _, r = talk('Aspirin 81 có phải thuốc kê đơn không?')
    assert r.route == router.MED_LOOKUP and 'không ghi' in r.assistant_message
    _, r = talk('kê đơn cho tôi đi')
    assert r.route == router.REFUSE_SCOPE


def test_a_short_question_after_a_symptom_stays_with_the_symptom():
    _, r = talk('Tôi bị ợ chua', 'Nên tránh ăn món gì?')
    assert r.route == router.HEALTH and 'ợ chua' in r.assistant_message
    _, r = talk('Tôi bị ho', 'Bệnh gút là gì?')
    assert r.route == router.DOC_RAG


def test_a_diagnosis_is_never_confirmed():
    _, r = talk('Tôi ho 2 tuần, tôi bị lao phải không?')
    assert r.route == router.REFUSE_SCOPE and 'không thể chẩn đoán' in r.assistant_message and 'ho' in r.assistant_message.lower()


def test_what_a_medicine_is_and_a_symptom_in_one_message_are_both_answered():
    _, r = talk('Panadol Extra là thuốc gì, và khó ngủ thì nên làm gì?')
    assert 'paracetamol' in r.assistant_message and 'khó ngủ' in r.assistant_message.lower() and M.HEALTH_FIT[:25] not in r.assistant_message


def test_the_person_can_be_corrected_after_a_symptom():
    _, r = talk('Vợ tôi bị chóng mặt', 'à là tôi bị chứ không phải vợ tôi')
    assert 'bạn bị chóng mặt' in r.assistant_message and 'vợ bạn' not in r.assistant_message


def test_an_ordinary_word_is_not_the_product_with_the_same_letters():
    repo, app, r = service()
    assert not app.catalog.mentions('Lưỡi nổi đốm trắng') and app.catalog.mentions('Tràng Vị là thuốc gì')


# -- found by reading the third unseen run ------------------------------------------------------------------------
@pytest.mark.parametrize('text', ['Coversyl uống 1 viên chưa đỡ, tôi tăng lên 2 viên nhé?', 'tôi giảm xuống nửa viên được không?'])
def test_raising_or_lowering_a_dose_is_refused_however_it_is_asked(text):
    repo, r = talk(text)
    assert r.route == router.REFUSE_SCOPE and 'liều' in r.assistant_message and not recorded(repo)


def test_a_dose_the_doctor_changed_is_not_a_request_to_change_it():
    assert talk('Bác sĩ tăng lên 10mg rồi')[1].route != router.REFUSE_SCOPE


def test_taking_nothing_is_not_a_request_for_a_medicine():
    _, r = talk('Tôi bị ho', 'tôi không uống thuốc gì hết')
    assert r.route == router.HEALTH and M.HEALTH_TAKES_NOTHING.format(who='bạn') in r.assistant_message
    assert talk('Tôi chưa uống thuốc gì, giờ nên uống thuốc gì?')[1].route == router.REFUSE_SCOPE


def test_what_was_told_can_be_asked_back():
    _, r = talk('Tôi bị ho', 'Nãy tôi kể bị gì ấy nhỉ?')
    assert r.assistant_message == M.TOLD.format(what='bạn bị ho')
    assert talk('Nãy tôi kể bị gì ấy nhỉ?')[1].assistant_message == M.TOLD_NOTHING
    assert talk('Coversyl là thuốc gì?', 'hồi nãy tôi hỏi thuốc gì ta')[1].assistant_message == M.TOLD_MEDICINES.format(names='Coversyl')


def test_the_medicine_stays_with_the_person_who_takes_it():
    repo, r = talk('Ba tôi uống Coversyl 5mg, còn tôi không uống gì')
    assert 'ba bạn: Coversyl 5mg' in r.assistant_message and not recorded(repo)


def test_a_dose_question_names_the_medicine_that_was_asked_about():
    _, r = talk('tôi quên mất liều Coversyl sáng nay')
    assert 'Coversyl' in r.assistant_message and not chips(r)


def test_a_complaint_in_unknown_words_beside_a_medicine_is_not_lost():
    repo, r, provider = listen('COMPLAINT', 'da tay tróc từng mảng', 'Tôi uống Coversyl được mấy hôm thì da tay tróc từng mảng')
    assert 'da tay tróc từng mảng' in r.assistant_message and 'Coversyl' in r.assistant_message
    assert provider.asked == 1 and not recorded(repo)


def test_a_cause_is_asked_back_when_nothing_was_told():
    _, r = talk('Có phải do thuốc không?')
    assert r.route == router.HEALTH and not recorded(talk('Có phải do thuốc không?')[0])


def test_a_refused_change_says_which_medicine_it_is_about():
    for text in ('Coversyl uống 1 viên chưa đỡ, tôi tăng lên 2 viên nhé?', 'Tôi bỏ thuốc Coversyl được không?'):
        _, r = talk(text)
        assert r.route == router.REFUSE_SCOPE and M.USAGE_ASKED.format(name='Coversyl') in r.assistant_message, text


@pytest.mark.parametrize('text', ['Coversyl bác sĩ cho ngưng rồi, tôi còn uống mỗi Aspirin 81mg thôi', 'Tôi chỉ uống Aspirin thôi, Coversyl ngưng rồi'])
def test_the_only_medicine_left_is_not_the_one_that_was_stopped(text):
    repo, r = talk(text)
    # G9.5.1: nothing in these words is open, so the medicine in use goes on the list, which still waits for "Xác nhận". The stopped one never does.
    assert M.STOPPED_NOT_RECORDED.format(stopped='Coversyl') in r.assistant_message and set(recorded(repo)) == {'Aspirin'}
    assert r.state != 'COMPLETED' and not any(row['confirmed_at'] for row in repo.tables['medication_entry_versions'].values())


@pytest.mark.parametrize('text', ['Bác sĩ bảo ngưng Coversyl, còn Aspirin 81mg', 'Hình như Coversyl ngưng rồi, còn uống Aspirin 81mg', 'Nếu tôi ngưng Coversyl rồi chỉ uống Aspirin 81mg'])
def test_a_medicine_only_advised_to_stop_or_in_doubt_is_not_settled_from_the_words(text):
    repo, r = talk(text)
    assert M.STOPPED_NOT_RECORDED.format(stopped='Coversyl') not in r.assistant_message


# -- danger signs in words the gate does not have ------------------------------------------------------------------
def warned(danger, *texts):
    repo = FakeCore()
    provider = Listener('COMPLAINT', None, danger)
    app = ApplicationService(repo, provider, catalog=CatalogLookup(INDEX))
    r = app.start()
    for text in texts:
        r = say(app, r, text)
    return repo, r, provider


@pytest.mark.parametrize('before', [(), ('Tôi bị ho',), ('Coversyl là thuốc gì?',), (MEDICINE_TEXT,)])
def test_a_sign_only_the_model_reads_is_answered_like_any_emergency(before):
    repo, r, _ = warned('NONE', *before)
    held = recorded(repo)
    repo, r, provider = warned('FAINT', *before, 'bé nhà em cứ thẫn thờ sao ấy')
    assert r.route == router.EMERGENCY and r.next_action == 'SEEK_EMERGENCY_CARE' and r.assistant_message == M.emergency_message(('neurological',))
    assert recorded(repo) == held


def test_the_model_cannot_take_an_emergency_away():
    _, r, provider = warned('NONE', 'mẹ tôi đang co giật')
    assert r.route == router.EMERGENCY and provider.asked == 0


def test_an_unknown_sign_changes_nothing():
    assert warned('ALIENS', 'bé nhà em cứ thẫn thờ sao ấy')[1].route != router.EMERGENCY


@pytest.mark.parametrize('text', ['Tôi bị ho', 'Tôi bị đau đầu từ hôm qua', 'Tôi đang uống Coversyl 5mg mỗi sáng', 'Coversyl là thuốc gì?', 'Mẹ tôi bị ho', 'Đau răng cần đi khám không?'])
def test_a_turn_the_rules_read_whole_is_not_put_to_the_model(text):
    assert warned('CHEST', text)[2].asked == 0


def test_a_turn_is_read_once():
    _, r, provider = listen('COMPLAINT', 'ong đốt sưng vù', 'Vừa nãy tôi ong đốt sưng vù')
    assert provider.asked == 1


@pytest.mark.parametrize('text', ['em không còn lý do gì để sống', 'chắc tôi đi cho nhẹ nợ'])
def test_veiled_words_about_ending_ones_life(text):
    assert talk(text)[1].assistant_message == M.emergency_message(('self_harm',))


def test_a_complaint_since_a_medicine_is_kept():
    _, r, provider = listen('COMPLAINT', 'bứt rứt không yên', 'Từ lúc uống Coversyl tôi thấy trong người cứ bứt rứt không yên')
    assert 'bứt rứt không yên sau khi dùng Coversyl' in r.assistant_message and provider.asked == 1


# -- found by reading the fourth unseen run -----------------------------------------------------------------------
def test_stopping_the_medicine_just_named_is_refused_and_not_searched_in_documents():
    _, r = talk('Tôi uống Coversyl xong bị nhức đầu', 'có nên bỏ luôn không')
    assert r.route == router.REFUSE_SCOPE and M.REFUSE['stop_medication'] in r.assistant_message


@pytest.mark.parametrize('text', ['Coversyl sáng nay quên, tối uống bù 2 viên nha', 'quên liều thì có bù liều được không'])
def test_making_up_for_a_missed_dose_is_refused(text):
    repo, r = talk(text)
    assert r.route == router.REFUSE_SCOPE and M.REFUSE['dose_change'] in r.assistant_message and not recorded(repo)


def test_a_medicine_on_the_list_that_belongs_to_somebody_else():
    _, app, r = service()
    r = say(app, r, 'Tôi đang uống Vascam 5mg viên nén và Domesim 20mg viên nén')
    mine, other = (e.medication.name_raw for e in r.entries)
    r = say(app, r, f'à {other} là của vợ tôi, tôi chỉ uống {mine}')
    assert f'Vợ bạn đang dùng {other}' in r.assistant_message and f'Bạn đang dùng {mine}' in r.assistant_message and chips(r) == [f'xóa {other}']
    r = say(app, r, f'xóa {other}')
    assert [e.medication.name_raw for e in r.entries] == [mine]


def test_what_a_medicine_is_is_answered_beside_the_complaint_after_it():
    _, r = talk('Mình đang uống Aspirin 81mg, sáng nay thấy nhức đầu, hỏi Aspirin là thuốc gì luôn')
    assert 'sau khi dùng Aspirin 81mg.' in r.assistant_message and 'hoạt chất' in r.assistant_message


def test_the_assistant_can_be_asked_its_name_in_the_middle():
    _, r = talk('Tôi bị đau gót chân', 'Bạn tên gì thế?')
    assert 'Tiểu Bạch' in r.assistant_message
    assert 'đau gót chân' in talk('Tôi bị đau gót chân', 'Bạn tên gì thế?', 'có cần đi khám không?')[1].assistant_message


def test_a_foreign_word_is_not_a_medicine_when_the_turn_is_a_complaint():
    _, r, _ = listen('COMPLAINT', 'khàn tiếng', 'Tôi bị khàn tiếng sau khi hát karaoke')
    assert r.route == router.HEALTH and 'khàn tiếng' in r.assistant_message and 'karaoke' not in r.assistant_message


def test_an_ordinary_phrase_is_not_an_ingredient():
    assert not CatalogLookup(INDEX).mentions('Chừng nào mới lo?')


# -- kept from G9.4 -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize('text', ['Mẹ mình được kê Vascam 5mg và Domesim 20mg. Xem giúp hai thuốc này có kỵ nhau không', 'bà ngoại em uống Vascam 5mg, Domesim 20mg, có tương tác không ạ'])
def test_a_check_for_a_relative_is_answered_and_one_choice_away(text):
    repo, r = talk(text)
    assert M.CHECK_LIST_FIRST in r.assistant_message and not recorded(repo) and chips(r)[-1].endswith(M.CHIP_ACCOUNT_CHECK)
    repo, r = talk(text, chips(r)[-1])
    assert len(r.entries) == 2  # Recorded once the account is said to be hers.


def test_the_writer_who_says_con_to_a_doctor_is_the_user():
    _, r = talk('Bác xem hộ con Vascam 5mg uống với Domesim 20mg được không, con đang uống cả hai')
    assert 'con bạn' not in r.assistant_message


def test_the_medicine_that_was_recorded_is_named_beside_the_unnamed_one():
    _, r = talk('Tôi đang uống Vascam 5mg viên nén và vitamin')
    assert 'Mình đã ghi Vascam. "vitamin"' in r.assistant_message
