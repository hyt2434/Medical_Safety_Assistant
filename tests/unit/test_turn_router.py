"""G1 turn router: pure route decisions (catalog mentions are supplied synthetically)."""
import pytest

from module1_intake.nlp.qa_pipeline.catalog import Mention
from module1_intake.nlp.understanding import turn_router as router
from module1_intake.nlp.understanding.safety_gate import assess

PANADOL = Mention(kind='product', key='panadol extra', surface='Panadol Extra', product_ids=('p1',))
IBU = Mention(kind='ingredient', key='ibuprofen', surface='ibuprofen', product_ids=('i1', 'i2'))
ASA = Mention(kind='ingredient', key='aspirin', surface='aspirin', product_ids=('a1',))


def decide(text, mentions=(), **kw):
    return router.route(text, safety=assess(text), mentions=mentions, **kw)


def test_emergency_precedes_every_other_route():
    decision = decide('Tôi lỡ uống 20 viên Panadol Extra', mentions=(PANADOL,), pending_field='name_raw')
    assert decision.route == router.EMERGENCY and decision.read_only


@pytest.mark.parametrize('text, mentions, route', [
    ('Xin chào', (), router.APP_HELP),
    ('Cách nhập toa thuốc?', (), router.APP_HELP),
    ('Dữ liệu thuốc lấy từ đâu?', (), router.FAQ),
    ('Thông tin này có từ đâu?', (), router.FAQ),
    ('Panadol Extra là thuốc gì?', (PANADOL,), router.MED_LOOKUP),
    ('Panadol Extra dùng để làm gì?', (PANADOL,), router.MED_USAGE),
    ('Panadol Extra uống mấy viên một ngày?', (PANADOL,), router.MED_LIMIT),
    ('Ibuprofen với aspirin có tương tác không?', (IBU, ASA), router.INTERACTION),
    ('Tôi bị đau đầu, nên uống thuốc gì?', (), router.REFUSE_SCOPE),
    ('Có nên tăng liều Amlodipin không?', (), router.REFUSE_SCOPE),
    ('Giá vàng hôm nay bao nhiêu?', (), router.REFUSE_SCOPE),
    ('Tôi có bị tiểu đường không?', (), router.REFUSE_SCOPE),
])
def test_read_only_routes(text, mentions, route):
    assert decide(text, mentions).route == route


@pytest.mark.parametrize('text', ['xác nhận', 'hủy', 'sửa thuốc 1 thành 250mg'])
def test_workflow_controls_stay_on_the_existing_flow(text):
    assert decide(text, state='AWAITING_CONFIRMATION', has_entries=True).route == router.LEGACY


def test_folded_lieu_in_other_words_is_not_a_dose_question():
    assert decide('Tài liệu hướng dẫn Panadol Extra ở đâu?', (PANADOL,)).route != router.MED_LIMIT
    assert decide('Liều Panadol Extra là bao nhiêu?', (PANADOL,)).route == router.MED_LIMIT


def test_medication_reports_are_intake_not_lookup():
    assert decide('Tôi đang uống Panadol Extra 500mg mỗi sáng', (PANADOL,)).route == router.LEGACY
    assert decide('Tôi không dùng Aspirin 81mg nữa', (ASA,)).route == router.LEGACY


def test_pending_slot_answers_are_not_hijacked():
    assert decide('500mg', pending_field='strength_raw', has_entries=True).route == router.LEGACY


def test_deictic_follow_up_needs_context():
    assert decide('Thuốc này có hoạt chất gì?', has_context=True).follow_up
    assert decide('Thuốc này có hoạt chất gì?').route == router.CLARIFY_MED


def test_failed_catalog_answers_named_questions_deterministically():
    decision = decide('Panadol là thuốc gì?', catalog_available=False, catalog_failed=True, document_question=True)
    assert decision.route == router.MED_LOOKUP and decision.reason == 'catalog_unavailable'


def test_unknown_gibberish_gets_a_clarification_template():
    assert decide('asdf qwer').route == router.CLARIFY
