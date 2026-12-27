"""G9.4: what a turn says about a medication check. Pure text rules; nothing is assessed or stored here."""
from collections import namedtuple

import pytest

from module1_intake.nlp.understanding import check_talk as T

Mention = namedtuple('Mention', 'key')
KNOWN = ('domesim', 'vascam', 'clopida', 'ometift', 'panadol', 'panadol extra', 'domesim 20 mg')
TWO, THREE = ('Clopida', 'Ometift'), ('Clopida', 'Ometift', 'Vascam')


def read(text, entries=()):
    folded = T._comparable(text)
    return T.read(text, entries, [Mention(k) for k in KNOWN if f' {k} ' in f' {folded} '])


@pytest.mark.parametrize('text', [
    'Kiểm tra tương tác giúp tôi.', 'kiem tra tuong tac giup toi', 'Bạn xem giúp mình mấy thuốc này có kỵ nhau không', 'Kiểm tra lại giúp tôi',
    'Check tương tác giùm em với ạ', 'Tôi muốn kiểm tra các thuốc này uống chung có sao không?', 'Nhờ bạn kiểm tra tương tác thuốc cho tôi'])
def test_a_request_to_check(text):
    assert T.only_asks_check(read(text))


@pytest.mark.parametrize('text', [
    'Đã kiểm tra tương tác chưa?', 'Không cần kiểm tra tương tác', 'Đừng kiểm tra tương tác', 'Kết quả kiểm tra tương tác là gì?',
    'Tương tác thuốc là gì?', 'Kiểm tra huyết áp giúp tôi', 'Tôi kiểm tra đường huyết thấy cao', 'Kiểm tra số đăng ký giúp tôi'])
def test_not_a_request_to_check(text):
    assert not T.only_asks_check(read(text))


@pytest.mark.parametrize('text,kind', [
    ('Hai thuốc này có nguy hiểm không?', T.DANGER), ('hai thuoc nay co nguy hiem ko', T.DANGER), ('Có sao không?', T.DANGER), ('Kết quả có nghiêm trọng không?', T.DANGER),
    ('Clopida và Ometift có tương tác không?', T.DANGER), ('Còn Vascam với Clopida thì sao?', T.DANGER), ('Vậy là an toàn đúng không?', T.DANGER),
    ('Tại sao hai thuốc này tương tác?', T.WHY), ('Vì sao Clopida với Ometift kỵ nhau?', T.WHY), ('Sao lại nguy hiểm vậy?', T.WHY), ('Cơ chế là gì?', T.WHY),
    ('Thuốc nào gây ra tương tác?', T.WHICH), ('Do thuốc nào gây ra vậy?', T.WHICH), ('Cặp nào nguy hiểm nhất?', T.WORST), ('Cảnh báo nào nghiêm trọng hơn?', T.WORST),
    ('Tôi cần làm gì tiếp theo?', T.NEXT), ('Giờ tôi phải làm sao?', T.NEXT), ('Tôi nên hỏi ai?', T.NEXT),
    ('Uống cách nhau 2 tiếng được không?', T.SPACING), ('Tôi uống khác giờ thì có sao không?', T.SPACING), ('Đã kiểm tra hết các thuốc chưa?', T.COMPLETE),
    ('Giải thích kết quả của tôi', T.EXPLAIN), ('Cho tôi xem lại kết quả', T.EXPLAIN)])
def test_a_question_about_the_result(text, kind):
    assert T.question(read(text, THREE)) == kind


@pytest.mark.parametrize('text', [
    'Bệnh tiểu đường có nguy hiểm không?', 'Sốt xuất huyết có nguy hiểm không?', 'Clopida là thuốc gì?', 'Tại sao phải uống thuốc sau ăn?', 'Clopida có hoạt chất gì?',
    'Mang thai uống Clopida có sao không?', 'Uống Clopida với rượu có sao không?', 'Uống với bưởi có sao không?', 'Tôi nên uống mấy viên?', 'Tôi bị dị ứng penicillin có sao không?', 'Tôi nên ăn gì?'])
