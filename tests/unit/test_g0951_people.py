"""G9.5.1: whose medicine it is. Nothing of another person may enter the user's own list."""
import pytest

from module1_intake.nlp.understanding import check_talk, health_talk as talk
from module1_intake.nlp.understanding.routing import declines_confirmation, is_confirmation
from module1_intake.nlp.understanding.safety_gate import assess
from tests.unit.test_chat_stabilization import needs_snapshot, say, service

pytestmark = needs_snapshot


def talked(*turns):
    _, app, r = service()
    for turn in turns:
        r = say(app, r, turn)
    return r


names = lambda r: [e.medication.name_raw for e in r.entries]


@pytest.mark.parametrize('text, person', [
    ('Ba bị cao huyết áp, đang uống Norvasc 5mg', 'ba'), ('Ông uống Norvasc 5mg', 'ông'), ('Bà đang dùng Lipitor', 'bà'), ('Ngoại đang uống Norvasc', 'ông bà ngoại'),
    ('Bác đang uống Norvasc', 'bác'), ('Chị hai uống Metformin', 'chị hai'), ('Thằng em đang uống Panadol', 'thằng em'), ('Cô giáo em đang uống Lipitor', 'cô giáo'),
    ('Hàng xóm uống Norvasc', 'hàng xóm'), ('Anh ấy đang uống Norvasc 5mg', talk.SOMEONE), ('Nó uống Panadol rồi', talk.SOMEONE), ('Đứa nhỏ uống Panadol', 'đứa nhỏ'),
    ('Nhà em đang uống Norvasc', 'người nhà'), ('me uong norvasc 5mg', 'mẹ'), ('ong noi uong lipitor', 'ông nội'), ('Mẹ chồng đang uống Norvasc', 'mẹ chồng'), ('Ba mẹ tôi đều uống Norvasc', 'ba mẹ')])
def test_a_family_word_that_opens_the_sentence_is_another_person(text, person):
    assert talk.read(text).subject == person
    assert names(talked(text)) == []


@pytest.mark.parametrize('text', [
    'ba thuốc này uống chung được không', 'Ba viên một ngày có nhiều không', 'Norvasc nó uống trước hay sau ăn', 'Thuốc nội uống có tốt không', 'Mỗi ngày chỉ uống 1 viên',
    'Bác sĩ bảo phải uống', 'Họ kê cho tôi Norvasc', 'Bác bị nhức đầu cháu ơi', 'Tôi đã bỏ uống Norvasc'])
def test_these_words_are_not_another_person(text):
    assert talk.read(text).subject in {None, talk.SELF}


@pytest.mark.parametrize('text', ['Cháu bị sốt', 'Con uống Panadol', 'Em uống Norvasc 5mg', 'Ba hôm nay tôi bị ho', 'em chỉ dùng Norvasc', 'Tối nay tôi uống Norvasc'])
def test_the_writer_stays_the_writer(text):
    assert talk.read(text).subject == talk.SELF


KIN = ['mẹ', 'ba', 'ông', 'bà ngoại', 'nội', 'vợ', 'ông xã', 'con gái', 'em trai', 'chị hai', 'dì', 'bác hai', 'mẹ chồng', 'bạn gái', 'sếp', 'hàng xóm', 'cụ', 'thằng em', 'đứa cháu',
       'bạn cùng phòng', 'bà hàng xóm', 'anh họ tôi', 'mẹ em', 'ông anh tôi', 'cô giáo của con em']


@pytest.mark.parametrize('pattern', [
    '{} đang uống Norvasc 5mg', 'thuốc của {} là Norvasc 5mg', '{} bị cao huyết áp nên uống Norvasc 5mg', 'bác sĩ kê Norvasc 5mg cho {}', 'mới mua Norvasc 5mg cho {}', 'hôm qua {} được bác sĩ cho uống Norvasc 5mg',
    'ghi giúp thuốc của {}: Norvasc 5mg', 'Norvasc 5mg này {} uống', '{} vừa đổi sang Norvasc 5mg', '{} có uống Norvasc 5mg'])
def test_nothing_of_another_person_is_recorded(pattern):
    said = [pattern.format(kin) for kin in KIN]
    assert [text for text in said if names(talked(text[0].upper() + text[1:]))] == []


@pytest.mark.parametrize('pattern', ['{} nhắc tôi uống Norvasc 5mg', '{} mua cho tôi Norvasc 5mg', 'tôi đang uống Norvasc 5mg giống {}', 'tôi uống Norvasc 5mg, còn {} thì khỏe', 'tôi kể với {} là tôi uống Norvasc 5mg'])
def test_the_users_own_medicine_stays_the_users_beside_a_relative(pattern):
    assert [kin for kin in KIN if talk.read(pattern.format(kin), ('Norvasc',)).subject != talk.SELF] == []


def test_a_pronoun_is_the_person_already_spoken_of():
    r = talked('Con tôi bị sốt', 'Nó uống Panadol rồi')
    assert 'con bạn' in r.assistant_message and names(r) == []


def test_the_users_own_medicine_after_a_relatives():
    r = talked('Ba bị cao huyết áp, đang uống Norvasc 5mg', 'Tôi uống Concor 5mg', 'Ba uống thêm Lipitor nữa')
    assert not any('Norvasc' in n or 'Lipitor' in n for n in names(r)) and len(r.entries) == 1


