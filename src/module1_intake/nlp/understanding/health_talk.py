"""G9.5: everyday health talk in Vietnamese. Pure text rules: no I/O, no model, no clinical judgement.

A turn is only described: which symptoms it states, whose they are, since when, and what it asks. Nothing is diagnosed and
no cause is inferred; "after a medicine" repeats what the user said. The emergency gate runs before this module and is not
affected by it. The memory of a conversation is read again from that conversation's own messages, so nothing is stored and
nothing can come from another conversation or another user.
"""
from dataclasses import dataclass, field, replace
from functools import lru_cache
import re
import unicodedata

from .medicine_names import _FOLLOW_UP
from .validation import fold

# What a turn asks about a symptom.
SEE_DOCTOR, WHAT_TO_DO, SERIOUS, CAUSE, FREE = 'SEE_DOCTOR', 'WHAT_TO_DO', 'SERIOUS', 'CAUSE', 'FREE'
# Whole turns of general conversation.
IDENTITY, NOT_A_DOCTOR, HOW_ARE_YOU, BYE, OKAY, WORRY, SAD, LOST, GREETING = (
    'IDENTITY', 'NOT_A_DOCTOR', 'HOW_ARE_YOU', 'BYE', 'OKAY', 'WORRY', 'SAD', 'LOST', 'GREETING')
SELF = 'SELF'


@dataclass(frozen=True)
class Symptom:
    key: str
    name: str                    # how it is said back to the user
    said: str | None = field(default=None, compare=False)  # the user's own words for it, when they are usual ones
    page: str | None = None      # title of the MedlinePlus topic that is about exactly this symptom


def _s(key, name, page, *phrases):
    return Symptom(key, name, page=page), (name, *phrases)


# Only words for what a person feels. A disease ("tiểu đường", "sốt xuất huyết") is not a symptom and is left to the other
# routes. A page is given only when the approved corpus has a topic about the symptom itself, never about one possible cause.
_VOCABULARY = [
    _s('cough', 'ho', 'Cough', 'ho khan', 'ho có đờm', 'ho đờm', 'ho nhiều', 'ho sù sụ', 'ho húng hắng'),
    _s('headache', 'đau đầu', 'Headache', 'nhức đầu', 'nhứt đầu', 'đau nửa đầu', 'đau nữa đầu', 'đâu đầu', 'đau đàu', 'đau dầu', 'đầu đau', 'đầu nhức',
       'đau cái đầu', 'nhức cái đầu', 'nhức nửa đầu', 'nặng đầu', 'đau đầu nhức óc'),
    _s('fever', 'sốt', 'Fever', 'phát sốt', 'nóng sốt', 'sốt cao', 'sốt nhẹ', 'lên cơn sốt'),
    _s('sore_throat', 'đau họng', 'Sore Throat', 'rát họng', 'rát cổ họng', 'đau cổ họng', 'đau rát họng', 'viêm họng', 'ngứa họng', 'ngứa cổ họng', 'họng đau'),
    _s('cold', 'cảm lạnh', 'Common Cold', 'cảm cúm', 'bị cảm cúm', 'bị cảm lạnh', 'bị cảm'),
    _s('runny_nose', 'sổ mũi', None, 'xổ mũi', 'chảy mũi', 'chảy nước mũi', 'sụt sịt'),
    _s('blocked_nose', 'nghẹt mũi', None, 'ngạt mũi', 'tắc mũi'),
    _s('sneezing', 'hắt hơi', None, 'hắt xì', 'nhảy mũi'),
    _s('dizziness', 'chóng mặt', 'Dizziness and Vertigo', 'trống mặt', 'chống mặt', 'hoa mắt', 'choáng', 'choáng váng', 'xây xẩm', 'quay cuồng', 'váng đầu',
       'đầu quay', 'đầu óc quay cuồng', 'chóng mặt hoa mắt'),
    _s('nausea', 'buồn nôn', 'Nausea and Vomiting', 'bùn nôn', 'nôn', 'nôn ói', 'ói', 'ói mửa', 'nôn mửa', 'mắc ói', 'muốn ói', 'muốn nôn', 'buồn ói', 'nôn nao'),
    _s('diarrhea', 'tiêu chảy', 'Diarrhea', 'ỉa chảy', 'bị đi ngoài', 'đi ngoài nhiều', 'đi ngoài liên tục', 'đi ngoài mấy', 'đi cầu lỏng', 'đi lỏng', 'đi ngoài lỏng', 'đi phân lỏng', 'tào tháo đuổi', 'tào tháo rượt'),
    _s('constipation', 'táo bón', 'Constipation', 'bị táo', 'không đi cầu được', 'khó đi cầu'),
    _s('abdominal_pain', 'đau bụng', 'Abdominal Pain', 'bụng đau', 'quặn bụng', 'đau quặn bụng', 'bụng quặn đau', 'bụng đau quặn', 'đau quặn', 'đau bao tử', 'đau dạ dày', 'nhói bụng', 'xót ruột'),
    _s('abdominal_discomfort', 'khó chịu ở bụng', None, 'khó chịu bụng', 'khó chịu trong bụng', 'bụng khó chịu'),
    _s('body_aches', 'đau nhức người', None, 'nhức mình', 'nhức mình nhức mẩy', 'nhức mình mẩy', 'ê ẩm', 'ê ẩm người', 'ê ẩm cả người', 'ê ẩm toàn thân'),
    _s('insomnia', 'mất ngủ', 'Insomnia', 'khó ngủ', 'không ngủ được', 'ngủ không được', 'chẳng ngủ được', 'thức trắng', 'trằn trọc'),
    _s('fatigue', 'mệt', 'Fatigue', 'mệt mỏi', 'uể oải', 'kiệt sức', 'đuối sức', 'mệt lả', 'rã rời', 'đuối'),
    _s('rash', 'nổi mẩn', 'Rashes', 'phát ban', 'nổi ban', 'nổi mẫn', 'nổi mẩn đỏ', 'mẩn đỏ', 'nổi sẩn', 'nốt đỏ', 'nổi nốt đỏ'),
    _s('hives', 'nổi mề đay', 'Hives', 'mề đay', 'mày đay', 'nổi mày đay'),
    _s('itching', 'ngứa', 'Itching', 'ngứa ngáy', 'ngứa da'),
    _s('heartburn', 'ợ nóng', 'Heartburn', 'ợ chua', 'nóng rát ngực dưới'),
    _s('indigestion', 'đầy bụng', 'Indigestion', 'khó tiêu', 'chướng bụng', 'ăn không tiêu', 'ì ạch'),
    _s('gas', 'đầy hơi', 'Gas', 'xì hơi nhiều'),
    _s('back_pain', 'đau lưng', 'Back Pain', 'mỏi lưng', 'nhức lưng', 'lưng đau', 'đau thắt lưng'),
    _s('muscle_cramps', 'chuột rút', 'Muscle Cramps', 'vọp bẻ'),
    _s('period_pain', 'đau bụng kinh', 'Period Pain', 'đau kinh'),
    _s('tremor', 'run tay', 'Tremor', 'run chân', 'run tay chân', 'tay run', 'run rẩy', 'tay chân run'),
    _s('tinnitus', 'ù tai', 'Tinnitus', 'ù lỗ tai'),
    _s('dry_mouth', 'khô miệng', 'Dry Mouth'),
    _s('stress', 'căng thẳng', 'Stress', 'stress'),
    _s('anxiety', 'lo âu', None, 'bồn chồn', 'hồi hộp', 'bất an'),
    _s('palpitations', 'tim đập nhanh', None, 'đánh trống ngực', 'tim đập mạnh'),
    _s('poor_appetite', 'chán ăn', None, 'ăn không ngon', 'biếng ăn', 'không muốn ăn'),
    _s('sleepiness', 'buồn ngủ', None, 'ngủ gà ngủ gật', 'lừ đừ'),
    _s('weight_loss', 'sụt cân', None, 'sút cân', 'giảm cân đột ngột', 'ốm đi nhiều', 'gầy đi nhiều'),
    _s('chills', 'ớn lạnh', None, 'lạnh run', 'rùng mình'),
    _s('sweating', 'đổ mồ hôi', 'Sweat', 'ra mồ hôi', 'toát mồ hôi', 'vã mồ hôi'),
    _s('blurred_vision', 'mờ mắt', None, 'nhìn mờ', 'mắt mờ', 'mắt nhìn mờ', 'nhìn không rõ'),
    _s('nosebleed', 'chảy máu cam', None, 'chảy máu mũi'),
    _s('hiccups', 'nấc cụt', None, 'nấc'),
    _s('unwell', 'khó chịu trong người', None, 'không khỏe', 'không khoẻ', 'khó ở', 'khó chịu', 'không được khỏe', 'lâng lâng', 'nôn nóng trong người'),
]
# Said back in the user's own words; every other phrase (typos, slang) is said back with the usual name.
_OWN_WORDS = frozenset(('ho khan', 'ho có đờm', 'nhức đầu', 'đau nửa đầu', 'sốt cao', 'sốt nhẹ', 'rát họng', 'viêm họng', 'ngứa họng', 'đau cổ họng', 'cảm cúm', 'chảy nước mũi', 'hoa mắt', 'choáng váng',
                        'xây xẩm', 'nôn', 'ói', 'nôn ói', 'đau dạ dày', 'đau bao tử', 'xót ruột', 'ê ẩm', 'nhức mình nhức mẩy', 'khó ngủ', 'mệt mỏi', 'uể oải', 'kiệt sức', 'phát ban', 'mẩn đỏ', 'mề đay', 'khó tiêu', 'chướng bụng', 'ợ chua', 'mỏi lưng',
                        'nhức lưng', 'đau thắt lưng', 'vọp bẻ', 'run chân', 'run rẩy', 'hồi hộp', 'bồn chồn', 'bất an', 'đánh trống ngực', 'tim đập mạnh', 'biếng ăn', 'lừ đừ', 'không khỏe', 'khó ở'))
_SAID = {'bị cảm': 'cảm', 'bị cảm cúm': 'cảm cúm'}
# "đau / nhức / mỏi / tê …" with a part of the body that has no topic of its own above.
_FEELS = {'đau', 'nhức', 'mỏi', 'tê', 'sưng', 'rát', 'ngứa', 'tê bì', 'đau nhức', 'nhức mỏi', 'đau mỏi', 'căng cứng', 'đỏ', 'sưng đau', 'cộm', 'bầm', 'chảy máu', 'phù', 'sưng phù'}
_PARTS = ['vai', 'cổ', 'gáy', 'vai gáy', 'cổ vai gáy', 'gối', 'đầu gối', 'khớp', 'răng', 'tai', 'mắt', 'chân', 'tay', 'tay chân', 'chân tay', 'bắp chân', 'cơ', 'hông', 'gót chân',
          'bàn chân', 'bàn tay', 'cổ tay', 'cổ chân', 'ngón tay', 'ngón chân', 'lòng bàn tay', 'lòng bàn chân', 'người', 'mình mẩy', 'khắp người', 'toàn thân', 'xương', 'xương khớp', 'háng', 'mông', 'nướu', 'lợi', 'lưỡi',
          'mắt cá', 'mắt cá chân', 'cẳng chân', 'đùi', 'hai chân', 'hai tay', 'bẹn', 'sườn', 'hàm', 'da', 'khuỷu tay', 'bả vai']


