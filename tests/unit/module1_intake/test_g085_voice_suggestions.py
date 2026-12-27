"""G8.5: two readings and registered strengths improve the names offered; nothing is ever replaced."""
import pytest

from module1_intake.voice.name_hints import NameIndex, name_hints
from tests.unit.module1_intake.test_g084_voice_reliability import heard

INDEX = NameIndex(['Vascam', 'Vastam 50', 'Vaskan', 'Domperidon', 'Rosavas', 'Ibu Hera 400'],
                  {'vascam': frozenset({'5'}), 'vastam': frozenset({'50'}), 'domperidon': frozenset({'10'}), 'ibu hera': frozenset({'400'})})


def test_a_name_registered_with_the_strength_heard_comes_first():
    assert name_hints('Tôi đang uống vát xam 5mg', INDEX)[0].options[0] == 'Vascam'
    assert name_hints('Tôi đang uống vát xam 50, 50mg', INDEX)[0].options[0] == 'Vastam'


def test_a_strength_alone_never_makes_an_unlike_name_an_option():
    assert name_hints('Tôi đang uống Quxbrik 5mg', INDEX)[0].options == ()


def test_the_other_reading_only_adds_or_reorders_options():
    text = 'Tôi đang uống phu rô dắt 5mg, viên nén'
    alone, both = name_hints(text, INDEX)[0], name_hints(text, INDEX, 'Tôi đang uống Vascam 5mg, viên nén')[0]
    assert 'Vascam' not in alone.options and both.options[0] == 'Vascam'
    assert (both.start, both.end, both.in_catalog) == (alone.start, alone.end, False)  # Still what the transcript says.
    # A reading with another number of names says nothing about which name belongs where.
    assert name_hints(text, INDEX, 'Tôi uống Vascam 5mg và Domperidon 10mg') == [alone]


def test_a_strength_the_catalog_does_not_have_is_pointed_out_and_kept():
    exact, = name_hints('Tôi đang uống Domperidon 50mg', INDEX)
    assert exact.in_catalog and exact.other_strengths == (('Domperidon', ('10',)),)
    assert name_hints('Tôi đang uống Domperidon 10mg', INDEX)[0].other_strengths == ()
    assert name_hints('Tôi đang uống Domperidon', INDEX)[0].other_strengths == ()
    assert name_hints('Tôi đang uống Rosavas 7mg', INDEX)[0].other_strengths == ()  # Nothing known, nothing claimed.
    offered = name_hints('Tôi đang uống và scam 50, 10mg', INDEX)[0]
    assert dict(offered.other_strengths)['Vascam'] == ('5',)


@pytest.mark.parametrize('line', ['Hãy subscribe cho kênh Ghiền Mì Gõ Để không bỏ lỡ những video hấp dẫn', 'Cảm ơn các bạn đã theo dõi video'])
def test_subtitle_lines_from_noise_are_not_a_transcript(line):
    assert heard(line, line)[0] == 'NO_SPEECH_DETECTED'


def test_the_confidence_is_that_of_the_less_sure_reading():
    import math
    from types import SimpleNamespace as NS
    from module1_intake.voice.asr import WhisperASR

    class Model:
        def transcribe(self, samples, initial_prompt=None, **_):
            sure = .7 if initial_prompt else .4
            return iter([NS(text='Tôi uống Vascam 5mg', start=0, end=1, avg_logprob=math.log(sure), no_speech_prob=0.0)]), None

    result = WhisperASR(model=Model())._run(object(), 'vi-VN')
    assert result.confidence == .4 and result.text == 'Tôi uống Vascam 5mg' and result.other_reading == ''


def test_an_ordinary_word_does_not_hide_the_suggestions():
    index = NameIndex(['Dong', 'Risongen 20', 'Vascam'], {'risongen': frozenset({'20'})})
    hint, = name_hints('Tôi đang uống ra dòng nghền 20, 20mg', index)
    assert not hint.in_catalog and hint.options[0] == 'Risongen'


@pytest.mark.parametrize('text, emergency', [
    ('Tôn ra máu.', True), ('Tôi nuôn ra máu', True), ('Còn tôi mốt hết cả vì thuốc', True), ('Tôi đau thắc ngực', True), ('Ba tôi bị độc quỷ', True),
    ('Vợ tôi ngứt siêu', True), ('Bà tôi họ xa máu', True), ('Bạn tôi bị mộ độc thúc', True), ('Bố tôi nói ngọc đột ngột', True),
    ('Nước cho ra màu đỏ', False), ('Thuốc độc quyền', False), ('Bác sĩ không trả lời', False),
    ('Tôi không nuôn ra máu', False), ('dữ liệu tham chiếu của người dùng', False), ('Tôi uống ngậm thuốc này', False),
    ('Tôi đau lưng buổi tối', False), ('Tôi uống hết hai viên thuốc', False)])
def test_a_long_emergency_sign_one_sound_off_still_counts(text, emergency):
    from module1_intake.nlp.interfaces.application import ApplicationService
    assert ApplicationService._assess_spoken(text).emergency is emergency


def test_an_emergency_sign_in_the_other_reading_counts_until_the_user_edits():
    from module1_intake.nlp.interfaces.application import ApplicationService
    draft = {'raw_transcript': 'Tôi đào thắt ngược', 'text': 'Tôi đào thắt ngược', 'other_reading': 'Tôi đau thắt ngực'}
    assert ApplicationService._assess_draft(draft).emergency
    assert not ApplicationService._assess_draft({**draft, 'text': 'Tôi đi chợ'}).emergency
    assert ApplicationService._assess_draft({**draft, 'text': 'Tôi bị khó thở', 'other_reading': ''}).emergency