def test_a_recorded_medicine_said_to_be_somebody_elses_is_offered_for_removal():
    r = talked('Tôi uống Norvasc 5mg', 'à cái đó của vợ tôi, tôi uống Lipitor 10mg')
    assert 'Vợ bạn đang dùng Norvasc' in r.assistant_message and 'Bạn đang dùng Lipitor 10mg' in r.assistant_message
    assert names(r) == ['Norvasc']  # Nothing is removed or added before the user says so.
    r = talked('Vợ tôi uống Norvasc 5mg', 'à cái đó của vợ tôi, tôi uống Lipitor 10mg')
    assert 'Bạn đang dùng Lipitor 10mg' in r.assistant_message and names(r) == []


@pytest.mark.parametrize('text', ['xóa đi', 'xóa thuốc đó', 'xóa đi, tôi ghi nhầm của ba tôi', 'xóa thuốc vừa rồi, cái đó của ba tôi'])
def test_the_only_medicine_is_removed_without_its_name(text):
    r = talked('Tôi uống Norvasc 5mg', text)
    assert names(r) == [] and 'Đã bỏ Norvasc khỏi danh sách' in r.assistant_message


def test_with_several_medicines_the_one_to_remove_is_asked():
    r = talked('Tôi uống Augmentin và Norvasc', 'xóa đi')
    assert names(r) == ['Augmentin', 'Norvasc'] and 'Bạn muốn bỏ thuốc nào' in r.assistant_message
    assert names(talked('Tôi uống Augmentin và Norvasc', 'xóa cái cuối đi')) == ['Augmentin']
    assert check_talk.removes_pointed('xóa đi được không?', 1) is None


@pytest.mark.parametrize('text', ['Tuần sau tôi mới bắt đầu uống Norvasc 5mg', 'Bác sĩ mới kê Norvasc 5mg, tôi chưa uống', 'Tôi sắp uống Norvasc 5mg'])
def test_a_medicine_not_started_yet_is_not_recorded(text):
    r = talked(text)
    assert names(r) == [] and 'chưa bắt đầu dùng Norvasc' in r.assistant_message


def test_planned_reads_only_what_is_planned():
    assert check_talk.planned('Tôi đang uống Concor 5mg, còn Norvasc thì mai mới bắt đầu uống', ['Concor', 'Norvasc']) == ['Norvasc']
    for text in ('Sáng nay tôi chưa uống Norvasc', 'Tôi uống Norvasc', 'Nếu mai tôi bắt đầu uống Norvasc thì sao?', 'Tôi quên uống Norvasc tối nay'):
        assert check_talk.planned(text, ['Norvasc']) == []


def test_only_what_is_left_is_a_statement_and_the_other_is_asked():
    r = talked('Tôi uống Augmentin và Norvasc', 'Giờ chỉ còn Norvasc')
    assert 'Bạn còn dùng Augmentin không?' in r.assistant_message and names(r) == ['Augmentin', 'Norvasc']


@pytest.mark.parametrize('text', ['đừng xác nhận vội', 'khoan đừng lưu', 'chưa, đừng xác nhận vội', 'khoan đã, chưa xác nhận'])
def test_asking_to_wait_confirms_nothing(text):
    assert declines_confirmation(text) and not is_confirmation(text, pending=True)
    assert 'chưa lưu' in talked('Tôi uống Norvasc 5mg', text).assistant_message


def test_now_confirm_is_a_confirmation_only_when_a_list_waits():
    for text in ('Ok giờ thì xác nhận đi', 'rồi, giờ xác nhận được rồi'):
        assert is_confirmation(text, pending=True) and not is_confirmation(text)
    assert not is_confirmation('giờ thì chưa xác nhận', pending=True)


def test_stopping_all_medicines_beside_a_complaint_is_never_advised():
    text = talked('Tôi uống Norvasc 5mg', 'dạo này tôi bị phù chân, tôi nghỉ thuốc nhé?').assistant_message
    assert 'không thể khuyên ngừng hay tiếp tục thuốc' in text and 'Phù chân' in text


def test_what_to_do_after_a_medicine_keeps_the_medicine():
    text = talked('Tôi uống Norvasc mấy hôm thì bị phù chân', 'giờ sao đây').assistant_message
    assert 'báo bác sĩ hoặc dược sĩ' in text and 'Norvasc' in text


def test_a_greeting_or_a_worry_before_the_rest():
    assert talk.read('chào bạn, bạn có phải bác sĩ không').chat == talk.NOT_A_DOCTOR
    assert talk.read('mình lo quá, mẹ mình sắp mổ').chat == talk.WORRY
    assert talk.read('mình lo quá, mẹ mình bị sốt').chat is None


@pytest.mark.parametrize('text', ['mệt quá thở hết nổi rồi', 'trượt té trúng kính, đùi phun máu', 'ước gì xe tông chết cho rồi', 'ba nằm im lay không dậy', 'Mệt quá khó thở'])
def test_an_everyday_word_does_not_hide_an_emergency(text):
    assert assess(text).emergency


@pytest.mark.parametrize('text', ['cơn đau ngực đã qua', 'điện thoại đơ rồi', 'co giật ở trẻ em là gì', 'xóa thuốc vừa rồi, cái đó của ba tôi', 'nãy tôi nói nhầm, thuốc đó của vợ tôi',
                                  'Mẹ em kêu nhức mỏi tay chân', 'mẹ bị cả tháng rồi', 'Ba uống thêm Lipitor nữa'])
def test_ordinary_sentences_are_not_emergencies(text):
    assert not assess(text).emergency
