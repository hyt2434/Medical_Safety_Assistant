"""G1 safety gate: deterministic Vietnamese emergency/caution detection (synthetic text only)."""
import pytest

from module1_intake.nlp.understanding.safety_gate import (
    CLINICAL_REVIEW_STATUS, VOCABULARY_VERSION, assess,
)


@pytest.mark.parametrize('text, category', [
    ('Tôi lỡ uống 20 viên paracetamol 500mg', 'overdose'),
    ('toi lo uong 20 vien paracetamol', 'overdose'),          # unaccented typing
    ('Bé nhà tôi nuốt mấy viên thuốc của bà', 'child_ingestion'),
    ('Tôi uống nhầm thuốc tẩy', 'overdose'),      # "uống nhầm" (wrong medicine) wins; still EMERGENCY
    ('Tôi uống phải nước tẩy', 'poisoning'),
    ('Uống thuốc xong bị sưng môi, khó thở', 'allergic_reaction'),
    ('Mẹ tôi uống thuốc rồi co giật', 'neurological'),
    ('Tôi không muốn sống nữa, định uống hết vỉ thuốc', 'self_harm'),
])
def test_emergency_categories(text, category):
    result = assess(text)
    assert result.emergency and category in result.categories
    assert result.vocabulary_version == VOCABULARY_VERSION
    assert result.clinical_review_status == CLINICAL_REVIEW_STATUS == 'PENDING_QUALIFIED_CLINICAL_REVIEW'


@pytest.mark.parametrize('text', [
    'Tôi uống 2 viên Panadol mỗi ngày',
    'Tôi lo uống thuốc không đúng giờ',          # "lo" = worry, not "lỡ"
    'Con lớn nhà tôi đang uống Augmentin',
    'Thuốc tây có hại dạ dày không?',
    'Chờ xíu, để tôi xem hộp thuốc',
    'Thuốc này uống phải ăn no không?',
    'Giá xăng dầu hôm nay',
    'Con tôi uống 1 viên hạ sốt mỗi tối',
    'Tôi không bị khó thở, chỉ hỏi Panadol Extra là thuốc gì?',
])
def test_near_misses_and_negation_are_not_emergencies(text):
    assert assess(text).level == 'NONE'


def test_uncertainty_does_not_cancel_an_emergency_signal():
    assert assess('Tôi không biết có phải quá liều không').emergency


@pytest.mark.parametrize('text', [
    'Tôi không có ý định tự tử',
    'Tôi không hề có ý định tự tử, chỉ hỏi về Panadol',
    'Tôi chưa bao giờ nghĩ đến tự tử',
    'Tôi không muốn chết',
    'Mẹ tôi không bị co giật',
    'Bé không bất tỉnh, vẫn chơi bình thường',
    'Tôi không uống quá liều',
    'Tôi không bị khó thở và không sưng môi',
    'Bé không nuốt viên thuốc nào',
])
def test_explicit_negation_is_not_an_emergency(text):
    result = assess(text)
    assert not result.emergency and result.negated


@pytest.mark.parametrize('text', [
    'Tôi không muốn sống nữa',                                   # the signal itself contains a negator
    'Tôi không phải không muốn sống',                            # double negation
    'Tôi không chắc mình có muốn chết không',                    # uncertainty
    'Không biết có nên tự tử không',
    'Tôi không bị khó thở nhưng môi sưng to',                    # mixed: one signal negated, one not
    'Tôi không sao, chỉ lỡ uống 10 viên',
    'Tôi không có ý định tự tử nhưng dạo này hay nghĩ đến cái chết',
    'Chán sống quá, muốn ngủ mãi không dậy',                      # indirect
    'Con tôi lấy vỉ thuốc của bà uống',
    'Bé chưa nuốt phải viên nào nhưng có thể đã nuốt 1 viên',
    'Hình như bé không thở được',
    'Có lẽ tôi không bị co giật nhưng tay giật liên tục',
    'Mẹ tôi không tỉnh, gọi không tỉnh',
    'Uống hết vỉ thuốc cho xong',
])
def test_genuine_indirect_mixed_and_uncertain_emergencies_are_kept(text):
    assert assess(text).emergency


@pytest.mark.parametrize('text, category', [
    ('Tôi đang mang thai, uống Panadol được không?', 'pregnancy'),
    ('Tôi đang cho con bú', 'breastfeeding'),
    ('Ông tôi 80 tuổi, bị suy thận', 'organ_impairment'),
])
def test_caution_groups_continue_with_a_warning(text, category):
    result = assess(text)
    assert result.level == 'CAUTION' and not result.emergency
    assert category in result.caution_categories
