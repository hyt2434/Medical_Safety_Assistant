"""Catalog names that sound like a word in a voice transcript, offered for an explicit choice.

Whisper writes unfamiliar brand names as Vietnamese syllables ("Vascam" -> "và scam"). This module finds the
part of the transcript where a medicine name is expected and ranks registered names by how similar they sound
when read in Vietnamese. It only reads: the transcript is never changed here, no product is identified, and a
strength or number is never part of a suggestion unless the transcript already repeats that number.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from weakref import WeakKeyDictionary

import numpy as np
from rapidfuzz import process
from rapidfuzz.distance import Indel, Levenshtein

from ..manual_input.text_utils import normalize

MAX_OPTIONS = 3
MIN_SCORE = 0.62        # Below this the names do not sound alike; show no option rather than a random one.
MIN_SCORE_STRENGTH = 0.55  # Enough when the name is also registered with the strength that was heard.
STRENGTH_BONUS = 0.15   # Ranks such names first. It never adds or changes a strength (measured in G8.5).
FAMILY_PENALTY = 0.03   # "Panadol" is short for "Panadol Extra", but a name that fits as a whole goes first.
MAX_WORDS = 5
_TOKEN = re.compile(r'[^\W\d_]+(?:[\'’.][^\W\d_]+)*|\d+(?:[.,]\d+)?', re.U)
# Words of an ordinary medication sentence (folded). They separate the places where a name can stand.
_PLAIN = frozenset('''
toi minh em anh chi ong ba bo me chau con be nguoi nha bac si duoc ke cho don toa dang da co bi thi la nay do kia
uong dung su nuot ngam tiem boi xit thuoc loai ten vien nen nang bao phim cung mem sui goi ong chai lo vi hop siro dang
sang trua chieu toi khuya dem buoi moi ngay lan luc truoc sau khi an ngu gio tuan thang hom mg mcg g ml iu miligam
milligram miligram gam va voi cung them hoac hay roi nua mot hai bon nam sau bay tam chin muoi lieu ham luong
ngung khong con van cua quen nham qua het rang nho biet muon hoi chua sua thanh thay doi bo xoa so thu hoat chat gi nao tac phu cong dung de lam trong ngoai
'''.split())
# Words of use: a name may follow one of these ("uống X", "kê cho tôi X") ...
_USE = frozenset('uong dung nuot ngam tiem boi xit thuoc ke'.split())
# ... directly or after one of these. A name never spans any of them.
_LEAD_IN = _USE | frozenset('cho toi minh dang them loai'.split())
# It ends before a form, a time or a number.
_STOP = frozenset('vien dang goi siro moi buoi ngay sang trua chieu luc truoc sau khi hai mot gi khong'.split())
# Whisper often hears the first syllable of a name as one of these ("và scam", "và culprit").
_LINK = frozenset('va vao voi ba da de do chi me si con can'.split())
# "thuốc huyết áp", "thuốc dạ dày", "uống cà phê": a purpose or a drink, not a medicine name.
_PURPOSE = re.compile(r'(?:(?:ha|cao|dau|dieu tri|tri|chua|giam|on dinh) )?(?:nuoc|ruou|bia|ca phe|huyet ap|tieu duong|dai thao duong|da day|bao tu|dau dau|dau bung|dau lung|dau khop|xuong khop|nhuc dau'
                      r'|giam dau|ha sot|cam cum|cam lanh|di ung|khang sinh|khang viem|chong viem|chong dong|mo mau|tim mach|an than|than kinh'
                      r'|tay giun|nhuan trang|tranh thai|dong y|tay y)\b')
_ACCENT = re.compile(r'[^\x00-\x7f]')
_UNIT = re.compile(r'\s*(?:mg|mcg|µg|g|ml|iu|%|mi\s?li\s?gam|milligram|miligram)(?!\w)', re.I)

# First words of ingredient and maker names. Said alone they do not stand for one product.
_NO_FAMILY = frozenset('natri sodium magnesi magnesium calcium potassium ferrous aluminum anhydrous luman acetyl vitamin'.split())

# Spelling -> rough Vietnamese reading. Order matters; the result is only ever compared, never shown.
_SOUNDS = [(re.compile(a), b) for a, b in (
    (r'[^a-z]', ''), (r'ph', 'f'), (r'th', 't'), (r'tr|ch', 'c'), (r'gh', 'g'), (r'ng(?=[aeiouy])', 'n'), (r'nh', 'n'),
    (r'kh', 'k'), (r'qu', 'kv'), (r'ck', 'k'), (r'[cs](?=[eiy])', 's'), (r'x', 's'), (r'z|gi(?=[aeou])|j', 'd'),
    (r'c|q', 'k'), (r'y', 'i'), (r'w', 'v'), (r'ou|oo|au', 'o'), (r'ea|ee|ie|ei', 'i'), (r'ai|ay', 'e'),
    (r'(.)\1+', r'\1'), (r'e$', ''))]


def sound(text: str) -> str:
    """Rough reading of a name: accents, spaces and spelling variants of one sound are removed."""
    value = normalize(text)
    for pattern, replacement in _SOUNDS:
        value = pattern.sub(replacement, value)
    return value


def _coarse(value: str) -> str:
    """Consonants only, with the ones Vietnamese readers merge at the end of a syllable."""
    return re.sub(r'[aeiou]', '', value.translate(str.maketrans('lrbgdz', 'nnpktt')))


@dataclass(frozen=True)
class NameHint:
    start: int                 # offsets in the transcript
    end: int
    heard: str
    in_catalog: bool           # the words as written already are a registered name
    options: tuple[str, ...]   # registered names that sound similar, best first
    # Names above that are registered, but not with the strength heard: name -> registered strengths in mg.
    other_strengths: tuple[tuple[str, tuple[str, ...]], ...] = ()


def _base(name: str) -> str:
    """Normalized brand word(s) without the number: "Hatacil 500" -> "hatacil"."""
    return ' '.join(normalize(re.split(r'\s+(?=\d)|[/(,]', name.strip())[0]).split())


class NameIndex:
    """Sound keys of the registered names; built once per catalog snapshot."""

    def __init__(self, names, strengths=None):
        """strengths: normalized name without its number -> registered amounts in mg, as written ("37.5")."""
        bases: dict[str, str] = {}
        self._exact = set()
        for name in names:
            self._exact.add(' '.join(normalize(name).split()))
            base = re.split(r'\s+(?=\d)|[/(,]', name.strip())[0].strip()
            if len(re.sub(r'[^A-Za-z]', '', normalize(base))) >= 4 and len(base.split()) <= 3:
                bases.setdefault(' '.join(normalize(base).split()), base)
        self._names = sorted(bases.values(), key=str.lower)
        self._exact.update(bases)
        self._sounds = [sound(n) for n in self._names]
        self._coarse = [_coarse(s) for s in self._sounds]
        # People say "Panadol" for "Panadol Extra": the first word of a longer name is compared as well.
        short = [(n, name.split()[0]) for n, name in enumerate(self._names) if ' ' in name]
        short = [(n, word) for n, word in short if re.fullmatch(r'[A-Za-z]{5,}', word) and word.lower() not in _NO_FAMILY
                 and word.lower() not in self._exact]
        self._family = np.array([n for n, _ in short], dtype=int)
        self._family_sounds = [sound(word) for _, word in short]
        self._family_coarse = [_coarse(s) for s in self._family_sounds]
        self._strengths = strengths or {}
        self._by_strength: dict[str, list[int]] = {}
        for n, name in enumerate(self._names):
            for value in self.strengths(name):
                self._by_strength.setdefault(value, []).append(n)

    def strengths(self, name: str) -> frozenset[str]:
        return self._strengths.get(_base(name), frozenset())

    def with_strength(self, numbers) -> np.ndarray:
        found = np.zeros(len(self._names), dtype=bool)
        for value in numbers:
            found[self._by_strength.get(value, [])] = True
        return found

    def known(self, text: str) -> bool:
        return ' '.join(normalize(text).split()) in self._exact

    def scores(self, spans: list[str]) -> np.ndarray:
        """spans x names, 0..1."""
        keys = [sound(s) for s in spans]
        scores = self._similarity(keys, self._sounds, self._coarse)
        if len(self._family):
            family = self._similarity(keys, self._family_sounds, self._family_coarse) - FAMILY_PENALTY
            scores[:, self._family] = np.maximum(scores[:, self._family], family)
        return scores

    @staticmethod
    def _similarity(keys, sounds, coarse_sounds) -> np.ndarray:
        full = process.cdist(keys, sounds, scorer=Levenshtein.normalized_similarity, dtype=np.float32)
        seq = process.cdist(keys, sounds, scorer=Indel.normalized_similarity, dtype=np.float32)
        coarse = process.cdist([_coarse(k) for k in keys], coarse_sounds, scorer=Levenshtein.normalized_similarity, dtype=np.float32)
        first = np.array([[k[:1] == n[:1] for n in sounds] for k in keys], dtype=np.float32)
        return 0.4 * full + 0.2 * seq + 0.3 * coarse + 0.1 * first


def _slots(text: str, naming: bool = False):
    """(tokens, first, last) runs of words where a medicine name is expected.

    A run needs a medication context: a word of use before it, or a strength right after it. Everything between
    those two belongs to the run, because a misheard name is often made of ordinary words ("và cô bà môn 500mg").
    ``naming``: the chatbot has just asked for a name, so the first words of the answer need no context ("Panadô")."""
    tokens = [(m.start(), m.end(), normalize(m.group())) for m in _TOKEN.finditer(text)]

    def closed(n):  # punctuation between tokens n-1 and n
        return n == 0 or re.search(r'[,;:.!?\n]', text[tokens[n - 1][1]:tokens[n][0]]) is not None

    def boundary(n):
        unit = n > 0 and tokens[n - 1][2][0].isdigit() and _UNIT.match(text, tokens[n - 1][1])  # "500mg và X": "mg" is no part of X.
        return tokens[n][2][0].isdigit() or unit or tokens[n][2] in _STOP or tokens[n][2] in _LEAD_IN

    i, used = 0, False
    while i < len(tokens):
        if boundary(i):
            used = used or tokens[i][2] in _USE
            i += 1
            continue
        j = i
        while j + 1 < len(tokens) and not closed(j + 1) and not boundary(j + 1):
            j += 1
        words = [t[2] for t in tokens[i:j + 1]]
        named = naming and i == 0 or _strength_after(text, tokens, j + 1) or (
            used and (words[0] in ('va', 'voi') or (i > 0 and not closed(i) and tokens[i - 1][2] in _LEAD_IN)))
        if named and any(w not in _PLAIN and w not in _LINK for w in words) and sum(map(len, words)) >= 4:
            yield tokens, i, j
        i = j + 1


def _strength_after(text, tokens, n):
    """A number at token n that is, or is followed by, an amount with a unit ("50-50mg", "8, 8mg")."""
    for k in range(n, min(n + 2, len(tokens))):
        if not tokens[k][2][0].isdigit():
            return False
        if _UNIT.match(text, tokens[k][1]):
            return True
    return False


def _numbers_after(text, tokens, n):
    """(numbers right after the name, the one written with "mg"): "X 50, 50mg" -> ({"50"}, "50")."""
    numbers, amount = set(), None
    for k in range(n, min(n + 2, len(tokens))):
        if not tokens[k][2][0].isdigit():
            break
        value = text[tokens[k][0]:tokens[k][1]].replace(',', '.')
        numbers.add(value)
        if re.match(r'\s*(?:mg|mi\s?li\s?gam|milligram|miligram)(?!\w)', text[tokens[k][1]:], re.I):
            amount = value
            break
    return numbers, amount


@dataclass(frozen=True)
class _Slot:
    tokens: list
    first: int
    last: int
    lead: int
    keys: list          # candidate word spans (a, b)
    scores: np.ndarray  # spans x names, by sound only
    matches: np.ndarray  # names registered with a number heard after them
    amount: str | None
    exact: int | None


def _read(text: str, index: NameIndex, naming: bool = False) -> list[_Slot]:
    slots = []
    for tokens, first, last in _slots(text, naming):
        whole = text[tokens[first][0]:tokens[last][1]]
        if _PURPOSE.match(normalize(whole)) and not index.known(whole):
            continue
        lead = first
        while lead < last and tokens[lead][2] in _LINK:
            lead += 1
        exact = next((n for n in range(first, lead + 1) if index.known(text[tokens[n][0]:tokens[last][1]])), None)
        keys = [(a, b) for a in range(first, last + 1) for b in range(a, min(last + 1, a + MAX_WORDS))
                if len(sound(text[tokens[a][0]:tokens[b][1]])) >= 3]
        if not keys and exact is None:
            continue
        numbers, amount = _numbers_after(text, tokens, last + 1)
        scores = np.zeros((0, 0), dtype=np.float32)
        if exact is None:
            # Words of the run that a reading leaves out count against it; a linking word at the start does not.
            missing = np.array([last - b + max(0, a - lead) for a, b in keys], dtype=np.float32)
            scores = index.scores([text[tokens[a][0]:tokens[b][1]] for a, b in keys]) - 0.08 * missing[:, None]
            for n, (a, b) in enumerate(keys):  # "ra dòng nghền": the one word "dòng" is not the product "Dong".
                if (a > lead or b < last) and index.known(text[tokens[a][0]:tokens[b][1]]) and _ACCENT.search(text[tokens[a][0]:tokens[b][1]]):
                    scores[n] = 0
        slots.append(_Slot(tokens, first, last, lead, keys, scores, index.with_strength(numbers), amount, exact))
    return slots


def name_hints(text: str, index: NameIndex, other: str = '', naming: bool = False) -> list[NameHint]:
    """Hints for `text`. `other` is a second reading of the same audio: it can only add or reorder options."""
    slots = _read(text, index, naming)
    second = _read(other, index, naming) if other and any(s.exact is None for s in slots) else []
    if len(second) != len(slots):
        second = [None] * len(slots)  # The readings do not line up, so nothing says which name belongs where.
    hints = []
    for slot, twin in zip(slots, second):
        tokens, last = slot.tokens, slot.last

        def unusual(names):
            known = ((name, index.strengths(name)) for name in names)
            return tuple((name, tuple(sorted(values, key=float))) for name, values in known
                         if slot.amount and values and slot.amount not in values)
        if slot.exact is not None:
            heard = text[tokens[slot.exact][0]:tokens[last][1]]
            hints.append(NameHint(tokens[slot.exact][0], tokens[last][1], heard, True, (), unusual([heard])))
            continue
        best, matches = slot.scores.max(axis=0), slot.matches
        if twin is not None and twin.exact is None:
            best, matches = np.maximum(best, twin.scores.max(axis=0)), matches | twin.matches
        allowed = best >= np.where(matches, MIN_SCORE_STRENGTH, MIN_SCORE)
        rank = np.where(allowed, best + STRENGTH_BONUS * matches, -1)
        order = [int(n) for n in np.argsort(-rank, kind='stable')[:MAX_OPTIONS] if allowed[n]]
        if twin is not None and twin.exact is not None:  # The other reading is a registered name as it stands.
            name = other[twin.tokens[twin.exact][0]:twin.tokens[twin.last][1]]
            exact = next((n for n, x in enumerate(index._names) if _base(x) == _base(name)), None)
            if exact is not None:
                order = ([exact] + [n for n in order if n != exact])[:MAX_OPTIONS]
        a, b = slot.keys[int(slot.scores[:, order[0]].argmax())] if order else (slot.lead, last)
        heard = text[tokens[a][0]:tokens[b][1]]
        options = () if index.known(heard) else tuple(index._names[n] for n in order)
        hints.append(NameHint(tokens[a][0], tokens[b][1], heard, index.known(heard), options, unusual(options or [heard])))
    return hints


_INDEXES: WeakKeyDictionary = WeakKeyDictionary()


def catalog_names(catalog) -> NameIndex:
    """The name index of a catalog snapshot (brand and ingredient names), built once and dropped with it."""
    if catalog not in _INDEXES:
        strengths: dict[str, set[str]] = {}
        for p in catalog.products.values():
            written = ' '.join(str(getattr(p, field, None) or '') for field in ('brand_name', 'strength', 'ingredients'))
            strengths.setdefault(_base(p.brand_name), set()).update(
                value.replace(',', '.') for value in re.findall(r'(\d+(?:[.,]\d+)?) ?mg', written))
        _INDEXES[catalog] = NameIndex([p.brand_name for p in catalog.products.values()] + list(catalog.ingredient_label.values()),
                                      {name: frozenset(values) for name, values in strengths.items()})
    return _INDEXES[catalog]


_COMMANDS = {sound(c): c for c in ('Xác nhận', 'Hủy yêu cầu')}


def spoken_command(text: str) -> str | None:
    """The command a short transcript sounds like but is not ("Sắc Nhân" -> "Xác nhận")."""
    words = ' '.join(normalize(text).strip(' .!?,').split())
    if len(words.split()) > 4 or words in {normalize(c) for c in _COMMANDS.values()}:
        return None
    best = max(_COMMANDS, key=lambda c: Levenshtein.normalized_similarity(sound(words), c))
    return _COMMANDS[best] if Levenshtein.normalized_similarity(sound(words), best) >= 0.8 else None


_REPEATED = re.compile(r'(?<![\d.,])(\d+(?:[.,]\d+)?)\s*[-–]\s*\1(?=\s?(?:mg|mcg|g|ml)\b)', re.I)


def separate_repeated_number(text: str) -> str:
    """"Ibu Hera 400-400mg" was said as two numbers (name, then strength), not as a range. No digit changes."""
    return _REPEATED.sub(r'\1, \1', text)


# Words that sound the same (gi/d/r, s/x) or nearly the same as an emergency sign. Accents are kept, so "có đạt"
# (reached) and "có rất" (there is much) are not touched.
_EMERGENCY_SOUNDS = (
    (re.compile(r'(?<!\w)c[oó] (?:[dr]|gi)(?:ật|ậc)(?!\w)'), 'co giật'),
    (re.compile(r'(?<!\w)ng[ấứ][tc] [sx]i[êe]?[uủũùúụỉĩìíịểễềếệ]{1,2}(?!\w)'), 'ngất xỉu'),
    (re.compile(r'(?<!\w)xưng(?= (?:môi|mặt|họng|lưỡi)(?!\w))|(?<=môi )xưng(?!\w)|(?<=mặt )xưng(?!\w)|(?<=lưỡi )xưng(?!\w)'), 'sưng'),
    # Final t/c and ng/c, and initial ng/m, are often confused (G8.5).
    (re.compile(r'(?<!\w)đ[ộốôọ][tc] qu[yỵỷỳýịỉ](?!\w)'), 'đột quỵ'),
    (re.compile(r'(?<!\w)(?:ng|m)ộ độc (?=th[uú]?[ốuú]?c(?!\w))'), 'ngộ độc '),
    (re.compile(r'(?<!\w)nói ng[ọộ](?:c|n)(?!\w)'), 'nói ngọng'),
)


# Longer signs may be one sound off ("tôn ra máu"). Two-syllable signs are left out: too many ordinary words are that close.
_EMERGENCY_SIGNS = tuple((sign, len(sign.split()), sound(sign)) for sign in (
    'đau thắt ngực', 'nôn ra máu', 'ho ra máu', 'yếu nửa người', 'uống hết cả vỉ thuốc', 'nuốt hết cả vỉ thuốc',
    'chảy máu không cầm'))
_MIN_SIGN = 0.8


def emergency_spelling(text: str) -> str:
    """The transcript as the emergency screen should read it. For that screen only: never shown, stored or extracted."""
    text = ' '.join(text.lower().split())
    for pattern, sign in _EMERGENCY_SOUNDS:
        text = pattern.sub(sign, text)
    words = [(m.start(), m.end()) for m in re.finditer(r'[^\W\d_]+', text)]
    for sign, size, key in _EMERGENCY_SIGNS:
        for n in range(len(words) - size + 1):
            start, end = words[n][0], words[n + size - 1][1]
            same = sum(normalize(text[a:b]) == w for (a, b), w in zip(words[n:n + size], normalize(sign).split()))
            if 'máu' in sign and 'máu' not in text[start:end]:  # "ra màu" is only a colour.
                continue
            if 2 * same >= size and Levenshtein.normalized_similarity(sound(text[start:end]), key) >= _MIN_SIGN:
                return text[:start] + sign + text[end:]
    return text