BODY = (*_PARTS, 'đầu', 'bụng', 'lưng', 'họng', 'mũi', 'ngực', 'dạ dày', 'mặt', 'môi', 'bao tử')


def _key(word):
    """One word as compared: letters, then marks in a fixed order, so "hoà" and "hòa" are the same word."""
    parts = unicodedata.normalize('NFD', word.lower())
    return ''.join(c for c in parts if not unicodedata.combining(c)) + '|' + ''.join(sorted(c for c in parts if unicodedata.combining(c)))


@dataclass(frozen=True)
class _Word:
    raw: str
    plain: str
    key: str
    start: int
    end: int
    clause: int                  # a phrase and what is said about it never run over a comma or a full stop


# Common typed shorthand, one word each; the text itself is never changed.
_SHORT = {'k': 'không', 'ko': 'không', 'kg': 'không', 'hok': 'không', 'hong': 'không', 'hông': 'không', 'khg': 'không', 'kh': 'không', 'hem': 'không', 'hổng': 'không', 'bi': 'bị',
          'dc': 'được', 'đc': 'được', 'dk': 'được', 'đk': 'được', 'j': 'gì', 'z': 'vậy', 'v': 'vậy', 'zậy': 'vậy', 'mk': 'mình', 'mik': 'mình', 'mìk': 'mình', 't': 'tôi', 'tui': 'tôi', 'e': 'em', 'r': 'rồi',
          'rùi': 'rồi', 'gòi': 'rồi', 'bs': 'bác sĩ', 'hqua': 'hôm qua', 'hnay': 'hôm nay', 'đag': 'đang', 'dag': 'đang', 'wa': 'quá', 'qá': 'quá', 'qua': 'qua', 'lm': 'làm', 'ntn': 'như thế nào',
          'đi': 'đi', 'uốg': 'uống', 'uog': 'uống', 'thíu': 'thiếu', 'h': 'giờ', 'xog': 'xong', 'bùn': 'buồn', 'pải': 'phải', 'fải': 'phải', 'phãi': 'phải', 'thui': 'thôi', 'hỉu': 'hiểu', 'j': 'gì', 'trc': 'trước', 'ns': 'nói', 'cx': 'cũng', 'nx': 'nữa', 'nch': 'nói chuyện', 'mún': 'muốn', 'hum': 'hôm', 'nhìu': 'nhiều', 'vs': 'với', 'ny': 'người yêu', 'nhứt': 'nhức', 's': 'sao', 'bv': 'bệnh viện', 'mih': 'mình', 'mìn': 'mình', 'tr': 'trời', 'wé': 'quá', 'we': 'quá', 'bjo': 'bây giờ', 'bít': 'biết', 'bik': 'biết', 'bit': 'biết', 'hỉu': 'hiểu', 'bh': 'bây giờ', 'ngta': 'người ta', 'uốn': 'uống', 'thuoc': 'thuoc'}


def _words(text, short=_SHORT):
    found, clause, last = [], 0, 0
    for match in re.finditer(r'\w+', text):
        raw = match.group()
        clause += bool(re.search(r'[,;.?!:\n]', text[last:match.start()]))
        last = match.end()
        # "Hông" / "hong" is "không" in chat, but the hip or the throat after "đau", "rát" …
        body = raw.lower() in {'hong', 'hông'} and found and found[-1].plain in {'dau', 'rat', 'viem', 'ngua', 'nhuc', 'moi', 'te', 'kho', 'sung'}
        for part in (raw if body else short.get(raw.lower(), raw)).split():
            found.append(_Word(raw, fold(part).lower(), _key(part), match.start(), match.end(), clause))
    return found


_PART_FIRST = {p.split()[0] for p in _PARTS} | {'đầu', 'bụng', 'lưng', 'họng', 'mũi'}
_FEELS_LAST = {f.split()[-1] for f in _FEELS} | {'quay', 'chịu'}
# Words between the part of the body and what is felt: "răng của tôi lại đau", "đầu em cứ quay".
_BETWEEN = {'tôi', 'em', 'mình', 'tui', 'tớ', 'cháu', 'con', 'của', 'bị', 'cứ', 'hơi', 'rất', 'lại', 'thấy', 'đang', 'này', 'bên', 'trái', 'phải', 'hay', 'cũng', 'toi', 'minh', 'cua', 'bi', 'cu', 'hoi', 'rat', 'lai', 'thay'}


def words(text):
    """The words of a turn with chat shorthand written out."""
    return _words(unicodedata.normalize('NFC', text))


def _index():
    table = {}
    entries = [(symptom, phrase) for symptom, phrases in _VOCABULARY for phrase in dict.fromkeys(phrases)]
    taken = {phrase for _, phrase in entries}
    for feels in _FEELS:
        for part in _PARTS:
            phrase = f'{feels} {part}'
            if phrase not in taken:
                page = 'Joint Disorders' if part in {'khớp', 'xương khớp'} else 'Tooth Disorders' if part == 'răng' else None
                entries.append((Symptom(f'local:{fold(phrase)}', phrase, page=page), phrase))
                entries.append((Symptom(f'local:{fold(phrase)}', phrase, page=page), f'{part} {feels}'))  # "Răng tôi đau quá"
    for symptom, phrase in entries:
        words = _words(phrase, {})  # "hông" is a part of the body here, not "không".
        loose = phrase.split()[0] in _PART_FIRST and phrase.split()[-1] in _FEELS_LAST
        table.setdefault(words[0].plain, []).append((symptom, words, loose, phrase))
    for options in table.values():
        options.sort(key=lambda item: -len(item[1]))
    return table


_TABLE = _index()
SYMPTOMS = {symptom.key: symptom for symptom, _ in _VOCABULARY}
_ACCENT = re.compile(r'[̀-̛̣̂̆̉̀́̃đ]')


def _accented(text):
    return bool(_ACCENT.search(unicodedata.normalize('NFD', text.lower())))


# A single unaccented syllable is several words ("ho": ho, họ, hộ). It counts only next to such words.
_BEFORE_SINGLE = {
    'ho': {'bi', 'hay', 'dang', 'con', 'lai', 'cu', 'hoi', 'them', 'va', 'kem', 'voi', 'khong', 'het', 'do', 'bot', 'thay', 'van', 'dau', 'sot', 'mui', 'met', 'hong', 'chi', 'ma', 'toan', 'be', 'me', 'chau', 'chung', 'chua'},
    'sot': {'bi', 'dang', 'hay', 'len', 'phat', 'lai', 'hoi', 'va', 'kem', 'cu', 'het', 'khong', 'do', 'ho', 'thay', 'van', 'be', 'me', 'chau', 'con', 'them', 'dau', 'met', 'voi', 'hong'},
    'non': {'bi', 'hay', 'cu', 'va', 'lai', 'muon', 'ho', 'dau', 'bung'}, 'oi': {'bi', 'mac', 'muon', 'va', 'cu'},
    'ngua': {'bi', 'thay', 'hay', 'va', 'cu', 'lai', 'nguoi', 'da'}, 'choang': None, 'met': None, 'duoi': set(), 'stress': None}
_AFTER_NEVER = {'ho': {'tro', 'khau', 'so', 'la', 'ten', 'hang', 'noi', 'bao', 'ke', 'cho', 'dan', 'toi', 'minh', 'da', 'dang'},
                'sot': {'thuoc', 'lai', 'ten', 'xuat', 'ret'}, 'ngua': {'thai', 'benh', 'ung'}, 'met': {'vuong', 'khoi'}}


def _single_ok(words, i, accented):
    plain = words[i].plain
    if words[i].raw[:1].isupper() and i + 1 < len(words) and words[i + 1].raw[:1].isupper():
        return False  # "Ho Chi Minh"
    if accented and words[i].raw.isascii() and plain not in {'ho', 'stress'} or not accented:
        before = words[i - 1].plain if i else None
        after = words[i + 1].plain if i + 1 < len(words) else None
        allowed = _BEFORE_SINGLE.get(plain, set())
        if after in _AFTER_NEVER.get(plain, ()) or (before or '').isdigit() and plain == 'met':
            return False
        return allowed is None or before is None or before in allowed
    return True


def _end_of(words, i, wanted, loose, accented):
    """The word after ``wanted`` when it is written from word ``i`` on, else ``None``."""
    at, skipped = i, 0
    for n, want in enumerate(wanted):
        while loose and n and at < len(words) and skipped < 4 and not _matches(words[at], want, accented) and words[at].raw.lower() in _BETWEEN:
            at, skipped = at + 1, skipped + 1
        if at >= len(words) or not _matches(words[at], want, accented):
            return None
        at += 1
    if loose and not accented and not skipped and not (at < len(words) and words[at].plain in {'qua', 'lam', 'nhuc', 'hoai', 'ghe'}):
        return None  # "mat dau", "tay dau": without accents this order alone is not a complaint.
    return at


def _matches(word, wanted, accented):
    return word.key == wanted.key or word.raw.isascii() and word.plain == wanted.plain and (not accented or word.raw.lower() not in _SHORT)


def _spans(words, accented):
    """(first word, word after the last, symptom) for every symptom written, longest first, without overlaps."""
    found, i = [], 0
    while i < len(words):
        hit = None
        for symptom, wanted, loose, phrase in _TABLE.get(words[i].plain, ()):
            end = _end_of(words, i, wanted, loose, accented)
            if end and words[i].clause == words[end - 1].clause and (len(wanted) > 1 or _single_ok(words, i, accented)):
                hit = (i, end, replace(symptom, said=_SAID.get(phrase, phrase if phrase in _OWN_WORDS else None)))
                break
        if hit and not _is_disease(words, hit):
            found.append(hit)
        i = hit[1] if hit else i + 1
    return found


# "Sốt xuất huyết", "ho gà", "cảm lạnh" inside a longer disease name.
_DISEASE_AFTER = {'sot': {'xuat', 'ret', 'virus', 'phat'}, 'ho': {'ga', 'lao'}, 'cam': set()}


