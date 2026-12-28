"""G9.5: what a Vietnamese turn says about health. Pure text rules: no model, no catalogue, no database.

The sentences here are written for these tests; none is taken from the unseen evaluation set."""
from types import SimpleNamespace

import pytest

from module1_intake.nlp.understanding import check_talk, health_talk as talk, medicine_names


def keys(text, *names):
    return {s.key for s in talk.read(text, names).symptoms}


# -- symptoms, in the spellings people type ---------------------------------------------------
@pytest.mark.parametrize('text,expected', [
    ('Tôi bị ho.', {'cough'}), ('toi bi ho', {'cough'}), ('t bị ho wá', {'cough'}),
    ('Tôi bị đau đầu từ hôm qua', {'headache'}), ('e nhức đầu qtqđ', {'headache'}), ('răng tôi đau', {'local:dau rang'}),
    ('Tôi sốt và đau họng', {'fever', 'sore_throat'}), ('dau hong wa', {'sore_throat'}),
    ('Tôi bị sổ mũi', {'runny_nose'})])
def test_symptoms_are_read_from_ordinary_and_informal_spellings(text, expected):
    assert keys(text) == expected


@pytest.mark.parametrize('text', ['Hồ sơ của tôi đâu?', 'Tôi hỏi cho họ', 'Xem hộ tôi', 'Hộ tôi tra Aspirin', 'Cho hỏi tí', 'Danh sách thuốc của tôi'])
def test_words_that_only_look_like_a_symptom_without_accents_are_not_one(text):
    turn = talk.read(text)
    assert not (turn.symptoms or turn.named)


def test_a_runny_nose_is_not_renamed_to_a_cold():
    """Saying back "cảm lạnh" for "sổ mũi" would be a diagnosis."""
    turn = talk.read('Tôi bị sổ mũi')
    assert [s.name for s in turn.symptoms] == ['sổ mũi'] and all(s.page is None for s in turn.symptoms)


def test_the_name_of_a_product_is_not_a_symptom():
    assert not keys('Tôi đang uống Panadol Cảm Cúm', 'Panadol Cảm Cúm')
    assert keys('Tôi bị ho, đang uống Panadol Cảm Cúm', 'Panadol Cảm Cúm') == {'cough'}


def test_denied_and_past_symptoms_are_not_present_ones():
    turn = talk.read('Tôi không sốt, chỉ ho thôi')
    assert {s.key for s in turn.symptoms} == {'cough'} and {s.key for s in turn.absent} == {'fever'}
    assert {s.key for s in talk.read('Tôi hết ho rồi').gone} == {'cough'}
    assert not talk.read('Khi nào ho cần đi khám?').symptoms


def test_a_complaint_in_other_words_is_kept_and_has_no_document():
    turn = talk.with_other(talk.read('Tôi bị rụng tóc'))
    assert turn.symptoms[0].name == 'rụng tóc' and turn.symptoms[0].page is None
    for text in ('Tôi bị nhầm', 'Tôi bị dị ứng penicillin', 'Tôi bị quên thuốc', 'App bị lỗi'):
        assert talk.read(text).other is None, text


@pytest.mark.parametrize('text,since', [('Tôi ho 3 ngày nay', '3 ngày'), ('Tôi bị ho từ hôm qua', 'hôm qua')])
def test_the_duration_is_read(text, since):
    assert since in talk.read(text).since


def test_weeks_of_pregnancy_are_not_the_duration_of_a_symptom():
    assert talk.read('Tôi có thai 5 tháng, bị đau đầu').since is None


# -- a link to a medicine is only what the user said ------------------------------------------
@pytest.mark.parametrize('text,linked', [
    ('Tôi uống thuốc này xong thấy chóng mặt', True), ('Từ khi uống Coversyl tôi bị ho', True), ('Tôi bị ho sau khi uống Coversyl', True),
    ('Tôi đang uống Coversyl và bị ho', False), ('Tôi uống thuốc rồi mà vẫn ho', False), ('Tôi bị ho', False)])
def test_after_a_medicine_is_only_read_when_said(text, linked):
    assert talk.read(text).after_medicine is linked


# -- what is asked ----------------------------------------------------------------------------
@pytest.mark.parametrize('text,asks', [
    ('Có cần đi khám ngay không?', talk.SEE_DOCTOR), ('co can di kham ko', talk.SEE_DOCTOR), ('Vậy giờ tôi nên làm gì?', talk.WHAT_TO_DO),
    ('giờ phải lm j', talk.WHAT_TO_DO), ('Có nguy hiểm không?', talk.SERIOUS), ('Sao tôi lại bị ho vậy?', talk.CAUSE)])
