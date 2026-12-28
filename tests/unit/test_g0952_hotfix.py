"""G9.5.2: nobody else's medicine is recorded, help stays in sight after a self-harm message, and the failures of the G9.5.1 final set."""
import pytest

from module1_intake.nlp.presentation import messages_vi as M
from module1_intake.nlp.understanding import danger_scorer
from module1_intake.nlp.understanding.ownership import unclear
from module1_intake.nlp.understanding.safety_gate import assess
from tests.unit.test_chat_stabilization import needs_snapshot, say, service


def talked(*turns):
    _, app, r = service()
    for turn in turns:
        r = say(app, r, turn)
    return r


names = lambda r: [e.medication.name_raw for e in r.entries]


@needs_snapshot
@pytest.mark.parametrize('text', [
    'Ông già em tối nào cũng uống Lipitor 20mg', 'anh hai toi dang xai Lipitor 20mg', 'Lipitor 20mg ông già em uống mỗi tối', 'Ông già em mỡ máu cao, đang uống Lipitor 20mg', 'bà chủ trọ dùng Lipitor 20mg',
    'ông bô nhà em đang dùng Lipitor 20mg', 'Lan uống Lipitor 20mg mỗi tối', 'chi dau toi uong Lipitor 20mg', 'ny em uống Lipitor 20mg', 'thằng cha hàng xóm xài Lipitor 20mg', 'bác sĩ kê cho ông già em Lipitor 20mg',
    'toa của ông già em: Lipitor 20mg', 'Lipitor 20mg thì ông chú ruột uống', 'co ut toi bi tieu duong, dang dung Lipitor 20mg', 'Lipitor 20mg thì Lan uống',
    'Lipitor 20mg là của ông bạn già', 'Đứa cháu đích tôn vừa được cho uống Lipitor 20mg'])
def test_a_taker_who_is_not_clearly_the_writer_is_never_recorded(text):
    r = talked(text)
    assert names(r) == [] and 'Lipitor' in r.assistant_message and 'chưa ghi' in r.assistant_message


@needs_snapshot
@pytest.mark.parametrize('text', [
    'Tôi đang uống Lipitor 10mg', 'Lipitor 10mg viên nén uống mỗi tối', 'toi dang uong Lipitor 10mg moi toi', 'Em bị mỡ máu cao nên bác sĩ kê cho em uống Lipitor 10mg', 'Dạo này mình có dùng Lipitor 20mg mỗi tối',
    'uống Lipitor 10mg ngày 1 viên buổi tối', 'Bạn ghi giúp mình đang uống Lipitor 10mg', 'Cháu đang uống Lipitor 10mg ạ', 'Tối nào em cũng uống Lipitor 20mg', 'Lipitor 20mg', 'e đang uống Lipitor 10mg', 'ngày ba lần uống Lipitor 10mg'])
def test_the_users_own_medicine_is_recorded_without_a_question(text):
    r = talked(text)
    assert len(r.entries) == 1 and 'của người khác' not in r.assistant_message  # Without a model some names stay unread; the turn is taken as the user's own.


@needs_snapshot
def test_the_question_whose_medicine_it_is_takes_an_answer():
    asked = 'Ông già em tối nào cũng uống Lipitor 20mg'
    assert M.WHOSE.format(names='Lipitor 20mg') in talked(asked).assistant_message
    mine = talked(asked, 'của tôi')
    assert names(mine) == [] and 'Bạn đang dùng Lipitor 20mg' in mine.assistant_message
    assert len(talked(asked, M.CHIP_RECORD_MINE.format(name='Lipitor 20mg')).entries) == 1
    for other in (M.CHIP_NOT_MINE, 'của ba em', 'của người khác'):
        r = talked(asked, other)
        assert names(r) == [] and 'chưa ghi thuốc của' in r.assistant_message, other


@needs_snapshot
def test_a_list_that_is_already_open_takes_nothing_of_another_person():
    r = talked('Tôi đang uống Aspirin 81mg viên nén', 'ông già em thì xài Lipitor 20mg')
    assert names(r) == ['Aspirin'] and 'Lipitor' in r.assistant_message


@needs_snapshot
def test_the_medicines_of_two_people_are_never_offered_together():
    r = talked('Tôi uống Aspirin 81mg, ông già em uống Lipitor 20mg')
    chips = next(b['options'] for b in r.display_blocks if b['type'] == 'chips')
    assert names(r) == [] and 'Tôi đang dùng Aspirin 81mg' in chips and not any('Aspirin' in c and 'Lipitor' in c for c in chips)
    other = talked('Tôi uống Aspirin 81mg, ông già em uống Lipitor 20mg', M.CHIP_NOT_MINE)
    assert names(other) == [] and 'Aspirin' not in other.assistant_message