def _is_disease(words, hit):
    i, end, _ = hit
    after = words[end].plain if end < len(words) else ''
    return end - i == 1 and after in _DISEASE_AFTER.get(words[i].plain, ())


# -- how a symptom is spoken of --------------------------------------------------------------------------------------
_TREATS = {'tri', 'chua', 'giam', 'ha', 'chong', 'phong', 'ngua', 'thuoc', 'siro', 'xiro', 'vien', 'khi', 'neu', 'luc', 'khang', 'cat', 'tranh', 'dieu', 'chung', 'benh'}
_LINK = {'phai', 'la', 'bi', 'thay', 'con', 'he', 'co', 'cam', 'nao', 'gi', 'them', 'nhieu', 'cam', 'giac'}
_BETTER = {'het', 'khoi', 'do', 'bot'}
_SAYS_BETTER = {'hết', 'khỏi', 'đỡ', 'bớt'}
_NOT = {'khong', 'chua', 'chang', 'cha'}


def _status(words, hit, accented, question=False):
    """'stated', 'absent' ("không sốt"), 'gone' ("hết ho rồi") or 'named' ("thuốc trị ho", "khi đau đầu")."""
    i = hit[0]
    near = [w for w in words[max(0, i - 6):i] if w.clause == words[i].clause]
    j = len(near)
    while j and near[j - 1].plain in _LINK:
        j -= 1
    lead, before = (near[j - 1], near[j - 2].plain if j > 1 else '') if j else (None, '')
    word = lead.plain if lead else ''
    if word in _BETTER and (lead.raw.lower() in _SAYS_BETTER or not accented and (word != 'do' or before in {'da', 'gio', 'nay', 'thay', 'van', *_NOT})):
        return 'stated' if before in {'van', *_NOT} else 'gone'
    if word in _NOT and lead.raw.lower() != 'chữa' and before not in {'co', 'sao'}:
        return 'absent'
    if question and word in {'lam', 'gay'}:
        return 'named'  # "Aspirin có làm đau dạ dày không?"
    if word in _TREATS and (j == len(near) or word in {'khi', 'neu', 'luc'}) or word == 'nguoi' and near[-1].plain == 'bi':
        return 'named'  # "thuốc ho", "khi bị đau đầu", "người bị ho"
    return 'stated'


# -- whose -----------------------------------------------------------------------------------------------------------
_OWNER = r'(?:tôi|mình|em|tui|tớ|cháu|con|anh|chị|nhà tôi|nhà em|nhà mình|nhà tui|của tôi|của em|của mình|của tui)'
_KIN = (r'(?:ông xã|bà xã|mẹ|má|bố|ba|cha|tía|bà nội|bà ngoại|ông nội|ông ngoại|bà|ông|vợ|chồng|con trai|con gái|con|bé|cháu nội|cháu ngoại|cháu trai|cháu gái|cháu|em trai|em gái|anh trai|chị gái|anh|chị|cô|dì|chú|cậu|mợ|thím'
        r'|bạn trai|bạn gái|người yêu|bạn|người nhà|hàng xóm|đồng nghiệp|sếp|chị dâu|em dâu|anh rể|em rể|bố chồng|mẹ chồng|bố vợ|mẹ vợ|bác)')
_IN_LAW = r'mẹ chồng|má chồng|bố chồng|ba chồng|mẹ vợ|má vợ|bố vợ|ba vợ|ba mẹ|bố mẹ|cha mẹ|ông bà'
_RELATIVE = [re.compile(rf'(?<!\w)(?P<kin>{_IN_LAW}|{_KIN}) {_OWNER}(?!\w)'),
             re.compile(r'(?<!\w)(?P<kin>em|cả nhà) (?:tôi|mình|tui|nhà tôi|nhà mình)(?!\w)'),
             re.compile(r'(?<!\w)(?P<kin>' + _IN_LAW + r'|mẹ|má|bố|cha|tía|bà nội|bà ngoại|ông nội|ông ngoại|ông xã|bà xã|vợ|chồng|bé|con trai|con gái|em bé|bạn trai|bạn gái|người yêu|cháu nội|cháu ngoại|cả nhà) (?:bị|đang|thấy|lại|cũng|uống|dùng|hay|vừa|mới|thì)(?!\w)'),
             re.compile(r'(?<!\w)(?:đứa|thằng|nhỏ|con|người|cô|ông|bà) (?P<kin>bạn)(?!\w)|(?<!\w)(?P<kin2>mẹ|má|bố|cha|vợ|chồng|bé|em bé) (?:có|còn|cứ|không|chưa|bữa|hôm|ho|sốt|đau|nên|cần|phải|nhà)(?!\w)'),
             re.compile(r'(?<!\w)(?:hỏi|xem|tra|kiểm tra|mua|lo)(?: \w+)? (?:cho (?P<kin>mẹ|má|bố|ba|cha|bà|ông|vợ|chồng|con|bé|cháu|bạn|người yêu|người nhà)|(?:giùm|giúp|dùm|hộ) (?P<kin2>mẹ|má|bố|ba|cha|bà|ông|vợ|chồng|bé|bạn|người yêu|người nhà))(?!\w)')]  # "Bác xem hộ con": the writer.
_PLAIN_RELATIVE = re.compile(r'\b(?P<kin>me|ma|bo|cha|ba noi|ba ngoai|ong noi|ong ngoai|vo|chong|con trai|con gai|chau noi|chau ngoai|em trai|em gai|anh trai|chi gai|ban trai|ban gai|nguoi yeu|nguoi nha|be|ba|ong|con|chau|ban)'
                             r' (?:toi|minh|em|tui|nha toi|nha em|nha minh|cua toi|cua em|cua minh)\b(?! (?:an|uong) )')
_PLAIN_KIN = {'me': 'mẹ', 'ma': 'mẹ', 'bo': 'bố', 'cha': 'cha', 'ba noi': 'bà nội', 'ba ngoai': 'bà ngoại', 'ong noi': 'ông nội', 'ong ngoai': 'ông ngoại', 'vo': 'vợ', 'chong': 'chồng', 'con trai': 'con trai',
              'con gai': 'con gái', 'em trai': 'em trai', 'em gai': 'em gái', 'anh trai': 'anh trai', 'chi gai': 'chị gái', 'ban trai': 'bạn trai', 'ban gai': 'bạn gái', 'nguoi yeu': 'người yêu',
              'nguoi nha': 'người nhà', 'be': 'bé', 'ba': 'người nhà', 'ong': 'ông', 'con': 'con', 'chau': 'cháu', 'chau noi': 'cháu nội', 'chau ngoai': 'cháu ngoại', 'ban': 'bạn'}
CHILD = frozenset({'con', 'bé', 'cháu', 'cháu nội', 'cháu ngoại', 'cháu trai', 'cháu gái', 'con trai', 'con gái', 'em bé', 'đứa nhỏ', 'đứa bé', 'đứa cháu', 'đứa con', 'đứa út', 'thằng bé', 'thằng nhỏ', 'thằng cháu', 'thằng con', 'thằng út', 'con bé', 'con nhỏ', 'con út'})
_SELF = re.compile(r'(?:^|, ?|còn )(?:tôi|mình|em|tui|toi|minh) (?:thì|thi) (?!(?:sao|thế|the|phải|phai|có|co|nên|nen)(?!\w))(?=\w)|(?:(?<!\w)(?:tôi|mình|tui|tớ|toi|minh)|^(?:em|t|cháu|con|e))(?: (?:cũng|thì|đang|lại|hay|vẫn|mới|vừa|cung|thi|dang|lai|van|moi|vua|còn|con|có|co|đã|da|không|khong|chỉ|chi))* (?:bị|thấy|uống|dùng|cảm thấy|đau|mệt|ho|sốt|nhức|hết|đỡ|khỏi|bớt|bi|thay|uong|dung|met|het|do|khoi|bot)(?!\w)'
                   r'|(?<!\w)(?:còn|con) (?:tôi|mình|tui|em|toi|minh) (?:thì|thi|bị|bi|đang|dang|uống|uong|dùng|dung)(?!\w)|(?<!\w)(?:của|cho|cua) (?:chính|chinh) (?:tôi|mình|toi|minh)(?!\w)|(?<!\w)(?:về|ve|cho|chuyện|chuyen) (?:tôi|mình|em|toi|minh) (?:trước|truoc)(?!\w)|^(?:tôi|mình|em|toi|minh)(?: trước| truoc)(?: đi| di| nhé| nhe)?$')
# "Ba bị cao huyết áp, đang uống X", "Ngoại dùng Y": a family word that opens the sentence is a person of its own, without "tôi" after it. Their
# medicines must never be taken for the writer's, so whoever is not clearly the writer is read as somebody else.
SOMEONE = 'người đó'
_OPENS = (r'(?:^|[,.;:!?] ?)(?:(?:à|ờ|ừ|ừm|dạ|vâng|còn|vậy|thế|rồi|mà|nhưng|tại|vì|do|hình như|chắc|nghe nói|hiện|hiện tại|giờ|bây giờ|trước đây|trước|hồi trước|dạo này|(?:hôm|sáng|trưa|chiều|tối) (?:nay|qua)|nãy|lúc nãy|thật ra|thực ra)'
          r' ,? ?)*')
_DOES = (r'(?:(?: (?:cũng|thì|đang|lại|hay|vẫn|mới|vừa|đã|còn|chỉ|phải|không|chưa|tự|toàn|được|cứ|thường|hiện|nay|có|năm nay|hôm nay|sáng nay|trước giờ|\d+ tuổi))* (?:bị|thấy|uống|dùng|xài|dừng|ngưng|ngừng|nghỉ|đổi|chuyển|cao huyết áp|huyết áp|tiểu đường'
         r'|đau|mệt|ho|sốt|nhức|mổ|kêu|than|có bệnh|có tiền sử|đi khám|được (?:\w+ ){0,3}kê|được bác sĩ)(?!\w)| thì(?= \w)(?! (?:sao|thế nào|phải|có|nên|được)))')
_ORDER = r'(?:hai|ba|tư|năm|sáu|bảy|tám|chín|mười|út|cả|lớn|nhỏ)'
# Two words that can only be somebody else ("anh họ", "thằng em", "bạn cùng phòng", "bà hàng xóm").
_THEIRS = (rf'{_IN_LAW}|ông nội|ông ngoại|bà nội|bà ngoại|ông xã|bà xã|(?:cậu|dì|chú|cô|bác|mợ|thím|anh|chị|ông|bà) {_ORDER}|(?:anh|chị|em|cháu|chú|bác|cô|bà con) họ|(?:anh|chị|em|con|cháu) (?:trai|gái|rể|dâu|nuôi|kế)|cháu (?:nội|ngoại)'
           r'|bạn (?:trai|gái|thân|học|bè|cũ|cùng \w+|đồng nghiệp|hàng xóm)|(?:ông|bà|cô|chú|bác|anh|chị|em|bạn) (?:hàng xóm|đồng nghiệp|cụ|giúp việc|chủ nhà|anh|chị|em|bạn|sếp|giáo)|(?:thằng|con|đứa|nhỏ) (?:em|bé|nhỏ|cháu|con|út|bạn|anh|chị)|(?:mẹ|ba|bố|má|vợ|chồng|con) của (?:bạn|sếp|anh|chị|em|cô|chú)(?: \w+)?'
           r'|cu \w+|cô giáo|thầy giáo|người yêu|người nhà|người quen|hàng xóm|đồng nghiệp|em bé')