def test_other_questions_are_left_alone(text):
    assert T.question(read(text, THREE)) is None


@pytest.mark.parametrize('text,count', [
    ('Hai thuốc này có nguy hiểm không?', 2), ('2 loại đó có kỵ nhau không', 2), ('Cả hai có sao không?', 2), ('Ba thuốc này có sao không', 3), ('Các thuốc này có nguy hiểm không?', 0),
    ('Mấy thuốc này có sao không?', 0), ('Nó có nguy hiểm không?', 1), ('Thuốc này có nguy hiểm không?', 1), ('Có nguy hiểm không?', None)])
def test_what_the_question_points_to(text, count):
    assert T.points_to(read(text)) == count


def change(text, entries=TWO):
    found = T.changes(read(text, entries))
    return found and [(c.kind, c.named.name, c.strength or c.named.strength) for c in found]


@pytest.mark.parametrize('text,expected', [
    ('Xóa Ometift khỏi danh sách', [('REMOVE', 'Ometift', None)]), ('bỏ Ometift ra khỏi danh sách giúp mình', [('REMOVE', 'Ometift', None)]), ('Xóa Clopida', [('REMOVE', 'Clopida', None)]),
    ('Tôi còn uống thêm Vascam 5mg viên nén', [('ADD', 'Vascam', '5mg')]), ('Thêm Vascam', [('ADD', 'Vascam', None)]), ('À quên, mình còn uống Vascam 5mg nữa', [('ADD', 'Vascam', '5mg')]),
    ('Thêm Vascam 5mg vào danh sách rồi kiểm tra lại', [('ADD', 'Vascam', '5mg')]), ('Tôi uống thêm cả Vascam và Domesim', [('ADD', 'Vascam', None), ('ADD', 'Domesim', None)]),
    ('Tôi đã ngừng Ometift rồi', [('STOP', 'Ometift', None)]), ('Tôi không còn uống Ometift nữa', [('STOP', 'Ometift', None)]), ('Tôi dừng Ometift rồi', [('STOP', 'Ometift', None)]),
    ('Tôi ngưng Ometift rồi, giờ dùng Vascam 5mg', [('STOP', 'Ometift', None), ('ADD', 'Vascam', '5mg')]),
    ('Không phải Ometift mà là Vascam 5mg', [('REMOVE', 'Ometift', None), ('ADD', 'Vascam', '5mg')]), ('Nhầm rồi, không phải Ometift mà là Vascam', [('REMOVE', 'Ometift', None), ('ADD', 'Vascam', None)]),
    ('Nhầm, Clopida của tôi là 150mg', [('STRENGTH_IS', 'Clopida', '150mg')])])
def test_a_change_of_the_list(text, expected):
    assert change(text) == expected


@pytest.mark.parametrize('text', [
    'Tôi bỏ Ometift được không?', 'Tôi có nên ngừng Ometift không?', 'Nếu tôi bỏ Ometift thì sao?', 'Tôi định ngừng Ometift', 'Hình như tôi uống thêm Vascam', 'Tôi dùng Clopida mỗi sáng 1 viên',
    'Thêm Vascam được không?', 'Xóa Vascam khỏi danh sách', 'Clopida là thuốc gì?', 'Mẹ tôi dị ứng Vascam', 'Tôi quên uống Ometift tối qua', 'Bác sĩ dặn đừng uống Ometift lúc đói'])
def test_anything_unclear_changes_nothing(text):
    assert change(text) is None


def test_using_is_never_read_as_stopping():
    assert change('Tôi dùng Vascam') == [('ADD', 'Vascam', None)] and change('Toi dung Vascam') == [('ADD', 'Vascam', None)]


@pytest.mark.parametrize('text,yes', [
    ('Tôi bỏ Ometift được không?', True), ('Có nên ngừng Ometift không?', True), ('Vậy tôi ngưng một thuốc nhé?', True), ('Nên bỏ thuốc nào?', True),
    ('Xóa Ometift khỏi danh sách', False), ('Hai thuốc này có nguy hiểm không?', False), ('Tôi đã ngừng Ometift', False)])
