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
_UNIT = re.compile(r'\s*(?:mg|mcg|µg|g|ml|iu|%|mi\s?li\s?gam|milligram|miligram)(?!\w)', re.I)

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


class NameIndex:
    """Sound keys of the registered names; built once per catalog snapshot."""

    def __init__(self, names):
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

    def known(self, text: str) -> bool:
        return ' '.join(normalize(text).split()) in self._exact

    def scores(self, spans: list[str]) -> np.ndarray:
        """spans x names, 0..1."""
        keys = [sound(s) for s in spans]
        full = process.cdist(keys, self._sounds, scorer=Levenshtein.normalized_similarity, dtype=np.float32)
        seq = process.cdist(keys, self._sounds, scorer=Indel.normalized_similarity, dtype=np.float32)
        coarse = process.cdist([_coarse(k) for k in keys], self._coarse, scorer=Levenshtein.normalized_similarity, dtype=np.float32)
        first = np.array([[k[:1] == n[:1] for n in self._sounds] for k in keys], dtype=np.float32)
        return 0.4 * full + 0.2 * seq + 0.3 * coarse + 0.1 * first


def _slots(text: str):
    """(tokens, first, last) runs of words where a medicine name is expected.

    A run needs a medication context: a word of use before it, or a strength right after it. Everything between
    those two belongs to the run, because a misheard name is often made of ordinary words ("và cô bà môn 500mg")."""
    tokens = [(m.start(), m.end(), normalize(m.group())) for m in _TOKEN.finditer(text)]

    def closed(n):  # punctuation between tokens n-1 and n
        return n == 0 or re.search(r'[,;:.!?\n]', text[tokens[n - 1][1]:tokens[n][0]]) is not None

    def boundary(n):
        return tokens[n][2][0].isdigit() or tokens[n][2] in _STOP or tokens[n][2] in _LEAD_IN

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
        named = _strength_after(text, tokens, j + 1) or (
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


def name_hints(text: str, index: NameIndex) -> list[NameHint]:
    hints = []
    for tokens, first, last in _slots(text):
        whole = text[tokens[first][0]:tokens[last][1]]
        if _PURPOSE.match(normalize(whole)) and not index.known(whole):
            continue
        lead = first
        while lead < last and tokens[lead][2] in _LINK:
            lead += 1
        exact = next((n for n in range(first, lead + 1) if index.known(text[tokens[n][0]:tokens[last][1]])), None)
        if exact is not None:
            hints.append(NameHint(tokens[exact][0], tokens[last][1], text[tokens[exact][0]:tokens[last][1]], True, ()))
            continue
        keys = [(a, b) for a in range(first, last + 1) for b in range(a, min(last + 1, a + MAX_WORDS))
                if len(sound(text[tokens[a][0]:tokens[b][1]])) >= 3]
        if not keys:
            continue
        scores = index.scores([text[tokens[a][0]:tokens[b][1]] for a, b in keys])
        # Words of the run that a reading leaves out count against it; a linking word at the start does not.
        missing = np.array([last - b + max(0, a - lead) for a, b in keys], dtype=np.float32)
        scores = scores - 0.08 * missing[:, None]
        best = scores.max(axis=0)
        order = [int(n) for n in np.argsort(-best, kind='stable')[:MAX_OPTIONS] if best[n] >= MIN_SCORE]
        if order:
            a, b = keys[int(scores[:, order[0]].argmax())]
        else:
            a, b = lead, last
        heard = text[tokens[a][0]:tokens[b][1]]
        hints.append(NameHint(tokens[a][0], tokens[b][1], heard, index.known(heard),
                              () if index.known(heard) else tuple(index._names[n] for n in order)))
    return hints


_INDEXES: WeakKeyDictionary = WeakKeyDictionary()


def catalog_names(catalog) -> NameIndex:
    """The name index of a catalog snapshot (brand and ingredient names), built once and dropped with it."""
    if catalog not in _INDEXES:
        _INDEXES[catalog] = NameIndex([p.brand_name for p in catalog.products.values()] + list(catalog.ingredient_label.values()))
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
    (re.compile(r'(?<!\w)(?:ngất|ngấc) [sx]i[êe]?[uủũùúụỉĩìíịểễềếệ]{1,2}(?!\w)'), 'ngất xỉu'),
    (re.compile(r'(?<!\w)xưng(?= (?:môi|mặt|họng|lưỡi)(?!\w))|(?<=môi )xưng(?!\w)|(?<=mặt )xưng(?!\w)|(?<=lưỡi )xưng(?!\w)'), 'sưng'),
)


def emergency_spelling(text: str) -> str:
    """The transcript as the emergency screen should read it. For that screen only: never shown, stored or extracted."""
    text = ' '.join(text.lower().split())
    for pattern, sign in _EMERGENCY_SOUNDS:
        text = pattern.sub(sign, text)
    return text