_ALONE = r'mẹ|má|bố|cha|tía|vợ|chồng|bé|cụ|sếp|ông|bà(?! (?:bầu|đẻ))|nội|ngoại|mợ|dì|cậu|thím'
_BA = r'ba(?! ?(?:ngày|viên|tháng|tuần|lần|loại|thuốc|bữa|hôm|người|giờ|tiếng|cái|năm|bệnh|con|đứa|mươi|chục|buổi|cữ)(?!\w))'
_WHOSE = r'(?: (?:tôi|em|mình|tui|này|kia|cháu|con|nhà em|nhà tôi|nhà mình|của (?:tôi|em|mình|tui)))?'
_OPENING = re.compile(_OPENS + rf'(?P<kin>{_THEIRS}|{_ALONE}|{_BA}|bác|chú|cô|nhà em|nhà mình){_WHOSE}{_DOES}')
# The same in the middle of a sentence: "Norvasc này ba uống", "hôm qua mẹ được bác sĩ cho uống X". "Đàn bà", "thuốc nội" and "ngày ba" are not people.
_INSIDE = re.compile(rf'(?<!\w)(?<!đàn )(?<!thuốc )(?<!viện )(?<!khoa )(?<!sinh )(?<!viên )(?<!hàng )(?<!mỗi )(?<!thứ )(?<!lần )(?<!\d )(?<!chào )(?P<kin>{_THEIRS}|{_ALONE}|{_BA}){_WHOSE}(?=[ ]){_DOES}')
_NAMED_ALOUD = re.compile(r'(?<!\w)(?:cháu|con|em|bạn|bot|bé|cưng) (?:ơi|à|ạ|nhỉ)(?!\w)')  # "Bác bị nhức đầu cháu ơi": the writer.
_PLAIN_OPENING = re.compile(r'(?:^|[,.;!?] ?)(?:(?:a|con|hien|gio|roi|ma|tai|vi) )*(?P<kin>me|ba noi|ba ngoai|ong noi|ong ngoai|ong|ba|bo(?! (?:uong|dung|xai))|vo|chong|be|em gai|em trai|anh trai|chi gai|con trai|con gai|(?:me|bo|ba) (?:vo|chong))'
                            r'(?: (?:cung|dang|hay|van|moi|vua|da|chi))* (?:bi|uong|dung|xai)\b(?! (?:lieu|vien) ?\?)')
# "Thuốc của ba là X", "mua X cho mẹ", without "tôi" after the family word. "Con", "cháu" and "em" may be the writer, "ba ngày" is a number.
_BELONGS = re.compile(rf'(?<!\w)(?:của|cho|giùm|dùm|hộ|phần) (?P<kin>{_THEIRS}|{_ALONE}|{_BA})(?!\w)')
_PLAIN_BELONGS = re.compile(r'\b(?:cua|cho) (?P<kin>me|ba noi|ba ngoai|ong noi|ong ngoai|vo|chong|ba(?! (?:bau|de|ngay|vien|thang|tuan|lan|loai|thuoc|bua|hom|nguoi|gio|tieng|cai|nam|benh|con)\b)|bo|ong|con trai|con gai|nguoi yeu|nguoi nha)\b(?! (?:qua|lai|sung))')
_PRONOUN = re.compile(r'(?<!\w)(?:(?:anh|chị|ông|bà|cô|bác|chú|dì|cậu|em|thằng|con bé|cháu|cụ) (?:ấy|ta|í|đó|này)|ảnh|ổng|bả|cổ|ẻm)' + _DOES + '|' + _OPENS + r'(?:nó|họ)' + _DOES + r'(?! (?:thế nào|ra sao|sao|gì))')
_PLAIN_OPENING = re.compile(r'(?:^|[,.;!?] ?)(?:(?:a|con|hien|gio|roi|ma|tai|vi) )*(?P<kin>me|ba noi|ba ngoai|ong noi|ong ngoai|ong|ba|bo(?! (?:uong|dung|xai))|vo|chong|be|em gai|em trai|anh trai|chi gai|con trai|con gai|(?:me|bo|ba) (?:vo|chong))'
                            r'(?: (?:cung|dang|hay|van|moi|vua|da|chi))* (?:bi|uong|dung|xai)\b(?! (?:lieu|vien) ?\?)')
# Southern short forms of "anh ấy", "ông ấy", "bà ấy", "chị ấy": the person talked about, not a word left unread.
_THEY = frozenset({'ảnh', 'ổng', 'bả', 'chỉ', 'ẻm'})
_ACCOUNT = re.compile(r'\b(?:tai khoan|danh sach|ho so)(?: \w+)? (?:nay )?(?:la )?(?:danh |dung |lap |tao )?(?:cua|cho) (?P<kin>\w+(?: \w+)?)')


# "Tôi bị chứ không phải vợ tôi", "có lây cho con tôi không?": the person named is not the one who is ill.
_NOT_ABOUT = re.compile(r'(?:(?:không|khong|ko|đâu|dau) (?:phải|phai)(?: là| la)?(?: của| cua)?|(?:lây|lay|truyền|truyen|nhiễm|nhiem)(?: bệnh| benh)?(?: cho| sang| qua| tới| toi)?) $')


def _relative(text, accented):
    value = ' '.join(unicodedata.normalize('NFC', text).lower().split())
    value = re.sub(r'\b(?:mik|mk|mih|tui|e|vk|ck|ox|bx)\b', lambda m: {'e': 'em', 'tui': 'toi', 'vk': 'vo', 'ck': 'chong', 'ox': 'chong', 'bx': 'vo'}.get(m.group(), 'minh') if not accented else {'e': 'em', 'tui': 'tôi', 'vk': 'vợ', 'ck': 'chồng', 'ox': 'chồng', 'bx': 'vợ'}.get(m.group(), 'mình'), value)
    value = re.sub(r'(?<!\w)(con|em|cháu|chau) (?:út|ut|lớn|lon|nhỏ|nho|cả|đầu lòng|dau long|đầu|kế|thứ hai|thứ ba)(?= (?:tôi|toi|mình|minh|em|tui|nhà|nha|của|cua)(?!\w))', r'\1', value)
    if accented:
        for pattern in _RELATIVE:
            for match in pattern.finditer(value):
                if _NOT_ABOUT.search(value[:match.start()]):
                    continue
                kin = match['kin'] or match['kin2'] if 'kin2' in pattern.groupindex else match['kin']
                if re.match(r' (?:\w+ )?(?:bảo|khuyên|dặn|mách|giới thiệu|chỉ|nói|kêu)(?: (?:tôi|em|mình|là|rằng|cứ|nên|đừng|phải))* (?:uống|dùng|mua|lấy|thử|đi|thuốc)(?!\w)', value[match.end():]):
                    continue  # "Bạn tôi bảo uống …": who gives the advice, not who takes it.
                if kin == 'ba' and re.search(r'(?:\d|thứ) ?$', value[:match.start()]):
                    continue
                before = value[:match.start()].split()[-1:]
                if kin == 'bạn' and before == ['chào'] or kin == 'bác' and value[match.end():].startswith(' sĩ'):
                    continue
                return kin
        if (match := _OPENING.search(value)) and not (match['kin'] in {'bác', 'chú', 'cô', 'ông', 'bà', 'dì', 'cậu'} and _NAMED_ALOUD.search(value)) and not (match['kin'] == 'nhà mình' and ' có ' in f'{match.group()} '):
            return {'nhà em': 'người nhà', 'nhà mình': 'người nhà', 'nội': 'ông bà nội', 'ngoại': 'ông bà ngoại'}.get(match['kin'], match['kin'])
        if match := next((m for m in _INSIDE.finditer(value) if not _NOT_ABOUT.search(value[:m.start('kin')])), None):
            return {'nội': 'ông bà nội', 'ngoại': 'ông bà ngoại'}.get(match['kin'], match['kin'])
        if (match := _BELONGS.search(value)) and not _NOT_ABOUT.search(value[:match.start('kin')]):
            return {'nội': 'ông bà nội', 'ngoại': 'ông bà ngoại'}.get(match['kin'], match['kin'])
        if _PRONOUN.search(value):
            return SOMEONE
        if re.search(r'[à-ỹđ]', value):
            return None
    match = _PLAIN_RELATIVE.search(fold(value))
    if match and not _NOT_ABOUT.search(fold(value[:match.start()])) and not (match['kin'] in {'ba', 'con'} and re.search(r'\b(?:thi|van|uong|\d)$', fold(value[:match.start()]).strip())):
        return _PLAIN_KIN[match['kin']]
    if match := _PLAIN_OPENING.search(fold(value)) or _PLAIN_BELONGS.search(fold(value)):
        return _PLAIN_KIN.get(match['kin']) or _PLAIN_KIN[match['kin'].split()[0]]
    match = re.search(r'\bhoi (?:cho|gium|giup|dum|ho) (?P<kin>me|bo|vo|chong|con|be|ong|ba|chau|ban)\b', fold(value))
    return _PLAIN_KIN[match['kin']] if match else None


_KIN_ENDS = '|'.join('mẹ má bố ba cha tía ông bà vợ chồng con bé cháu em anh chị cô dì chú bác cậu mợ thím bạn trai gái rể dâu nội ngoại xã yêu nhà xóm nghiệp phòng thân họ hai tư út cả sếp cụ giáo người của thằng đứa nhỏ cu me ma bo vo chong chau chi co di chu bac cau ban noi ngoai cua'.split())
_OWN_TAKING = re.compile(rf'(?:^|(?<!\w)(?P<before>\w+)[^\w]{{1,2}})(?:tôi|mình|em|tui|toi|minh)(?: (?:cũng|thì|đang|lại|hay|vẫn|mới|vừa|còn|có|đã|phải|chỉ|được|cung|thi|dang|van|moi|vua|con|co|da|phai|chi|duoc))* (?:uống|dùng|xài|uong|dung|xai)(?: (?:thuốc|thuoc|thêm|them|cả|ca))* $'
                         r'|(?:cho|kê|ke) (?:tôi|mình|em|tui|toi|minh)(?: (?:thuốc|thuoc|vỉ|hộp|viên))? $')


