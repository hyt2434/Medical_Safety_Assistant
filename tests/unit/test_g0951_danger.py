"""G9.5.1: emergency signs in everyday words, the offline scorer, and the limits on what may add or remove an emergency."""
import json

import pytest

from src.module1_intake.nlp.understanding import danger_scorer
from src.module1_intake.nlp.understanding.safety_gate import assess


@pytest.mark.parametrize('text', [
    'cha tôi bị co giật', 'bé trợn ngược rồi cứng đờ ra', 'be bi co dat', 'ông đau thắt ngực từng cơn', 'cứ nhói tim từng cơn, tay trái rã rời',
    'mẹ em ngất sỉu rồi', 'chưa ăn gì nên ngất xỉu', 'máu phun ra hoài không cầm được', 'bé nuốt viên pin cúc áo', 'uống hết cả vỉ thuốc ngủ',
    'ba toi khong tho duoc', 'miệng méo xệch, nói đớ', 'em không muốn sống nữa',
])
def test_everyday_words_for_an_emergency(text):
    assert assess(text).emergency


@pytest.mark.parametrize('text', [
    'uống từ từ thôi', 'cắt móng tay cho bé', 'vai đau tay không giơ lên được', 'tôi từng đột quỵ', 'ba tôi từng bị nhồi máu cơ tim, giờ uống Aspirin',
    'mẹ tôi không bị co giật', 'co giật là gì?', 'nếu bị khó thở thì phải làm sao?', 'hồi nhỏ tôi từng nuốt nhầm thuốc', 'đau muốn chết',
    'Tôi uống Coversyl 5mg mỗi sáng', 'Tôi bị đau đầu từ hôm qua',
])
def test_denied_past_hypothetical_and_ordinary_words(text):
    assert not assess(text).emergency


@pytest.fixture
def scored(monkeypatch):
    def set_score(value, category='stroke'):
        monkeypatch.setattr(danger_scorer, 'score', lambda text: (category, value))
    return set_score


def test_a_high_score_adds_an_emergency_and_a_lower_one_only_a_doubt(scored):
    scored(danger_scorer.FIRES)
    found = assess('tôi thấy trong người lạ lắm')
    assert found.emergency and found.categories == ('stroke',)
    scored(danger_scorer.FIRES - .01)
    found = assess('tôi thấy trong người lạ lắm')
    assert not found.emergency and found.score == danger_scorer.FIRES - .01


@pytest.mark.parametrize('text', ['mẹ tôi không bị co giật', 'tôi từng đột quỵ'])
def test_the_score_does_not_overrule_a_denial_or_the_past(scored, text):
    scored(1.0)
    assert not assess(text).emergency


def test_the_score_never_takes_an_emergency_away(scored):
    scored(0.0)
    assert assess('mẹ tôi đang co giật').emergency


def test_without_its_weights_the_rules_go_on(monkeypatch, tmp_path):
    danger_scorer._model.cache_clear(), danger_scorer.score.cache_clear()
    monkeypatch.setattr(danger_scorer, '_WEIGHTS', tmp_path / 'missing.json')
    try:
        assert danger_scorer.score('mẹ tôi đang co giật') == (None, 0.0)
        assert assess('mẹ tôi đang co giật').emergency
    finally:
        danger_scorer._model.cache_clear(), danger_scorer.score.cache_clear()


def test_the_weights_file_is_whole():
    data = json.loads(danger_scorer._WEIGHTS.read_text(encoding='utf-8'))
    assert data['classes'][0] == 'none' and len(data['bias']) == len(data['classes'])
    assert all(len(row) == len(data['classes']) for row in data['weights'].values())
    assert 0 < danger_scorer.ASKS < danger_scorer.ALONE < danger_scorer.FIRES < 1
