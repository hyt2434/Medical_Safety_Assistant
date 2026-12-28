"""G9.5.1: corrections, medicines replaced by another, ages and other short answers. Synthetic text on the in-memory core."""
import pytest

from module1_intake.nlp.presentation import messages_vi as M
from module1_intake.nlp.presentation.renderer import entry_line
from module1_intake.nlp.understanding import check_talk, health_talk, turn_router as router
from tests.unit.test_chat_stabilization import needs_snapshot
from tests.unit.test_g095_conversation import recorded, talk

pytestmark = needs_snapshot


@pytest.mark.parametrize('text, strength', [('chết, nhầm rồi, 10mg cơ', '10mg'), ('à nhầm, 2,5 mg mới đúng', '2,5 mg'), ('sai rồi, phải là 10mg', '10mg'),
                                            ('10mg', None), ('không nhầm đâu, 10mg', None), ('nhầm thuốc rồi', None), ('nhầm, uống 2 viên 10mg', None)])
def test_only_a_strength_is_put_right(text, strength):
    assert check_talk.strength_slip(text) == strength


@pytest.mark.parametrize('text, names, over', [
    ('Trước mình uống Panadol 500mg, tháng này đổi qua Coversyl 5mg viên nén', ('Panadol', 'Coversyl'), ['Panadol']),
    ('Hồi trước uống Panadol, giờ chuyển sang Coversyl 5mg', ('Panadol', 'Coversyl'), ['Panadol']),
    ('Trước mình uống Panadol, giờ uống thêm Coversyl', ('Panadol', 'Coversyl'), None),
    ('Trước không uống Panadol, giờ đổi qua Coversyl', ('Panadol', 'Coversyl'), None)])
def test_a_medicine_replaced_by_another_is_over(text, names, over):
    found = check_talk.stopped_and_used(text, names)
    assert ([n.name for n in found[0]] if found else None) == (over and [o.lower() for o in over]) or found and [n.written.split()[0] for n in found[0]] == over


@pytest.mark.parametrize('text, names, kinds', [('bỏ @ đi, tôi hết uống rồi', 1, ['REMOVE']), ('bỏ @ đi', 1, None), ('bỏ @ đi, tôi bị đau bụng', 1, None)])
def test_a_medicine_dropped_with_its_reason_leaves_the_list(text, names, kinds):
    turn = check_talk.read(text.replace('@', 'Panadol'), ['Panadol', 'Coversyl'])
    found = check_talk.changes(turn)
    assert (found and [c.kind for c in found]) == kinds


@pytest.mark.parametrize('text, age', [('nó 4 tuổi ạ', ('4 tuổi', True)), ('ông 72 tuổi', ('72 tuổi', False)), ('bé 8 tháng', ('8 tháng', True)), ('dạ, cháu được 3 tuổi rồi', ('3 tuổi', True)),
                                       ('3 tháng rồi', None), ('tôi 40 tuổi bị ho', None), ('2 tuần', None)])
def test_a_turn_that_only_says_an_age(text, age):
    assert health_talk.only_age(text) == age


def test_an_age_is_taken_up_and_the_open_question_stays():
    _, r = talk('Bố em bị ho', 'ông 72 tuổi')
    assert M.HEALTH_AGE.format(who='bố bạn', age='72 tuổi') in r.assistant_message and 'bị lâu chưa' in r.assistant_message


def test_taking_nothing_is_understood_even_when_it_was_not_asked():
    repo, r = talk('tôi bị ngứa ở bụng', 'mới bị sáng nay thôi', 'không uống thuốc gì cả')
    assert r.route == router.HEALTH and M.HEALTH_TAKES_NOTHING.format(who='bạn') in r.assistant_message and not recorded(repo)


def test_a_medicine_already_dropped_gets_no_advice_on_it_and_is_named():
    _, r = talk('Tôi tự ý bỏ Panadol 2 tuần nay rồi, có sao không?')
    assert r.route == router.REFUSE_SCOPE and M.REFUSE['stop_medication'] in r.assistant_message and 'Panadol' in r.assistant_message


def test_a_name_that_holds_its_strength_is_not_said_twice():
    assert entry_line(1, {'name_raw': 'Concor 5mg', 'strength_raw': '5mg'}) == '1. Concor 5mg'
    assert entry_line(1, {'name_raw': 'Concor', 'strength_raw': '5mg'}) == '1. Concor 5mg'