def _takes_it(text, names):
    """The one medicine of the turn follows the writer's own "tôi uống": "tôi uống X giống mẹ tôi", "mẹ nhắc tôi uống X". Two medicines may be two people's."""
    value = ' '.join(unicodedata.normalize('NFC', text).lower().split())
    at = value.find(names[0].lower()) if len(names) == 1 else -1
    match = _OWN_TAKING.search(value[:at]) if at > 0 else None
    if not match or match['before'] and re.fullmatch(_KIN_ENDS, match['before']) and value[match.end('before')] == ' ':
        return False
    return not re.search(r'(?:không|chưa|đừng) $', value[:match.start()])


# -- since when, how high --------------------------------------------------------------------------------------------
_COUNT = r'(?:\d+|một|mot|hai|ba|bốn|bon|năm|nam|sáu|sau|bảy|bay|mấy|may|vài|vai|nửa|nua|cả|ca|chục|chuc)'
_SINCE = re.compile(
    rf'(?<!\w)(?<!thai )(?<!bầu )(?<!bau )(?:(?:từ|tu|được|duoc|khoảng|khoang|hơn|hon|gần|gan|suốt|suot|cũng|cung|tầm|tam|mới|moi) )*{_COUNT}(?: {_COUNT})? ?(?:hôm|hom|ngày|ngay|tuần|tuan|tháng|thang|tiếng|tieng|giờ|gio|buổi|buoi|bữa|bua)(?!\w)(?! (?:tuổi|tuoi)(?!\w))(?: (?:nay|rồi|roi|qua|liền|lien|trước|truoc))*'
    r'|(?:từ|tu|hồi|hoi|lúc|luc) (?:hôm qua|hom qua|hôm kia|hom kia|hôm trước|hom truoc|sáng|sang|trưa|trua|chiều|chieu|tối qua|toi qua|đêm qua|dem qua|tối|đêm|dem|tuần trước|tuan truoc|tháng trước|thang truoc)(?!\w)(?: (?:nay|giờ|gio|tới giờ|đến giờ|toi gio|den gio))*'
    r'|(?<!\w)(?:sáng|sang|trưa|trua|chiều|chieu|tối|toi|đêm|dem|ngày|ngay|hôm|hom) (?:nào|nao) (?:cũng|cung)(?!\w)|(?<!\w)(?:hôm qua|hom qua|sáng nay|sang nay|tối qua|toi qua|đêm qua|dem qua|chiều nay|chieu nay|trưa nay|trua nay|nãy giờ|nay gio|dạo này|dao nay|hôm nay|hom nay|lâu rồi|lau roi|từ lâu|tu lau|mới bị|moi bi|mới đây|moi day|gần đây|gan day)(?!\w)', re.I)
_SINCE_WORDS = {'ngay': 'ngày', 'tuan': 'tuần', 'thang': 'tháng', 'hom': 'hôm', 'roi': 'rồi', 'tu': 'từ', 'sang': 'sáng', 'trua': 'trưa', 'chieu': 'chiều', 'toi': 'tối', 'dem': 'đêm', 'may': 'mấy', 'ca': 'cả',
                'gio': 'giờ', 'tieng': 'tiếng', 'bua': 'bữa', 'buoi': 'buổi', 'truoc': 'trước', 'lau': 'lâu', 'dao': 'dạo', 'gan': 'gần', 'day': 'đây', 'suot': 'suốt', 'moi': 'mới', 'nua': 'nửa', 'duoc': 'được',
                'vai': 'vài', 'mot': 'một', 'bon': 'bốn', 'bay': 'bảy', 'sau': 'sáu', 'nam': 'năm', 'chuc': 'chục', 'khoang': 'khoảng', 'hon': 'hơn', 'lien': 'liền', 'hoi': 'hồi', 'bi': 'bị', 'luc': 'lúc', 'nao': 'nào', 'cung': 'cũng', 'ngay': 'ngày'}


# "Cháu nội tôi mới 5 tháng", "bé 8 tháng": how old the child is, not since when.
_AGED = re.compile(r'(?i)(?<!\w)(?:bé|be|con|cháu|chau|em bé|nội|noi|ngoại|ngoai|trai|gái|gai)(?: (?:nhà|nha))?(?: (?:tôi|toi|em|mình|minh|tui|này|nay))?(?: (?:được|duoc|đã|da|tầm|khoảng))*\s*$')


def without_time(text):
    return ' '.join(_SINCE.sub(' ', text).split())


def _accent_since(words):
    """The time given without accents is said back with them; the words themselves come from a closed list."""
    words = re.sub(r'(nào cũng|nao cung)$', r'\1 vậy', words)
    words = re.sub(r'\btoi gio$', 'tới giờ', words)
    return words if not words.isascii() and 'nao cung' not in words else ' '.join(_SINCE_WORDS.get(w, w) for w in words.split())


_DEGREES = re.compile(r'(?<![\d.,])(3[5-9]|4[0-2])(?:[.,](\d))?\s*(?:độ|do|°|oc)(?!\w)', re.I)
_NO_MEDICINE = re.compile(r'\b(?:(?:chua|khong|ko)(?: he| co| dang)* (?:uong|dung|xai)(?: (?:thuoc|gi|thuoc gi|thuoc nao|gi ca|gi het|cai gi|vien nao))+|chua uong|khong uong|khong dung thuoc|khong co thuoc|khong thuoc)\b')

# -- what is asked ---------------------------------------------------------------------------------------------------
_ASK = [
    (SEE_DOCTOR, re.compile(r'\b(?:(?:co|lieu co|bay gio co|gio co)? ?(?:can|nen|phai|can phai)(?: \w+){0,2} (?:di )?(?:kham|vien|benh vien|gap bac si|bac si|cap cuu|nhap vien|chup (?:phim|x ?quang|ct|mri)|sieu am|xet nghiem|noi soi)(?: \w+){0,3}'
                            r'|(?:khi|luc|chung|bao) (?:nao|gio)(?: \w+){0,5} (?:di )?(?:kham|vien|benh vien|gap bac si|bac si)|di kham(?: \w+)? (?:khong|chua)|kham (?:ngay|lien|gap)? ?khong)')),
    (CAUSE, re.compile(r'\b(?:tai sao|vi sao|sao (?:(?:toi|minh|em|tui|me|bo|con|be|\w+ toi) )?(?:cu |hay |lai |bi |tu nhien )+(?!hoi)|do dau|nguyen nhan|(?<!tri )(?<!chua )(?<!ngua )(?<!cho )benh gi|(?:co phai|phai chang|hay) (?:la )?(?:do|tai|vi)|la do (?:gi|dau)|do (?:gi|cai gi|thuoc))\b')),
    (WHAT_TO_DO, re.compile(r'\b(?:(?:phai|nen|can|can phai|biet|thi)? ?(?:lam (?:gi|sao|the nao)|xu ly (?:sao|the nao|ra sao)|cham soc (?:sao|the nao|ra sao|nhu the nao))|tinh sao|gio (?:lam )?sao|gio (?:thi )?phai sao|^gi (?:bay )?gio$|lam sao (?:de |cho )?(?:het|do|bot|khoi)'
                            r'|(?:cach|meo)(?: nao| gi)?(?: de| cho)? ?(?:giam|het|do|bot|khoi|tri|chua)|co (?:cach|meo) (?:nao|gi))\b')),
    (SERIOUS, re.compile(r'\b(?:co sao (?:khong|ko)|(?:co )?(?:nen|can|phai|dang) lo(?: lang)?(?: \w+)? (?:khong|ko)|sao khong|(?:co )?(?:nguy hiem|nghiem trong|dang lo|dang ngai|nang|on|binh thuong)(?: \w+)? (?:khong|ko)|co bi gi khong|co van de gi)\b')),
]
_QUESTION = re.compile(r'\?|\b(?:an|kieng|tranh|uong nuoc|nen|can) (?:\w+ )?(?:gi(?! (?:cung|ca|het|dau)\b)|khong)\b|\bbao lau (?:thi )?(?:het|khoi|do)\b|\b(?:khong|ko|chua|gi|sao|the nao|nao|bao lau|may|bao nhieu)[ .!]*(?:vay|the|a|nhi|ha|ban|bac si|em|chi|anh|nhe)?[ .!]*$')
_FILLER = _FOLLOW_UP | frozenset('''kham vien si gap lien ngay cap cuu chua hon roi thi ma nen can phai vay the gio luc nay day a oi troi voi luon may sao gi do co lam sao de het bot khoi giam cach meo
xu ly nang nhe nguy hiem nghiem trong dang lo ngai on binh thuong van de bi thay cam nhieu qua lam ghe hoai suot nguoi trong minh toi em
trieu chung tinh trang cham soc nha tai o benh vien lai cu tu nhien hom qua nua va kem theo la khong nao tin an uong kieng tam goi nghi ngoi lay truyen bao lau moi tap the duc di hoc lam viec ra ngoai
song nuoc am sua chao trai cay do lanh cay ad shop tinh do thuc pham ho toa neu ma thoi dau ta zi di zay vay ui oi troi he hen nghen luon bay gio mai mot ne nek a'''.split())

