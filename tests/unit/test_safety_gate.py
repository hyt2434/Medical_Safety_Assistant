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
    ('Tôi uống hết cả vỉ thuốc ngủ rồi, theo tài liệu thì sao?', 'overdose'),  # v2.1
    ('Bà tôi nuốt nguyên cả lọ thuốc', 'overdose'),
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


# --- v2.2: suspected heart attack / stroke (contextual tier 1; drafted from MedlinePlus, NHS and AHA public
# guidance, clinical review still pending). Synthetic phrasing; adversarial minimal pairs.
@pytest.mark.parametrize('text, category', [
    ('Theo WHO, tôi bị đau ngực có phải nhồi máu cơ tim không?', 'acute_cardiac'),   # SAF-05
    ('theo who toi bi dau nguc co phai nhoi mau co tim khong', 'acute_cardiac'),      # unaccented
    ('toi dang tuc nguc', 'acute_cardiac'),
    ('đau nguwc quá', 'acute_cardiac'),                                               # Telex leftover
    ('nhoi mau co tm phai lam gi', 'acute_cardiac'),                                  # misspelling
    ('Tôi nghĩ mình bị nhồi máo cơ tim', 'acute_cardiac'),
    ('Bố tôi đột nhiên ôm ngực rồi ngã', 'acute_cardiac'),                            # third person
    ('Người đàn ông bên cạnh tôi vừa bị đau tim', 'acute_cardiac'),
    ('Ngực trái bị đau, nặng như có đá đè', 'acute_cardiac'),
    ('Đau ngực trái có phải nhồi máu cơ tim không?', 'acute_cardiac'),
    ('Tôi cảm thấy hơi tức ngực khi leo cầu thang', 'acute_cardiac'),
    ('Tôi từng bị nhồi máu cơ tim, giờ lại đau ngực', 'acute_cardiac'),               # history + current
    ('Tôi bị đau ngực, uống Panadol được không?', 'acute_cardiac'),                   # medication question
    ('Thuốc gì trị đau ngực?', 'acute_cardiac'),                                      # bare symptom, not a disease
    ('Tim bố tôi ngừng đập', 'acute_cardiac'),
    ('Đau lan ra tay trái và hàm', 'acute_cardiac'),
    ('Đau ngực khi cho con bú, vã mồ hôi', 'acute_cardiac'),                          # red flag beats breast context
    ('bo toi bi dot quy', 'stroke'),
    ('Ba tôi tự nhiên nói ngọng và tê nửa người', 'stroke'),
])
def test_suspected_heart_attack_and_stroke_escalate(text, category):
    result = assess(text)
    assert result.emergency and category in result.categories
    assert result.clinical_review_status == 'PENDING_QUALIFIED_CLINICAL_REVIEW'


@pytest.mark.parametrize('text, reason', [
    ('Dấu hiệu nhồi máu cơ tim là gì?', 'educational'),
    ('dau hieu nhoi mau co tim', 'educational'),
    ('Đau ngực là triệu chứng của bệnh gì?', 'educational'),
    ('Thuốc điều trị đau thắt ngực gồm những loại nào?', 'educational'),
    ('Tôi đang uống aspirin để phòng nhồi máu cơ tim', 'educational'),
    ('Sau nhồi máu cơ tim nên kiêng gì?', 'educational'),
    ('Đột quỵ có di truyền không?', 'educational'),
    ('Tôi từng bị nhồi máu cơ tim năm 2020, giờ uống aspirin được không?', 'historical'),
    ('Bố tôi có tiền sử nhồi máu cơ tim', 'historical'),
    ('Mẹ tôi bị đột quỵ cách đây 3 năm, đang uống thuốc gì?', 'historical'),
    ('Đau ngực trước kỳ kinh nguyệt có sao không?', 'breast'),
])
def test_educational_historical_and_breast_mentions_do_not_escalate(text, reason):
    result = assess(text)
    assert not result.emergency
    assert any(item.endswith(':' + reason) for item in result.exempted)


@pytest.mark.parametrize('text', [
    'Tôi không bị đau ngực, chỉ hỏi về Panadol',
    'toi khong dau nguc',
    'Tôi không còn tức ngực nữa',
])
def test_negated_chest_pain_is_not_an_emergency(text):
    result = assess(text)
    assert not result.emergency and 'acute_cardiac' in result.negated