def test_asking_whether_to_stop(text, yes):
    assert T.asks_to_stop(read(text, TWO)) is yes


def listed(text):
    value = T.medicines(read(text))
    return value and [(m.name_raw, m.strength_raw, m.dosage_form_raw) for m in value.medications]


@pytest.mark.parametrize('text,expected', [
    ('Tôi đang uống Clopida 75mg viên nén bao phim và Ometift 20mg viên nang cứng', [('Clopida', '75mg', 'viên nén bao phim'), ('Ometift', '20mg', 'viên nang cứng')]),
    ('Clopida, Ometift', [('Clopida', None, None), ('Ometift', None, None)]), ('Tôi uống Clopida với Ometift, có sao không?', [('Clopida', None, None), ('Ometift', None, None)]),
    ('Em dùng DOMESIM 20 mg và Vascam 5mg, kiểm tra tương tác giúp em ạ', [('DOMESIM 20 mg', '20 mg', None), ('Vascam', '5mg', None)])])
def test_a_plain_list_needs_no_model(text, expected):
    assert listed(text) == expected


@pytest.mark.parametrize('text', [
    'Tôi uống Clopida mỗi sáng 1 viên', 'Tôi không uống Clopida', 'Tôi đang uống Clopida và Zentrivox', 'Clopida hoặc Ometift', 'Tôi định uống Clopida', 'Hình như là Clopida',
    'Tôi uống Clopida 75mg, 2 viên', 'Tôi ngừng Clopida', 'Clopida của mẹ tôi hết hạn', 'Trước đây tôi uống Clopida', 'Tôi chưa uống Clopida', 'Tôi bị dị ứng Clopida', 'Tôi uống Clopida trước khi ngủ'])
def test_everything_else_goes_to_the_model(text):
    assert listed(text) is None


@pytest.mark.parametrize('text,yes', [
    ('Tôi uống Clopida với Ometift, có sao không?', True), ('Em đang uống Clopida', True), ('Mẹ mình được kê Clopida và Ometift', True), ('Clopida với Ometift uống chung được không?', False),
    ('Nếu tôi uống Clopida với Ometift thì sao?', False), ('Tôi uống Clopida với Ometift được không?', False), ('Tôi định uống Clopida', False), ('Dùng chung Clopida và Ometift có sao không?', False)])
def test_who_really_takes_the_medicines(text, yes):
    assert T.states_use(read(text)) is yes


@pytest.mark.parametrize('text,yes', [
    ('xác nhận và kiểm tra', True), ('Đúng, kiểm tra tương tác luôn', True), ('Xác nhận rồi kiểm tra tương tác giúp tôi', True), ('đúng rồi, kiểm tra đi', True),
    ('xác nhận', False), ('Dừng, kiểm tra lại', False), ('đừng kiểm tra', False), ('Xác nhận và kiểm tra?', False), ('Chưa đúng, kiểm tra lại', False), ('dung kiem tra', False), ('ừ nhưng khoan đã', False)])
def test_confirming_together_with_the_check(text, yes):
    assert T.confirms_and_checks(text) is yes


def test_classes_are_named_back_and_never_taken_for_medicines():
    assert T.class_names('Kiểm tra tương tác giữa thuốc huyết áp và thuốc dạ dày của tôi') == ['thuốc huyết áp', 'thuốc dạ dày']
    assert T.class_names('Kiểm tra tương tác các thuốc này') == []


@pytest.mark.parametrize('text,left', [
    ('Bác sĩ kê cho tôi Vascam ngày 1 viên, tôi còn thuốc huyết áp ở nhà nữa, uống chung có sao không?', ['thuốc huyết áp']),
    ('Tôi đang uống Vascam và thuốc mỡ máu', ['thuốc mỡ máu']), ('Tôi đang uống Vascam, là thuốc huyết áp', []),
    ('Tôi đang uống Clopida và thuốc huyết áp Vascam 5mg', []), ('Tôi đang uống Vascam thuốc huyết áp', []), ('Vascam và thuốc mỡ máu là gì?', [])])