# -- general conversation --------------------------------------------------------------------------------------------
_END = r'(?:\s+(?:a|ah|ak|nhe|nha|nhi|ha|vay|the|ban|ban oi|em|anh|chi|tieu bach|bot|nho|hen|nghe|roi|qua|lam|day|do|khong|ko|luon|di|cho|minh|toi))*'
_CHAT = [
    (GREETING, rf'(?:e|ê|nay|oi|da|vang)?\s*(?:xin chao|chao|hello|hi|hey|alo|hallo|helo)(?: (?:buoi (?:sang|trua|chieu|toi)|bac si|ad|shop|moi nguoi|ca nha))?{_END}'),
    (IDENTITY, rf'(?:ban|em|bot|may|tieu bach)(?: \w+)? (?:ten (?:la )?gi|la ai|la gi|la nguoi(?: that)?(?: hay (?:la )?(?:may|robot|bot|ai))?|la (?:robot|bot|may|ai)|phai (?:la )?nguoi)(?: khong)?{_END}|ten (?:ban|em) (?:la )?gi{_END}'),
    (NOT_A_DOCTOR, rf'(?:ban|em|bot|tieu bach)? ?(?:co phai|phai|co|la)(?: la)? (?:bac si|duoc si)(?: that)?(?: khong| ha| a)?{_END}'),
    (HOW_ARE_YOU, rf'(?:ban|em|bot|tieu bach) (?:khoe|co khoe|an com|dang lam gi|the nao)(?: chua| khong)?{_END}'),
    (BYE, rf'(?:(?:thoi|a|ok|da) )?(?:tam biet|bye|bai|bye bye|bai bai|pp|hen gap lai|chao tam biet|thoi (?:toi|minh|em) di day|ngu ngon|chuc ngu ngon){_END}'),
    (OKAY, r'(?:(?:ok|oke|okie|okay|okela|u|uh|uhm|um|vang|da|duoc roi|duoc|hieu roi|biet roi|the a|vay a|a the a|ra vay|hay qua|tot qua|tuyet|haha|hihi|hehe|kk|kkk|uh huh|ro roi|minh hieu roi|toi hieu roi|toi biet roi|minh biet roi|a|roi)[ ,.!]*)+(?:a|nha|nhe|ban)?|(?:(?:ok|oke|vang|da|thoi|u|uh|duoc) )*(?:de )?(?:khi|luc) (?:nao|khac)(?: \w+){0,3} (?:minh|toi|em)?(?: se)? ?(?:nhan|hoi|quay lai|ghe)(?: \w+){0,2}'),
    (WORRY, rf'(?:(?:toi|minh|em|t) )?(?:(?:dang|thay|cung|cu|hoi) )*(?:lo|lo lang|lo qua|so|so qua|hoang|roi qua|roi)(?: (?:qua|lam|ghe|that|thiet|su|vi|ve|ket qua|cai|nay|do|so|lang|hai))*{_END}'),
]
_CHAT.append((SAD, rf'(?:(?:toi|minh|em|t|hom nay|dao nay) )*(?:(?:dang|thay|cung|cu|hoi) )*(?:buon|chan|chan nan|co don|nan|muon khoc)(?: (?:qua|lam|ghe|that|thiet|su|doi))*{_END}'))
_CHAT.append((LOST, rf'(?:(?:toi|minh|em|t|la sao|noi gi) )*(?:(?:chua|khong|chang) (?:hieu|ro)(?: (?:gi|lam|y|cho nay|cau nay|ban noi gi|ca|het))*|kho hieu|noi (?:ro|don gian|de hieu)(?: \w+)? (?:hon|di|lai)(?: (?:duoc khong|di|giup))*|(?:ban|bot) noi (?:gi|ro hon|de hieu hon)(?: (?:duoc khong|vay|the))*){_END}'))
_CHAT = [(kind, re.compile(pattern)) for kind, pattern in _CHAT]
_GREETED = re.compile(r'(?:e |oi |da )?(?:xin chao|chao|hello|hi|alo)(?: (?:ban|bot|em|ad|tieu bach|bac si))? (?=\w)')
_WORRY_FIRST = [(kind, pattern) for kind, pattern in _CHAT if kind == WORRY]
_YES = re.compile(r'(?:(?:da|vang|u|uh)[, ]+)?(?:co|co chu|co a|co dang (?:uong|dung)|dang (?:uong|dung)|co uong)(?: (?:a|nhe|ban|day))*')
_NO = re.compile(r'(?:(?:da|vang|a|u)[, ]+)?(?:khong|ko|k|chua|khong co|khong a|khong he|chua co|khong co gi|khong gi ca)(?: (?:a|nhe|ban|dau|ca|het))*')
_FEELS_BETTER = re.compile(rf'(?:(?:a|ah|ma|quen|may qua|ok|thoi|toi|minh|em|gio|nay|hom nay|cung|thay|da|dang|thi|duoc|me|bo|be|con|chau) )*(?:(?:do|bot|khoe|khoi|het|on)(?: (?:hon|nhieu|roi|lai|chut|mot|it|benh|han|dan|ti|xiu))+){_END}(?: cam on(?: (?:ban|bot|em|anh|chi|nhieu|nhe|nha|a))*)?')
_NOT_BETTER = re.compile(rf'(?:(?:toi|minh|em|gio|nay|hom nay|cung|thay|van|uong thuoc|uong roi|ma|roi|me|bo|be|con|chau|no) )*(?:van (?:chua|khong|con|nhu cu|the|vay|dau|bi)|(?:khong|chua) (?:do|bot|het|khoi|giam|thay do))(?: (?:do|bot|het|khoi|hon|gi|chut nao|dau|giam|bi|dau|nhu cu|the|vay|a|ban|ca|roi|y))*')


@dataclass(frozen=True)
class HealthTurn:
    text: str
    symptoms: tuple[Symptom, ...] = ()       # stated as present
    named: tuple[Symptom, ...] = ()          # written, but not said to be present ("khi ho cần đi khám?")
    gone: tuple[Symptom, ...] = ()
    absent: tuple[Symptom, ...] = ()
    said: tuple[tuple[str, str], ...] = ()   # (symptom key, words for it with the temperature the user gave)
    subject: str | None = None               # SELF, a relative as the user calls them, or None when not said
    account: str | None = None               # "tài khoản này là của mẹ tôi"
    since: str | None = None
    after_medicine: bool = False             # the user links the symptom to taking a medicine
    asks: str | None = None
    question: bool = False
    chat: str | None = None
    no_medicine: bool = False
    other: Symptom | None = None             # "tôi bị …" in words this vocabulary does not have; used only when no other route answers
    yes: bool = False
    no: bool = False
    better: bool = False
    not_better: bool = False
    back: bool = False                       # "quay lại chuyện hồi nãy"
    rest: tuple[str, ...] = field(default=())  # words that are neither a symptom, nor what is asked, nor small words


# "Tôi bị rụng tóc": what follows is taken as said, without a document about it. Not a mistake, an allergy or a medicine.
_COMPLAINT = re.compile(r'(?:^|[,.;!] ?)(?:(?:dạ|da|ủa|chào \w+|hi|alo|ad ơi|bác sĩ ơi) )*(?:(?:tôi|toi|mình|minh|em|tui|cháu|con|mẹ|bố|ba|má|vợ|chồng|bà|ông|bé|anh|chị)(?: (?:tôi|toi|em|mình|minh|nội|ngoại))? )?'
                        r'(?:(?:dạo này|hôm nay|mấy nay|cũng|đang|hay|lại|tự nhiên|vừa|mới|cứ|dao nay|hom nay|cung|dang|lai|vua|moi|cu) )*(?:bị|cảm thấy|bi) (?P<what>[^,.;?!]{2,40})', re.I)
_NO_COMPLAINT = re.compile(r'\b(?:nham|loi|quen|di ung|lua|thieu|thuoc|vien|tuong tac|sai|het|ke don|bo sot|ket qua|danh sach|gi|sao|nao|khong|tu choi|mat (?:dien|do|the|tien|giay)|app|chan doan|phat|bat|tre|ket|muon|dung|uong|benh)\b')


def _complaint(text):
    match = _COMPLAINT.search(' '.join(text.split()))
    if not match:
        return None
    what = re.sub(r'(?i)(?: (?:quá|lắm|ghê|nữa|rồi|ạ|nha|nhé|luôn|hoài|suốt|vậy|thế|trời|qua|lam|roi|hoai|nua|nhiều|nhieu))+$', '', _SINCE.sub('', match['what']).strip()).strip()
    if all(w in _FILLER for w in fold(what).lower().split()):
        return None  # "Mới bị sáng nay thôi": when, not what.
    return None if not 1 <= len(what.split()) <= 5 or _NO_COMPLAINT.search(fold(what).lower()) else Symptom(f'other:{fold(what).lower()}', what)


_TAKING = r'(?:uong|dung|xai|tiem|chich|boi|nho|ngam|dat|doi (?:qua|sang)|chuyen (?:qua|sang)|doi thuoc)'
_AFTER_TAKING = re.compile(rf'\b(?:tu (?:khi|luc|hom|ngay|hoi|dot|bua)|sau khi|sau|moi khi|cu) (?:\w+ ){{0,2}}{_TAKING}\b|\b{_TAKING}\b(?! (?:duoc|dc) (?:khong|ko)).{{0,70}}?\b(?:vo (?:cai|la|thi|bi|thay|xong)|xong|vao|thi|thay|la bi|roi bi|lam|khien|nen bi|bi)\b')
_DRINKS = re.compile(r'\b(?:uong|dung) (?:\w+ ){0,2}?(?:nuoc|ca phe|cafe|coffee|tra|ruou|bia|sua|sinh to|cocktail|soda|coca|pepsi)\b')


def about_food(text):
    """"Uống nước đá được không?": a drink or food, not a medicine."""
    value = ' '.join(w.plain for w in words(text))
    return bool(_DRINKS.search(value) or re.search(r'\ban\b(?! than\b)', value)) and not re.search(r'\b(?:thuoc|vien|toa)\b', value)


_STILL = re.compile(r'\b(?:van|chua (?:do|het|khoi|bot)|khong (?:do|het|khoi|bot|giam|an thua)|ma van|chang do)\b')


_BACK = re.compile(r'\b(?:quay lai|tro lai|noi tiep|tiep tuc|ve)(?: (?:chuyen|vu|cai|van de|viec|cau hoi|benh|trieu chung))+(?: (?:hoi|luc|ban|khi|nay|truoc|cu|cua|toi|minh|em|do|dau tien))*\b|\bnhu (?:hoi|luc|ban) nay (?:noi|ke)\b')


def _in_name(text, words, hit, names):
    first, last = words[hit[0]], words[hit[1] - 1]
    for name in names:
        at = text.lower().find(name.lower())
        while at >= 0:
            end = at + len(name)
            if at <= first.start and last.end <= end:
                return True
            if text[end:first.start].isspace() and end <= first.start and (first.raw[:1].isupper() or hit[2].key == 'cold'):
                return True
            at = text.lower().find(name.lower(), end)
    return False