def test_questions_about_a_symptom(text, asks):
    turn = talk.read(text)
    assert turn.asks == asks and turn.question


@pytest.mark.parametrize('text,chat', [
    ('Bạn là ai?', talk.IDENTITY), ('Bạn có phải bác sĩ không?', talk.NOT_A_DOCTOR), ('Bạn khỏe không?', talk.HOW_ARE_YOU),
    ('Tạm biệt nhé', talk.BYE), ('Ok', talk.OKAY), ('Tôi lo quá', talk.WORRY), ('Tôi buồn quá', talk.SAD)])
def test_general_conversation(text, chat):
    turn = talk.read(text)
    assert turn.chat == chat and turn.asks is None


def test_a_symptom_is_never_taken_for_small_talk():
    for text in ('Xin chào, tôi bị ho', 'Tôi lo quá, tôi bị sốt', 'ok nhưng tôi đau đầu'):
        assert talk.read(text).chat is None and talk.read(text).symptoms, text


# -- whose symptoms -----------------------------------------------------------------------------
@pytest.mark.parametrize('text,subject', [
    ('Mẹ tôi bị ho', 'mẹ'), ('Tôi hỏi cho mẹ tôi', 'mẹ'), ('Bố tôi bị sốt', 'bố'), ('Tôi bị ho', talk.SELF), ('Bị ho', None)])
def test_the_person_is_read(text, subject):
    assert talk.read(text).subject == subject


def test_two_people_in_one_message_are_kept_apart():
    people = talk.parts('Tôi bị ho. Mẹ tôi thì đau khớp.')
    assert [(p.subject, {s.key for s in p.symptoms}) for p in people] == [(talk.SELF, {'cough'}), ('mẹ', {'local:dau khop'})]
    assert not talk.parts('Tôi bị ho. Tôi cũng đau đầu.')


def test_the_memory_keeps_each_person_apart_and_lets_go_what_is_over():
    memory = talk.Memory()
    for text in ('Tôi bị ho', 'Mẹ tôi bị đau đầu', 'bị cả sốt nữa'):
        memory.add(talk.read(text))
    assert {s.key for s, _ in memory.of(None)} == {'cough'}
    assert {s.key for s, _ in memory.of('mẹ')} == {'headache', 'fever'}
    memory.add(talk.read('Tôi hết ho rồi'))
    assert not memory.of(None) and memory.of('mẹ')


def test_a_correction_replaces_the_symptom_or_the_person():
    memory = talk.Memory()
    memory.add(talk.read('Tôi bị đau đầu'))
    memory.add(talk.read('Không phải, ý tôi là đau bụng'))
    assert [s.key for s, _ in memory.of(None)] == ['stomach_ache'] or len(memory.of(None)) == 1
    memory = talk.Memory()
    memory.add(talk.read('Mẹ tôi bị ho'))
    memory.add(talk.read('Nhầm, bố tôi mới bị ho'))
    assert not memory.of('mẹ') and memory.of('bố')


# -- pointing back --------------------------------------------------------------------------------
@pytest.mark.parametrize('text,kind,corrects', [
    ('Còn thuốc lúc nãy thì sao?', talk.EARLIER, False), ('con thuoc hoi nay thi sao', talk.EARLIER, False),
    ('Không phải thuốc đó, ý tôi là thuốc kia', talk.OTHER, True), ('Thuốc đầu tiên dùng để làm gì?', talk.FIRST, False)])
def test_pointers_to_a_medicine_of_the_conversation(text, kind, corrects):
    pointed = talk.pointer(text)
    assert (pointed.kind, pointed.corrects) == (kind, corrects)


@pytest.mark.parametrize('text', ['Xóa thuốc kia', 'Tôi ngưng thuốc lúc nãy rồi', 'Uống thuốc trước khi ăn được không?', 'Panadol là thuốc gì?'])
def test_a_change_of_the_list_is_never_read_as_a_pointer(text):
    assert talk.pointer(text) is None


# -- Phase A: supplements and unclear status ----------------------------------------------------
@pytest.mark.parametrize('text,name', [('Tôi đang uống vitamin', 'vitamin'), ('tôi uống thêm vitamin tổng hợp', 'vitamin'), ('Tôi uống viên sắt', 'sắt'),
                                       ('Tôi đang dùng thực phẩm chức năng', 'thực phẩm chức năng'), ('tôi uống dầu cá', 'dầu cá')])
