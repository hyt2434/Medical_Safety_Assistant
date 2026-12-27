"""G9 phase 1 (B019): nothing the user says is lost, and a misheard name is offered, never replaced."""
import pytest

from module1_intake.voice.asr import _without_subtitles
from module1_intake.voice.name_hints import NameIndex, name_hints
from tests.unit.module1_intake.test_g084_voice_reliability import heard

SUBTITLES = ['Hãy subscribe cho kênh Ghiền Mì Gõ Để không bỏ lỡ những video hấp dẫn', 'Cảm ơn các bạn đã theo dõi video.',
             'Hẹn gặp lại các bạn trong những video tiếp theo nhé!', 'Các bạn hãy đăng ký kênh để xem video mới nhất']


@pytest.mark.parametrize('line', SUBTITLES)
def test_a_line_made_only_of_subtitle_words_is_dropped(line):
    assert _without_subtitles(line) == ''
    assert heard(line, line)[0] == 'NO_SPEECH_DETECTED'


@pytest.mark.parametrize('line', [
    'Tôi uống Vascam 5mg, hẹn gặp lại các bạn', 'Tôi theo dõi kênh sức khỏe và uống Vascam 5mg', 'Xem video xong tôi uống Zorbinex',
    'Tôi xem video hướng dẫn uống Quxbrik 10mg', 'Hẹn gặp lại các bạn, Vascam', 'Hãy đăng ký kênh Vascam', 'Hẹn gặp lại quý vị 5mg',
    'Cảm ơn các bạn đã theo dõi video, tôi bị khó thở'])
def test_a_line_with_any_other_word_is_kept_whole(line):
    assert _without_subtitles(line) == line
    assert heard(line, line)[0] == line


def test_only_the_subtitle_sentence_is_taken_out():
    assert _without_subtitles('Tôi uống Vascam 5mg. Cảm ơn các bạn đã theo dõi video.') == 'Tôi uống Vascam 5mg.'
    assert _without_subtitles('Hẹn gặp lại các bạn! Tôi uống Zorbinex 2.5mg.') == 'Tôi uống Zorbinex 2.5mg.'


@pytest.mark.parametrize('line', ['Cảm ơn các bạn', 'Tôi uống Vascam 5mg', 'Không', 'Xác nhận'])
def test_ordinary_speech_is_left_alone(line):
    assert _without_subtitles(line) == line


# -- the first word of a longer registered name, and several medicines in one sentence --------
@pytest.fixture(scope='module')
def index():
    return NameIndex(['Panadol Extra', 'Panadol Viên Sủi', 'Pantajocin', 'Banzol', 'Partamol', 'Vascam', 'Natri clorid', 'Hoạt huyết dưỡng não'],
                     {'panadol extra': frozenset({'500', '65'}), 'panadol vien sui': frozenset({'500'}), 'pantajocin': frozenset({'500'}), 'vascam': frozenset({'5'})})


@pytest.mark.parametrize('said', ['panadô', 'Panadol', 'pa na đôn', 'panadon'])
def test_the_products_of_a_misheard_family_name_come_first(index, said):
    hint, = name_hints(f'Tôi đang uống {said} 500mg', index)
    assert hint.heard == said and not hint.in_catalog
    assert set(hint.options[:2]) == {'Panadol Extra', 'Panadol Viên Sủi'}


def test_a_shorter_reading_never_beats_the_full_name(index):
    assert name_hints('Tôi đang uống panadon extra 500mg', index)[0].options[0] == 'Panadol Extra'
    assert name_hints('Tôi đang uống vát xam 5mg', index)[0].options[0] == 'Vascam'


def test_every_medicine_of_the_sentence_gets_its_own_suggestions(index):
    first, second = name_hints('Tôi đang uống panadô 500mg và vát xam 5mg', index)
    assert first.options[0].startswith('Panadol') and second.options[0] == 'Vascam'


def test_the_transcript_itself_is_never_changed(index):
    text = 'Tôi đang uống panadô 500mg'
    hint, = name_hints(text, index)
    assert text[hint.start:hint.end] == hint.heard == 'panadô'


def test_a_name_said_alone_gets_suggestions_when_a_name_was_asked_for(index):
    assert name_hints('Panadô.', index) == []
    hint, = name_hints('Panadô.', index, naming=True)
    assert hint.heard == 'Panadô' and hint.options[0].startswith('Panadol')
    for answer in ('Không rõ', 'Bỏ qua thuốc này', 'Tôi không nhớ', 'Mỗi ngày hai viên', 'Thuốc huyết áp'):
        assert name_hints(answer, index, naming=True) == [], answer