@lru_cache(maxsize=4096)
def read(text, names=()):
    """``names``: the medicines written in the turn. "Panadol Cảm Cúm" is a product, not a cold."""
    text = unicodedata.normalize('NFC', text)
    accented, words = _accented(text), _words(text)
    plain = ' '.join(fold(text).lower().split())
    spans = [(*hit, _status(words, hit, accented, '?' in text or bool(re.search(r'(?i)(?:không|khong|ko|k|hông|hong)\W*$', text)))) for hit in _spans(words, accented) if not _in_name(text, words, hit, names)]
    pick = lambda status: tuple({s.key: s for _, _, s, state in spans if state == status}.values())
    stated = pick('stated')
    folded = ' '.join(w.plain for w in words)  # With shorthand written out: "phải lm j" is "phai lam gi".
    asks = next((kind for kind, pattern in _ASK if pattern.search(plain) or pattern.search(folded)), None)
    no_medicine = bool(_NO_MEDICINE.search(folded))
    question = bool('?' in text or (_QUESTION.search(plain) or _QUESTION.search(folded)) and not no_medicine)
    link = None
    if stated:
        first = min(i for i, _, _, state in spans if state == 'stated')
        before = ' '.join(w.plain for w in words[:first])
        link = _AFTER_TAKING.search(before + (' bi' if words[first - 1:first] and words[first - 1].plain == 'bi' else ''))
        if link and re.fullmatch(rf'(?:.*\b)?{_TAKING}\b.*\bbi', link.group()) and not re.search(r'\b(?:xong|vao|thi|thay|roi bi|la bi|nen bi|sau khi|tu khi|tu luc|lam|khien)\b', link.group()):
            link = None  # "Đang uống X và bị ho" says nothing about the order.
        after = ' '.join(w.plain for w in words[first:])
        link = link or re.search(rf'\b(?:sau khi|tu khi|tu luc|tu hom|khi vua|sau) (?:\w+ )?{_TAKING}\b', after)
    if link and not names and _DRINKS.search(folded) and not re.search(r'\b(?:thuoc|vien|toa)\b', folded):
        link = None  # "Uống cà phê xong tim đập nhanh" is not about a medicine.
    fever = _DEGREES.search(text)
    said = tuple((s.key, f'{s.name} {fever.group(1)}{"," + fever.group(2) if fever.group(2) else ""} độ' if s.key == 'fever' and fever else s.said or s.name) for s in stated)
    times = [m for m in _SINCE.finditer(text) if not (_AGED.search(text[:m.start()]) and re.search(r'(?i)(?:tháng|thang|tuần|tuan|ngày|ngay)$', m.group().strip()))]
    since = next((m for m in times if fold(m.group()).lower().strip() not in {'moi bi', 'moi day'}), times[0] if times else None)
    whole = re.sub(r'[^\w\s]', ' ', folded)
    whole = ' '.join(whole.split())
    chat = None if spans else next((kind for kind, pattern in _CHAT if pattern.fullmatch(whole)), None)
    if chat is None and not spans and (greeted := _GREETED.match(whole)):  # "Chào bạn, bạn có phải bác sĩ không?"
        chat = next((kind for kind, pattern in _CHAT if kind != OKAY and pattern.fullmatch(whole[greeted.end():])), None)
    if chat is None and not spans and not names and not question and re.search(r'[,.!;]', text):
        first, _, told = re.sub(r'[,.!;]+', ',', text).partition(',')  # "Mình lo quá, mẹ mình sắp mổ": the worry is heard, whatever it is about.
        if told.strip() and re.fullmatch(dict(_WORRY_FIRST)[WORRY], ' '.join(fold(first).lower().split())):
            chat = WORRY
    if chat == WORRY and accented and not re.search(r'(?<!\w)(?:lo|sợ|hoang|rối)(?!\w)', text.lower()) or chat == SAD and accented and not re.search(r'(?<!\w)(?:buồn|chán|cô đơn|nản|khóc)(?!\w)', text.lower()):
        chat = None
    if chat:
        asks = None  # "Bạn có phải bác sĩ không?" is not "có phải gặp bác sĩ không?".
    used = {n for i, end, _, _ in spans for n in range(i, end)}
    asked = next((pattern.search(plain) or pattern.search(folded) for kind, pattern in _ASK if kind == asks), None) if asks else None
    known = set(asked.group().split()) if asked else set()
    if back := _BACK.search(folded):
        known |= set(back.group().split()) | {'dau'}
    rest = tuple(w.plain for n, w in enumerate(words) if n not in used and w.raw.lower() not in _THEY and w.plain not in _FILLER and w.plain not in known and not w.plain.isdigit())
    relative = None if _takes_it(text, names) else _relative(text, accented)
    if relative:
        rest = tuple(w for w in rest if w not in fold(relative).lower().split())
    account = _ACCOUNT.search(plain)
    if account:
        owner = re.sub(r'\b(?:toi|minh|em)\b.*', '', account['kin']).strip()
        account = _PLAIN_KIN.get(owner) or _PLAIN_KIN.get(owner.split()[0] if owner else '')
    lowered = ' '.join(text.lower().split())
    own = _SELF.search(lowered) or not relative and _takes_it(text, names)
    subject = relative or (SELF if own else None)
    return HealthTurn(
        text=text, symptoms=stated, named=pick('named'), gone=pick('gone'), absent=pick('absent'), said=said, subject=subject,
        account=account or None, since=_accent_since(since.group().strip().lower()) if since else None, after_medicine=bool(link) and not _STILL.search(plain), asks=asks,
        question=question or asks is not None, chat=chat, no_medicine=no_medicine, yes=bool(_YES.fullmatch(whole)),
        no=bool(_NO.fullmatch(whole)), better=bool(_FEELS_BETTER.fullmatch(whole)) and not re.search(r'\bdo dau\b', whole),
        not_better=bool(_NOT_BETTER.fullmatch(whole)), back=bool(_BACK.search(folded)), rest=rest, other=None if spans else _complaint(text))


# -- the conversation so far -----------------------------------------------------------------------------------------
SYMPTOM, MEDICINE, CHECK = 'SYMPTOM', 'MEDICINE', 'CHECK'


@dataclass
class Memory:
    subject: str | None = None              # a relative; None while the user speaks of themselves
    account: str | None = None              # whose list this account keeps, when the user said it is not their own
    topic: str | None = None                # what was talked about last
    since: dict = field(default_factory=dict)       # owner -> since when
    symptoms: dict = field(default_factory=dict)    # owner -> {symptom key: (Symptom, words)}
    medicines: list = field(default_factory=list)   # [(names of one message, the message)] oldest first
    taken: dict = field(default_factory=dict)       # owner -> names said to be taken
    no_medicine: set = field(default_factory=set)   # owners said to take nothing
    after: bool = False                      # the last symptom was said to follow a medicine
    groups: dict = field(default_factory=dict)      # owner -> caution groups of the safety gate (child, pregnancy …)

    def of(self, owner):
        return list(self.symptoms.get(owner, {}).values())

    def owner(self, turn):
        """Whose symptoms or medicines this turn is about: a relative stays the subject until the user says otherwise."""
        if turn.subject == SELF:
            return None
        if turn.subject == SOMEONE and self.subject is not None:
            return self.subject  # "Nó uống X rồi" after "con tôi bị sốt": the child.
        return turn.subject or self.subject

    def add(self, turn, names=(), taken=False):
        before, owner = self.subject, self.owner(turn)
        self.subject = owner
        if owner != before and turn.symptoms and corrects(turn.text):  # "Nhầm, bố tôi mới bị ho": not the person named before.
            for symptom in turn.symptoms:
                self.symptoms.get(before, {}).pop(symptom.key, None)
        if owner != before and not turn.symptoms and reassigns(turn.text) and self.symptoms.get(before):
            self.symptoms[owner] = {**self.symptoms.pop(before), **self.symptoms.get(owner, {})}  # "Tôi bị chứ không phải vợ tôi".
            if before in self.since:
                self.since[owner] = self.since.pop(before)
        self.account = turn.account or self.account
        known = self.symptoms.setdefault(owner, {})
        if turn.symptoms and corrects(turn.text):
            known.clear()  # "Không, ý tôi là đau bụng" takes the place of what was said before.
        for symptom, (_, words) in zip(turn.symptoms, turn.said):
            known.pop(symptom.key, None)
            known[symptom.key] = (symptom, words)
        for symptom in (*turn.gone, *turn.absent):
            for key in [k for k, (s, _) in known.items() if k == symptom.key or fold(s.name).startswith(fold(symptom.name) + ' ')]:
                known.pop(key)  # "Hết ngứa rồi" after "ngứa tay".
        if turn.better:
            known.clear()
        if turn.since and (turn.symptoms or known):
            self.since[owner] = turn.since
        if turn.symptoms:
            self.after = turn.after_medicine
        if turn.symptoms or turn.named and turn.asks:
            self.topic = SYMPTOM
            for symptom in turn.named if turn.asks else ():
                known.setdefault(symptom.key, (symptom, symptom.name))
        if names:
            self.medicines.append((tuple(names), turn.text))
            if not turn.symptoms and (self.topic != SYMPTOM or turn.question):
                self.topic = MEDICINE  # Naming a medicine after a symptom, as asked, does not leave the symptom.
            if taken:
                self.taken.setdefault(owner, [])
                self.taken[owner] += [n for n in names if n not in self.taken[owner]]
        if turn.no_medicine:
            self.no_medicine.add(owner)


_PEOPLE = re.compile(r'[.;!?\n]+\s*|,\s*(?=(?:còn|con|thì|mẹ|má|bố|ba|cha|vợ|chồng|bé|bà|ông|tôi|mình|em|anh|chị)\s)|'
                     + ''.join(f'(?<!{kin})' for kin in 'mẹ má bố ba cha vợ bà ông chồng con em anh chị trai gái nội ngoại bạn nhà cháu bé dì cô chú bác của yêu'.split())
                     + r'\s+(?=(?:tôi|mình|em)\s+(?:cũng|thì)\s)|\s+(?=còn\s+(?:mẹ|má|bố|ba|cha|vợ|chồng|bé|bà|ông|tôi|mình|em|anh|chị|con)\s)', re.I)


_TOGETHER = re.compile(r'(?i)(?<!\w)(?:tôi|mình|em|tui|toi|minh) (?:với|và|cùng|voi|va|cung) (?:\w+ ){1,3}?(?:đều|cùng|cũng|deu|cung) (?:\w+ )?(?:bị|bi|ho|sốt|sot|đau|dau|mệt|met)(?!\w)|(?<!\w)cả (?:tôi|mình) (?:lẫn|và|với) ')


def pieces(text):
    """The turn cut where it may start to speak of another person."""
    return [p.strip() for p in _PEOPLE.split(text) if p.strip()]


def parts(text, names=()):
    """The turn, or its sentences apart when they speak of the symptoms of different people."""
    found, last = [], None
    if together := _TOGETHER.search(unicodedata.normalize('NFC', text)):  # "Tôi với vợ tôi đều bị ho"
        turn = read(text, names)
        if turn.symptoms and turn.subject not in {None, SELF}:
            return [replace(turn, subject=SELF), turn]
    for piece in filter(str.strip, _PEOPLE.split(text)):
        turn = read(piece, names)
        last = turn.subject or last
        if turn.symptoms:
            found.append(replace(turn, subject=last))
    return found if len({t.subject for t in found}) > 1 and all(t.subject for t in found) else []