def test_a_class_beside_named_medicines_is_another_medicine_only_when_it_is_added(text, left):
    assert T.also_unnamed(read(text)) == left


@pytest.mark.parametrize('text,kind', [
    ('Tôi nên hỏi dược sĩ gì?', T.NEXT), ('Vậy có uống được không?', T.DANGER), ('Thuốc này có cảnh báo gì không?', T.DANGER),
    ('Clopida uống được không?', None), ('Tôi mang thai uống được không?', None), ('Uống sau ăn được không?', None)])
def test_short_questions_after_a_result(text, kind):
    assert T.question(read(text, TWO)) == kind


def test_a_plain_go_ahead_asks_for_the_check_and_confirms_nothing():
    assert T.only_asks_check(read('ok kiểm tra đi', TWO)) and not T.confirms_and_checks('ok kiểm tra đi')


@pytest.mark.parametrize('text,form', [
    ('Thêm Vascam 40mg viên nén bao tan trong ruột', 'viên nén bao tan trong ruột'), ('Thêm Vascam 5mg viên nén phân tán', 'viên nén phân tán'),
    ('them Vascam 5mg vien nang cung giai phong keo dai', 'vien nang cung giai phong keo dai'), ('Thêm Vascam 5mg dạng viên sủi bọt nhé', 'viên sủi bọt')])
def test_a_registered_form_is_read_to_its_end(text, form):
    turn = read(text, TWO)
    assert turn.named[0].form == form and [c.kind for c in T.changes(turn)] == ['ADD']


@pytest.mark.parametrize('text,yes', [
    ('Thêm Vascam 5mg uống mỗi tối sau ăn', True), ('Bổ sung thuốc huyết áp', True), ('Tôi ngừng Ometift từ tuần trước vì đau bụng', True), ('Đổi thuốc Ometift sang loại khác rồi', True),
    ('Bỏ lỡ một liều Clopida', False), ('Bỏ quên Clopida ở nhà', False), ('Đôi khi tôi quên uống Clopida', False), ('Thêm thông tin về Vascam', False),
    ('Thêm Vascam có sao không?', False), ('Nếu thêm Vascam thì sao', False), ('Tôi có nên bỏ Ometift', False), ('Hai thuốc này nguy hiểm không', False)])
def test_a_turn_that_opens_as_a_change_of_the_list(text, yes):
    assert T.starts_change(read(text, TWO)) is yes


@pytest.mark.parametrize('text', ['Thêm Vascam 5mg uống mỗi tối', 'Tôi đang uống Vascam 5mg mỗi tối', 'toi dang uong Vascam 5mg moi toi', 'Tôi uống Vascam 5mg tối', 'Tôi uống Vascam 5mg uống 2'])
def test_when_and_how_much_is_never_dropped(text):
    turn = read(text, TWO)
    assert T.changes(turn) is None and T.medicines(turn) is None


@pytest.mark.parametrize('text', ['Mẹ tôi đang uống Vascam 5mg', 'Tôi uống 2 thuốc Vascam và Domesim', 'Vascam và Domesim tôi đang uống'])
def test_a_plain_list_still_needs_no_model(text):
    assert T.medicines(read(text)) is not None


@pytest.mark.parametrize('text,expected', [
    ('Mình nghỉ uống Ometift rồi, bây giờ dùng Vascam 5mg viên nén', [('STOP', 'Ometift', None), ('ADD', 'Vascam', '5mg')]),
    ('thôi bỏ Ometift khỏi danh sách, thay bằng Vascam 5mg', [('REMOVE', 'Ometift', None), ('ADD', 'Vascam', '5mg')])])
def test_a_medicine_replaced_by_another_one(text, expected):
    assert change(text) == expected