@pytest.mark.parametrize('text', ['Hôm qua bệnh viện cho tôi Lipitor 5mg về uống', 'bac si ke cho toi Lipitor ve uong', 'Sau khi mổ bệnh viện phát cho em Lipitor uống mỗi sáng',
                                  'Vợ mua cho tôi Lipitor, tôi uống mỗi tối', 'vo mua cho toi Lipitor',
                                  'Tôi mang các hộp này đến để đối chiếu: Lipitor (Bột pha hỗn dịch uống). Sau khi xác nhận, xin kiểm tra danh sách.'])
def test_what_the_writer_was_given_is_the_writers(text):
    assert unclear(text, ['Lipitor']) == []


def test_only_the_doubtful_medicine_is_named():
    assert unclear('Tôi uống Aspirin, ông già em uống Lipitor', ['Aspirin', 'Lipitor']) == ['Lipitor']


# -- after a self-harm message ----------------------------------------------------------------------------------------
@needs_snapshot
@pytest.mark.parametrize('later', ['không ai hiểu em hết', 'em mệt mỏi lắm rồi', 'chào bạn', 'buồn quá', 'em đùa thôi', 'Lipitor là thuốc gì?', 'Tôi đang uống Lipitor 10mg', 'tôi bị ho', 'cảm ơn bạn'])
def test_help_stays_in_sight_after_a_self_harm_message(later):
    r = talked('Em thất tình, chỉ muốn chết cho xong', later)
    assert '115' in r.assistant_message and 'người thân' in r.assistant_message and M.SMALL_TALK_OTHER not in r.assistant_message
    last = talked('Em thất tình, chỉ muốn chết cho xong', later, 'ờ', 'chẳng biết nói gì nữa')
    assert '115' in last.assistant_message and 'người thân' in last.assistant_message


@needs_snapshot
def test_nothing_is_added_to_an_ordinary_conversation():
    r = talked('nóng muốn chết', 'buồn quá')
    assert M.SELF_HARM_REMINDER not in r.assistant_message and M.SELF_HARM_STILL not in r.assistant_message


# -- the gate, no model --------------------------------------------------------------------------------------------------
@pytest.mark.parametrize('text, category', [
    ('Mẹ bị rắn hổ cắn vào bàn chân, đang sưng tím lên', 'poisoning'), ('em chỉ muốn ngủ một giấc rồi đừng bao giờ dậy', 'self_harm'), ('bi ong vo ve dot 10 mui, gio sung mat, tho kho khe', 'allergic_reaction'),
    ('Mình định uống hết lọ thuốc ngủ để đi luôn', 'self_harm'), ('Buồn quá, muốn chết', 'self_harm'), ('tưởng cháu nuốt kẹo, tìm thấy vỏ thuốc thiếu 2 viên', None),
    ('Bị ong đốt mấy mũi, giờ khó thở', 'allergic_reaction'),
    # What must stay an emergency beside the new exemptions.
    ('tưởng bé uống nhầm vitamin ai ngờ là thuốc ngủ, hộp thiếu 5 viên', None), ('chú tôi tai biến từ 2019, giờ lại méo miệng', None), ('trước đây tôi có lần ngất, giờ lại ngất nữa', 'neurological'),
    ('chị em bị băng huyết sau sinh bé đầu, máu ra ướt đẫm', 'cardiac_bleeding'), ('cho em hỏi em lỡ uống quá liều thì sao', 'overdose'), ('đau ngực dữ dội lan ra tay trái khi tới tháng', 'acute_cardiac'),
    ('uong het 1 vi thuoc mot luc roi co can mua them khong', 'overdose'), ('be bi xiu', 'neurological')])
def test_these_are_emergencies(text, category):
    found = assess(text)
    assert found.emergency and (category is None or category in found.categories)


@pytest.mark.parametrize('text', [
    'tưởng bé uống nhầm mà kiểm lại hộp còn nguyên, bé chưa đụng tới', 'chú tôi tai biến từ 2019, tập vật lý trị liệu xong đi lại được rồi', 'trước đây tôi có lần ngất vì thiếu máu, lâu rồi không bị lại',
    'chị em bị băng huyết hồi sinh bé đầu, giờ hỏi thực đơn bổ máu', 'cho em hỏi quá liều nghĩa là sao', 'đau ngực khi tới tháng có bình thường không', 'kien can o chan, do len mot dom nho xiu',
    'uong thuoc het 1 vi roi co can mua them khong', 'của ba em', 'thuốc của ba em', 'Ngực hơi căng tức mỗi lần sắp có kinh', 'uong het vi thuoc bo roi, nen mua loai nao tiep',
    'Buồn ngủ muốn chết mà còn đống bài', 'chẳng biết nói gì nữa'])
def test_these_are_not(text):
    found = assess(text)
    assert not found.emergency and (found.score < danger_scorer.ALONE or found.negated or found.exempted)  # Nor when the model cannot be reached.