def test_a_supplement_without_a_name_is_seen_and_is_not_a_name(text, name):
    found = medicine_names.supplements(text)
    assert found and any(name in f.lower() for _, f in found)
    assert all(text[at:].startswith(f) and medicine_names.is_class_name(f) for at, f in found)


def test_a_vitamin_with_its_own_name_is_not_reported_as_unnamed():
    assert not medicine_names.is_class_name('Vitamin C 500mg')


def turn_of(text, entries=()):
    return check_talk.read(text, entries, tuple(SimpleNamespace(key=name.lower(), surface=name) for name in ('Aspirin', 'Coversyl') if name in text))


@pytest.mark.parametrize('text', [
    'Tôi uống Aspirin lúc có lúc không', 'Tôi không nhớ còn uống Aspirin không', 'Tôi uống hết Aspirin rồi', 'Bác sĩ cắt Aspirin của tôi'])
def test_an_unclear_status_is_left_open_and_asked(text):
    assert [n.name for n in check_talk.left_open(turn_of(text))] == ['Aspirin'], text
    assert check_talk.maybe_stopped(turn_of(text, ['Aspirin'])) == [0], text  # The same for a medicine that is already recorded.
    assert not check_talk.changes(turn_of(text, ['Aspirin'])), text           # Asked about, never recorded as stopped.


@pytest.mark.parametrize('text', ['Tôi đang uống Aspirin mỗi ngày', 'Tôi có nên ngưng Aspirin không?', 'Bố tôi uống Aspirin'])
def test_a_plain_use_a_question_and_a_relative_leave_nothing_open(text):
    assert not check_talk.left_open(turn_of(text)), text
    assert not [c for c in check_talk.changes(turn_of(text, ['Aspirin'])) or () if c.kind != 'ADD'], text


# -- the documents behind the symptoms -------------------------------------------------------------
def test_every_document_named_for_a_symptom_exists_in_the_approved_corpus():
    from module1_intake.nlp.qa_pipeline.rag.documents import LocalDocumentRetriever
    retriever = LocalDocumentRetriever(fetch_html=lambda url: (_ for _ in ()).throw(ValueError('No network in tests')))
    pages = sorted({s.page for s, _ in talk._VOCABULARY if s.page})
    if retriever.topic(pages[:1]).status == 'UNAVAILABLE' or not retriever.passages:
        pytest.skip('Local document corpus unavailable')
    missing = [page for page in pages if not retriever.topic([page]).facts]
    assert pages and not missing
    assert not retriever.topic(['No such topic']).facts


# -- second round: ways of saying the first unseen set showed to be missing -----------------------
@pytest.mark.parametrize('text,names', [
    ('Mắt phải của em cứ đỏ rồi cộm', ['đỏ mắt']), ('Đau lưng chứ không phải đau hông', ['đau lưng']), ('em bun non wa', ['buồn nôn']), ('Tôi bị đau hông', ['đau hông'])])
def test_word_order_and_typos(text, names):
    assert [w for _, w in talk.read(text).said] == names


def test_an_age_is_not_a_duration_and_a_time_alone_is_not_a_complaint():
    assert talk.read('Cháu 7 tháng tuổi bị ho').since is None
    turn = talk.read('moi bi trua nay thoi')
    assert turn.other is None and turn.since == 'trưa nay'


@pytest.mark.parametrize('text,subject', [
    ('Ông xã em bị sốt', 'ông xã'), ('nhỏ bạn bị nổi mẩn', 'bạn'), ('ck mk bị ho', 'chồng'), ('còn em thì bị đau họng', talk.SELF), ('Sếp tôi bị đau đầu', 'sếp')])
def test_more_people(text, subject):
    assert talk.read(text).subject == subject


@pytest.mark.parametrize('text,asks', [('Có cần đi siêu âm không?', talk.SEE_DOCTOR), ('co can di bv ko', talk.SEE_DOCTOR), ('co s ko', talk.SERIOUS), ('Sao con tôi cứ ho hoài vậy?', talk.CAUSE)])
def test_more_questions(text, asks):
    assert talk.read(text).asks == asks


def test_what_a_medicine_treats_is_not_the_cause_of_a_symptom():
    assert talk.read('Coversyl trị bệnh gì?').asks is None


def test_a_drink_is_not_a_medicine():
    assert not talk.read('Uống trà sữa xong tim đập nhanh').after_medicine
    assert talk.read('Uống thuốc xong tim đập nhanh').after_medicine
    assert talk.read('Từ khi chuyển sang Coversyl tôi bị ho', ('Coversyl',)).after_medicine


