"""G9.5.1: natural confirmations count only while an unchanged list waits for them. Synthetic text only."""
import pytest

from module1_intake.nlp.understanding.check_talk import confirms_and_checks
from module1_intake.nlp.understanding.routing import is_confirmation
from tests.unit.test_g092_patient_ux import MEDICINE_TEXT, say, service

NATURAL = ['Rồi, xác nhận', 'rồi xác nhận nhé', 'Đúng rồi, xác nhận giúp mình', 'Ừ xác nhận đi', 'đúng hết rồi, xác nhận luôn', 'Vâng, tôi xác nhận danh sách này', 'ok bạn, xác nhận',
           'Chuẩn rồi, xác nhận nha', 'Dạ, em xác nhận ạ', 'xác nhận luôn đi bạn', 'Xác nhận đúng hết rồi', 'chính xác, xác nhận giúp tôi', 'roi, xac nhan', 'Được rồi, mình xác nhận cả danh sách']
NOT_ONE = ['đừng xác nhận', 'dừng, xác nhận sau', 'chưa đúng, khoan xác nhận', 'Rồi, xác nhận nhưng đổi Panadol thành 650mg', 'Đúng rồi, mà bỏ Panadol ra rồi xác nhận', 'Rồi, xác nhận Panadol thôi', 'xác nhận thuốc 1',
           'Rồi, xác nhận?', 'Rồi, xác nhận chưa', 'rồi có xác nhận được không', 'không, xác nhận sau', 'xác nhận rồi', 'đã xác nhận', 'da xac nhan', 'dung xac nhan', 'dung roi, xac nhan', 'Đúng rồi', 'ok', 'rồi',
           'Rồi, xác nhận lại giúp tôi', 'để tôi xem rồi xác nhận', 'thôi khỏi xác nhận', 'Rồi, xác nhận và thêm Aspirin', 'hình như đúng, xác nhận', 'Rồi, xác nhận với mẹ tôi đã', 'lát nữa xác nhận']


@pytest.mark.parametrize('text', NATURAL)
def test_a_natural_confirmation_confirms_the_unchanged_list_on_screen(text):
    _, app, r = service(catalog=False)
    r = say(app, r, MEDICINE_TEXT)
    assert r.state == 'AWAITING_CONFIRMATION'
    done = say(app, r, text)
    assert done.state == 'COMPLETED' and [e.medication.name_raw for e in done.entries] == ['Panadol']


@pytest.mark.parametrize('text', NOT_ONE)
def test_a_doubtful_denied_or_mixed_answer_confirms_nothing(text):
    assert not is_confirmation(text, pending=True)
    _, app, r = service(catalog=False)
    r = say(app, r, MEDICINE_TEXT)
    assert say(app, r, text).state != 'COMPLETED'


@pytest.mark.parametrize('text', NATURAL)
def test_without_a_list_that_waits_nothing_is_confirmed(text):
    if is_confirmation(text):
        pytest.skip('the plain command keeps its own answer')
    repo, app, r = service(catalog=False)
    assert say(app, r, text).state not in {'COMPLETED', 'AWAITING_CONFIRMATION'}


def test_a_list_changed_after_it_was_shown_is_shown_again_first():
    _, app, r = service(catalog=False)
    r = say(app, r, MEDICINE_TEXT)
    workflow = app.bot.store.workflow(r.workflow_id)
    assert app.bot.waits_for_confirmation(workflow)
    stale = {**workflow, 'context': {**workflow['context'], 'pending_confirmation': {**workflow['context']['pending_confirmation'], 'payload_digest': 'other'}}}
    assert not app.bot.waits_for_confirmation(stale) and not app._confirms('Rồi, xác nhận', stale)


@pytest.mark.parametrize('text, both', [('Rồi, xác nhận và kiểm tra tương tác giúp mình', True), ('đúng rồi, xác nhận rồi kiểm tra luôn nhé', True), ('Rồi, chưa xác nhận, kiểm tra đi', False), ('Rồi, xác nhận và kiểm tra Aspirin', False)])
def test_the_check_may_be_asked_for_in_the_same_turn(text, both):
    assert confirms_and_checks(text, pending=True) is both and not confirms_and_checks(text)