def _named_taker(piece, names):
    """"Còn tôi Concor 5mg", "ba Norvasc": a person and the medicine, without a verb. Read only beside another person's medicine."""
    at = min((piece.lower().find(n.lower()) for n in names if n.lower() in piece.lower()), default=-1)
    before = re.sub(r'^(?:còn|con|và|va|rồi|roi) | (?:thì|thi|là|la)$', '', ' '.join(piece[:max(at, 0)].lower().split()))
    return SELF if before in {'tôi', 'mình', 'em', 'tui', 'toi', 'minh', 'của tôi', 'của mình', 'của em'} else _relative(before + ' uống', True) if before else None


def takers(text, names):
    """[(person, piece of the text)] when one message gives the medicines of different people: "chồng mình uống A, còn mình uống B"."""
    found, value = [], unicodedata.normalize('NFC', text)
    each = len(re.findall(r'(?i)(?<!\w)(?:của|cua)(?!\w)', value)) > 1  # "X của ba, Y của mẹ".
    for piece in filter(str.strip, re.split(r'(?i)[.;,\n]\s+|\s+(?:và|va|còn|con)\s+', value) if each else _PEOPLE.split(text)):
        turn = read(piece, names)
        subject = SELF if each and re.search(r'(?i)(?<!\w)(?:của|cua) (?:tôi|mình|em|tui|toi|minh)\W*$', piece) else turn.subject or _named_taker(piece, names)
        if subject and any(name.lower() in piece.lower() for name in names):
            found.append((subject, piece.strip()))
    return found if len({subject for subject, _ in found}) > 1 else []


def only_taker(text, names):
    """The one person who takes the medicines of a message that also speaks of somebody else: "Ba tôi uống X, còn tôi không uống gì"."""
    pieces = [(read(p, names).subject, any(n.lower() in p.lower() for n in names)) for p in filter(str.strip, _PEOPLE.split(text))]
    takers_ = {subject for subject, named in pieces if named}
    return takers_.pop() if len(takers_) == 1 and len({s for s, _ in pieces if s}) > 1 else None


_THEN = re.compile(r'(?i)\s(?:thì|thi|là|la|xong|rồi|roi|mà|ma)\s+|,\s*')


def told_after(text, names):
    """What a message says after the medicine it names ("uống X mấy hôm thì …"), or ``None``: a complaint may be hidden there."""
    at = max((text.lower().find(n.lower()) + len(n) for n in names if n.lower() in text.lower()), default=-1)
    link = _THEN.search(text, at) if at >= 0 and re.search(rf'\b{_TAKING}\b', fold(text[:at]).lower()) else None
    since = at >= 0 and re.search(rf'\b(?:tu (?:khi|luc|hom|ngay|hoi|dot|bua)|ke tu khi|sau khi) (?:\w+ ){{0,2}}{_TAKING}\b', fold(text[:at]).lower())  # "Từ lúc uống X tôi thấy …"
    rest = text[link.end():].strip(' .!') if link else re.sub(r'^ ?\d+(?:[.,]\d+)? ?(?:mg|mcg|g|ml)\b', '', text[at:]).strip(' .!') if since else ''
    return rest if 2 <= len(rest.split()) <= 14 else None


_RECALL = re.compile(r'\b(?:toi|minh|em|tui) (?:co |vua |da |moi )?(?:ke|noi|bao|hoi)(?: (?:ban|voi ban|la|minh|toi|em|bi|benh|ve|cai|nhung|thuoc|trieu chung))* gi\b(?! (?:cung|dau)\b)|\bban (?:con )?nho (?:toi|minh|em)(?: \w+){0,4} (?:gi|khong)\b')


def asks_recall(text):
    """"Nãy tôi kể bị gì ấy nhỉ?": about what was said, not about health."""
    value = ' '.join(w.plain for w in words(text))
    return bool(_RECALL.search(value)) and bool(re.search(r'\b(?:nay|hoi|luc|truoc|nho|nhi|vua|roi)\b', value))


_NOT_THEM = re.compile(rf'\b(?:khong phai|dau phai)(?: la)?(?: cua)? (?:me|ma|bo|ba|cha|ong|vo|chong|con|be|chau|ban|anh|chi)\b')


_REASSIGNS = re.compile(r'\bchu (?:khong phai|dau phai|khong co)\b|\b(?:khong phai|dau phai)(?: la)? (?:toi|minh|em|me|bo|ba|vo|chong|con|be|ong)\b.*\b(?:ma|la|co)\b'
                        r'|\by (?:toi|minh|em)(?: noi)? la (?:toi|minh|em|me|bo|ba|vo|chong|con|be|ong|chi|anh|co|chu|bac|di|cau)\b|^(?:(?:a|u|nham|la) ?,? )*(?:toi|minh|em|me|bo|ba|vo|chong|con|be|ong|chi|anh|co|chu|bac)(?: \w+){0,2} ?,? (?:chu )?khong phai (?:la )?(?:toi|minh|em|me|bo|ba|vo|chong|con|be|ong|chi|anh|co|chu|bac)\b')


def reassigns(text):
    """"Tôi bị chứ không phải vợ tôi", "không phải tôi, mẹ tôi bị cơ": the complaint belongs to another person than was understood."""
    value = fold(text).lower()
    return bool(_REASSIGNS.search(value) or re.search(r'\bmoi dung\b', value) or corrects(text) and re.search(r'\bbi\b', value)) and not re.search(r'\b(?:uong|dung|thuoc)\b', value)


def takes_it_themselves(turn):
    """"Tôi uống chứ không phải mẹ": the medicine just named is the user's own."""
    return turn.subject == SELF and bool(_NOT_THEM.search(fold(turn.text).lower()))


def with_other(turn):
    """The turn with the complaint it states in other words read as a symptom."""
    return replace(turn, symptoms=(turn.other,), said=((turn.other.key, turn.other.name),)) if turn.other and not turn.symptoms else turn


def the_question(text):
    """"Thôi nói tiếp chuyện táo bón đi, nên ăn gì?" -> "nên ăn gì?": the documents are asked the question alone."""
    pieces = [p.strip() for p in re.split(r'(?<=[,.!?;])\s+', text) if p.strip()]
    return next((p for p in reversed(pieces) if read(p).question), text) if len(pieces) > 1 else text


def about_symptom_only(turn):
    """The question has no subject besides the symptom: "có cần đi khám ngay không?", "ho thì nên làm gì?"."""
    return not turn.rest


# -- "thuốc lúc nãy", "thuốc kia" ------------------------------------------------------------------------------------
EARLIER, OTHER, FIRST = 'EARLIER', 'OTHER', 'FIRST'
_POINTERS = [
    (FIRST, re.compile(r'\b(?:cai |loai |vien )?(?:thuoc|loai|cai) (?:dau tien|dau|luc dau|hoi dau|ban dau)\b')),
    (EARLIER, re.compile(r'\b(?:cai |loai |vien )?(?:thuoc|loai|cai|vien)(?: \w+){0,2} (?:luc nay|hoi nay|ban nay|khi nay|nay gio|vua nay|vua roi|luc truoc|truoc do|truoc|hoi truoc|noi tren|o tren|da hoi|moi hoi|(?:toi |minh |em )?(?:vua|moi|da) (?:hoi|noi|nhac|ke|tra|nhan))\b')),
    (OTHER, re.compile(r'\b(?:cai |loai |vien )?(?:thuoc|loai|cai|vien) (?:kia|con lai|khac kia)\b')),
]
_REJECTS = re.compile(r'\b(?:khong phai|y (?:toi|minh|em) (?:la|noi|hoi)|(?:toi|minh|em) (?:hoi|noi|muon hoi)(?: ve)?|nham)\b')
_CHANGES_LIST = re.compile(r'\b(?:xoa|them|sua|bo(?! (?:toi|minh|em|tui|chau|me)\b)|ghi|luu|ngung|xac nhan|kiem tra|khong (?:uong|dung)|chuyen|doi)\b')


@dataclass(frozen=True)
class Pointer:
    kind: str
    start: int
    end: int
    corrects: bool      # "Không phải thuốc đó, ý tôi là thuốc kia": the previous question is asked again about it


def pointer(text):
    """Where the turn points back to a medicine of the conversation, or ``None``. Changes of the list are never read here."""
    text = unicodedata.normalize('NFC', text)
    value = ''.join(fold(c).lower()[:1] or ' ' for c in text)
    # "Lúc này" (now) and "lúc nãy" (a while ago) differ only by the accent; without accents "luc nay" after a medicine is the earlier one.
    if _CHANGES_LIST.search(value) or re.search(r'(?i)(?<!\w)(?:thuốc|loại|cái) (?:lúc này|trước (?:khi|bữa|ăn))', text):
        return None
    for kind, pattern in _POINTERS:
        found = list(pattern.finditer(value))
        if found:
            last = found[-1]
            return Pointer(kind, last.start(), last.end(), bool(_REJECTS.search(value)))
    return None


_AGE = re.compile(r'(?:(?:dạ|vâng|à|ờ|thì|năm nay)[ ,]+)*(?:(?:nó|bé|cháu|con|em bé|ông|bà|cụ|bố|ba|mẹ|má|anh|chị|vợ|chồng|em|tôi|mình|bác|cô|chú|dì|ổng|bả)(?: (?:ấy|tôi|em|mình|nhà|nội|ngoại|cháu|con))*[ ,]+)?'
                  r'(?:(?:năm nay|mới|được|đã|gần|hơn|khoảng|tầm|ngoài)[ ]+)*(\d{1,3}) (tuổi|tháng tuổi|tháng)(?: rưỡi)?(?: (?:rồi|ạ|nha|nhé|thôi|bạn|á))*', re.I)


def only_age(text):
    """("4 tuổi", True for a child) when the whole turn says how old somebody is ("nó 4 tuổi ạ"), else ``None``."""
    found = _AGE.fullmatch(' '.join(unicodedata.normalize('NFC', text).split()).strip(' .!'))
    if not found or found[2].lower() == 'tháng' and not re.match(r'(?i)(?:dạ[ ,]+)?(?:nó|bé|cháu|con|em bé)\b', text.strip()):
        return None  # "3 tháng" alone is how long, not how old.
    return f'{found[1]} {found[2].lower()}', found[2].lower() != 'tuổi' or int(found[1]) < 16


def corrects(text):
    """"Không phải thuốc đó, ý tôi là Coversyl": the turn replaces the medicine of the previous question."""
    value = fold(text).lower()
    return bool(re.search(r'^\W*(?:(?:a|ah|o|oi|da|khong|ko|xin loi|nham(?: roi)?)[ ,]+)*(?:khong phai|y (?:toi|minh|em)(?: la| noi| hoi| khong phai| dau phai)|(?:(?:toi|minh|em) )?(?:(?:viet|go|noi|ghi|bam|danh)(?: may)? )?(?:nham|lon|sai)\b)|\bchu (?:khong phai|dau phai|khong co)\b', value)) and not _CHANGES_LIST.search(value)