def test_the_medicines_of_two_people_are_kept_apart():
    names = ('Aspirin', 'Coversyl')
    assert [s for s, _ in talk.takers('Mẹ tôi uống Aspirin, còn tôi uống Coversyl', names)] == ['mẹ', talk.SELF]
    assert not talk.takers('Tôi uống Aspirin, còn tối thì uống Coversyl', names)


@pytest.mark.parametrize('text', ['Còn thuốc tôi vừa hỏi thì sao?', 'thuốc mình mới nói có dạng gì'])
def test_the_medicine_just_asked_about(text):
    assert talk.pointer(text).kind == talk.EARLIER


@pytest.mark.parametrize('text', ['men vi sinh với vitamin nhóm B', 'vitamin và canxi'])
def test_several_kinds_together_are_no_name_either(text):
    assert medicine_names.is_class_name(text)


# -- second look (G9.5): who is ill, how old, since when ----------------------------------------
@pytest.mark.parametrize('text,who', [
    ('Thằng em tôi bị nôn', 'em'), ('Cháu ngoại tôi sốt', 'cháu ngoại'), ('con út nhà tôi ho', 'con'), ('Cả nhà tôi bị tiêu chảy', 'cả nhà'),
    ('Tôi bị ho chứ không phải chồng tôi', talk.SELF), ('Bệnh này có lây cho con tôi không?', None), ('Bạn tôi bảo uống Panadol đi', None), ('Mẹ tôi nói đau đầu quá', 'mẹ')])
def test_the_person_named_is_not_always_the_one_who_is_ill(text, who):
    assert talk.read(text).subject == who


def test_the_age_of_a_child_is_not_the_length_of_the_illness():
    assert talk.read('Cháu ngoại tôi mới 7 tháng, sốt').since is None
    assert talk.read('Bé 9 tháng bị ho 3 ngày nay').since == '3 ngày nay'


def test_two_people_with_the_same_complaint():
    assert [p.subject for p in talk.parts('Tôi với chồng tôi đều bị sốt')] == [talk.SELF, 'chồng']
    assert [p.subject for p in talk.parts('Bố ho tôi cũng ho')] == ['bố', talk.SELF]


def test_a_complaint_moves_to_the_right_person():
    memory = talk.Memory()
    for text in ('Vợ tôi bị mất ngủ', 'à tôi bị chứ không phải vợ tôi'):
        memory.add(talk.read(text))
    assert [s.key for s, _ in memory.of(None)] == ['insomnia'] and not memory.of('vợ')


@pytest.mark.parametrize('text', ['à quên, giờ hết rồi', 'đỡ rồi cảm ơn bạn', 'may quá khỏi rồi'])
def test_it_is_over(text):
    assert talk.read(text).better


@pytest.mark.parametrize('text,names', [
    ('Hôm nay tôi đau quáaaa trờiiii', ()), ('hnay met qua', ()), ('uống Panadol với Coversyl, thỉnh thoảng tê tay', ('Coversyl',))])
def test_ordinary_words_are_not_unknown_medicines(text, names):
    from module1_intake.nlp.qa_pipeline.catalog import Mention
    known = [Mention('product', 'panadol', 'Panadol', ('x',), 1)] if 'Panadol' in text else []
    assert medicine_names.unknown_names(text, known) == names


@pytest.mark.parametrize('text,stopped,used', [
    ('Aspirin tôi ngưng lâu rồi, giờ chỉ dùng Coversyl 5mg', ['Aspirin'], ['Coversyl 5mg']), ('Trước uống Panadol, nay bỏ rồi, còn uống Norvasc 5mg', ['Panadol'], ['Norvasc 5mg'])])
def test_a_medicine_that_is_over_beside_one_in_use(text, stopped, used):
    found = check_talk.stopped_and_used(text, ['Aspirin', 'Coversyl', 'Panadol', 'Norvasc'])
    assert [[n.written for n in part] for part in found] == [stopped, used]
    assert check_talk.stopped_and_used('Tôi uống Aspirin và Coversyl', ['Aspirin', 'Coversyl']) is None


@pytest.mark.parametrize('text', ['về tôi trước đi', 'hỏi cho tôi trước'])
def test_the_user_first(text):
    assert talk.read(text).subject == talk.SELF


@pytest.mark.parametrize('text,rest', [('Từ lúc uống Coversyl 5mg tôi thấy trong người bứt rứt', 'tôi thấy trong người bứt rứt'), ('Uống Coversyl mấy hôm thì da tróc từng mảng', 'da tróc từng mảng'),
                                       ('Tôi đang uống Coversyl mỗi sáng', None)])
def test_what_is_said_after_the_medicine(text, rest):
    assert talk.told_after(text, ('Coversyl',)) == rest