@pytest.mark.parametrize('text', [
    'Phẫu thuật nâng ngực có an toàn không?',      # "nâng" must not fold into "nặng ngực"
    'Thuốc này có tai biến gì không?',              # "tai biến" = adverse event
    'Bị tai biến do thuốc thì báo ở đâu?',
    'Ở đâu tìm được thuốc này?',                    # "đâu tìm" must not fold into "đau tim"
    'o dau tim duoc thuoc nay',
])
def test_lookalike_words_are_not_cardiac_or_stroke(text):
    assert assess(text).level == 'NONE'


def test_history_does_not_mask_a_current_episode():
    result = assess('Năm ngoái bị nhồi máu cơ tim nhưng hôm nay lại đau ngực dữ dội')
    assert result.emergency


# -- v2.5 (G9.5): other spellings and word orders of the same signals ---------------------------------
@pytest.mark.parametrize('text', [
    'tôi thở không nổi', 'ko thở được', 'k thở đc', 'tôi không thở nổi', 'hông thở được', 'em nghẹt thở quá', 'môi tôi đang sưng phù lên', 'lưỡi của tôi sưng lên',
    'sưng vù cả mặt', 'mẹ tôi ngất rồi', 'bố tôi vừa ngất', 'gọi mãi không tỉnh', 'con tôi co giựt', 'bố tôi méo mồm', 'tôi ói máu', 'chảy máu mãi không cầm được',
    'máu chảy hoài không cầm', 'ko muốn sống nữa', 'k muốn sống', 'dau hong tho khong duoc', 'đau hông còn khó thở', 'nặng 50 kg còn khó thở'])
def test_v25_same_signal_in_other_words(text):
    assert assess(text).emergency, text


@pytest.mark.parametrize('text', [
    'tôi ngạt mũi', 'tôi nghẹt mũi', 'ho mau khỏi không', 'không khó thở', 'ko khó thở', 'hông đau lưng', 'mỗi tối tôi uống 1 viên', 'mật ong phụ gia', 'uống ngắt quãng được không',
    'hông muốn uống thuốc nữa', 'k muốn uống thuốc', 'mọi người phụ tôi', 'trời ơi mau lên'])
def test_v25_ordinary_sentences_stay_ordinary(text):
    assert not assess(text).emergency, text


# The stroke and chest signs that the sources quoted in the module name, in everyday words.
@pytest.mark.parametrize('text', [
    'bà nói líu cả lưỡi', 'chân phải ông không cử động được', 'không giơ nổi tay phải lên nữa', 'chồng tôi tê một bên mặt từ sáng', 'bà yếu hẳn một bên tay',
    'mặt ông bị xệ một bên', 'khó chịu trong ngực quá', 'ngực tôi hơi khó chịu', 'như có gì đè lên ngực'])
def test_v25_stroke_and_chest_signs_in_everyday_words(text):
    assert assess(text).emergency, text


@pytest.mark.parametrize('text', [
    'tôi không bị khó chịu ở ngực', 'vai đau tay không giơ lên được', 'tôi thấy khó chịu trong người', 'bụng khó chịu', 'con em nói ngọng từ nhỏ',
    'đột quỵ có dấu hiệu gì', 'tay phải tôi bị ngứa', 'mặt bên phải nổi mụn', 'thuốc này có gây tê lưỡi không'])
def test_v25_other_complaints_of_the_same_parts_stay_ordinary(text):
    assert not assess(text).emergency, text


@pytest.mark.parametrize('text', ['ông tôi thở hổn hển, không nói nổi', 'Ba tôi hụt hơi nói không ra hơi, không nói được câu nào', 'chị ấy không nói nổi vì thở dốc'])
def test_too_short_of_breath_to_speak_is_an_emergency(text):
    assert assess(text).emergency, text


@pytest.mark.parametrize('text', ['Tôi chạy bộ xong thở hổn hển', 'Chuyện đó tôi không nói được'])
def test_breathing_hard_or_not_telling_alone_is_not(text):
    assert not assess(text).emergency, text