@pytest.mark.parametrize('text,entries', [
    ('Tôi bỏ Ometift hồi tuần trước', (1,)), ('Tôi cắt hẳn Clopida rồi đó', (0,)), ('toi nghi uong Ometift', (1,)),
    ('Tôi nghĩ uống Ometift tốt', ()), ('Bố uống Ometift', ()), ('Tôi quên bỏ Ometift vào túi', ()), ('Tôi bỏ quên Ometift ở nhà', ()), ('Tôi đang uống Ometift', ()), ('Tôi bỏ Ometift được không?', ())])
def test_a_possible_stop_is_asked_about(text, entries):
    assert tuple(T.maybe_stopped(read(text, TWO))) == entries


@pytest.mark.parametrize('text,kind', [
    ('Kết quả trước còn đúng không?', T.EXPLAIN), ('Cảnh báo này bắt nguồn từ đâu vậy, vì sao?', T.WHY), ('Giờ mình nên gặp ai?', T.NEXT),
    ('Tương tác thuốc là gì?', None), ('Kết quả xét nghiệm của tôi thế nào?', None), ('Cảnh báo này có liên quan bệnh thận không?', None)])
def test_the_stored_result_is_meant_whatever_the_other_words_are(text, kind):
    assert T.question(read(text, TWO)) == kind


def test_a_class_to_add_and_a_request_at_the_end():
    assert T.adds_unnamed(read('Thêm thuốc dạ dày nữa', TWO)) == ['thuốc dạ dày'] and T.adds_unnamed(read('Thêm Vascam', TWO)) == []
    assert T.also_unnamed(read('Thêm Vascam và thuốc dạ dày', TWO)) == ['thuốc dạ dày']
    assert T.asks_check(read('mình uống Clopida 75mg, Vascam 5mg, kiểm tra giúp'))


@pytest.mark.parametrize('text,expected', [
    ('Ometift tôi không uống nữa, đổi qua Vascam 5mg viên nén', [('STOP', 'Ometift', None), ('ADD', 'Vascam', '5mg')]),
    ('Ometift thì tôi ngừng rồi', [('STOP', 'Ometift', None)]), ('À còn sót Vascam 5mg', [('ADD', 'Vascam', '5mg')]), ('Ometift và Vascam, tôi không uống nữa', None)])
def test_the_stopped_medicine_may_come_first(text, expected):
    assert change(text) == expected


@pytest.mark.parametrize('text,name,yes', [
    ('Tôi ngừng Ometift hôm qua. Bác sĩ đổi Vascam 5mg', 'Vascam', True), ('Ometift tôi không uống nữa, đổi qua Vascam 5mg', 'Vascam', True),
    ('Tôi ngừng Ometift hôm qua', 'Ometift', False), ('Không uống Ometift, Vascam nữa', 'Vascam', False), ('Ometift và Vascam, tôi không uống nữa', 'Vascam', False),
    ('Tôi uống Ometift, không uống Vascam nữa', 'Vascam', False)])
def test_whose_stop_it_is(text, name, yes):
    assert T.stop_of_another(read(text, TWO), name) is yes


@pytest.mark.parametrize('text,yes', [
    ('Hôm qua bệnh viện đưa tôi Vascam 5mg', True), ('Vascam 5mg', False), ('Vascam 5mg là thuốc gì', False), ('Clopida 75mg đây', False), ('Tra cứu Vascam 5mg giúp', False)])
def test_a_new_medicine_told_in_a_statement(text, yes):
    assert T.mentions_new(read(text, TWO)) is yes


def test_more_ways_to_ask():
    assert T.asks_to_stop(read('Vậy tôi uống mỗi Clopida thôi nhé?', TWO)) and not T.asks_to_stop(read('Tôi chỉ uống Clopida', TWO))
    assert T.question(read('Tôi nên nói gì với dược sĩ?', TWO)) == T.NEXT and T.question(read('Trung bình nghĩa là sao, có đáng lo không?', TWO)) == T.DANGER
    assert T.class_names('thuốc huyết áp bác sĩ cho') == ['thuốc huyết áp']
