"""G9.4: what a turn says about a medication safety check. Pure text rules: no I/O, no model, no clinical judgement.

Only closed wordings are read. Every word of a turn must be known, otherwise ``None`` is returned and the turn goes on to
the existing routes and the model. The result of a check is never decided here, and nothing is changed: a change of the
list is only described, then shown to the user, who must confirm it.
"""
from dataclasses import dataclass
import re
import unicodedata

from ..models import Medication, Understanding
from .medicine_names import _FOLLOW_UP, VI_SYLLABLE, is_class_name, supplements, tokens
from .routing import after_agreeing
from .turn_router import SHORTHAND
from .validation import DOSAGE_FORM_WORDS, STRENGTH, UNCERTAINTY, EvidenceError, fold, has_negation, negation_marker, validate_understanding

# What a question about a result asks for.
DANGER, WHY, WHICH, WORST, NEXT, SPACING, COMPLETE, EXPLAIN = (
    'DANGER', 'WHY', 'WHICH', 'WORST', 'NEXT', 'SPACING', 'COMPLETE', 'EXPLAIN')
# How a turn changes the list.
ADD, REMOVE, STOP, STRENGTH_IS = 'ADD', 'REMOVE', 'STOP', 'STRENGTH_IS'

# Registered forms are often longer than the usual word for them ("viên nén bao tan trong ruột").
_FORM_TAIL = (r'(?:\s+(?:bao|phim|đường|duong|tan|trong|ruột|ruot|miệng|mieng|phân tán|phan tan|sủi|sui|bọt|bot|cứng|cung|mềm|mem|nhai|ngậm|ngam|đặt|dat'
              r'|giải phóng|giai phong|phóng thích|phong thich|tác dụng|tac dung|kéo dài|keo dai|có kiểm soát|co kiem soat|chậm|cham))*')
_FORM_AFTER = re.compile(rf'\s*,?\s*(?:(?:dạng|dang)(?:\s+(?:thuốc|thuoc))?\s+)?(?P<form>{DOSAGE_FORM_WORDS}{_FORM_TAIL})(?!\w)', re.I)
_STRENGTH_AFTER = re.compile(rf'\s*,?\s*(?:(?:hàm lượng|ham luong|loại|loai)\s+)?(?P<strength>{STRENGTH.pattern})(?!\s*[/+])', re.I)


@dataclass(frozen=True)
class Named:
    """One medicine named in the turn: a recorded entry (``entry``) or a name of the catalogue."""
    entry: int | None
    name: str
    strength: str | None
    form: str | None
    written: str      # everything read about it, exactly as the user wrote it


@dataclass(frozen=True)
class _Name:
    key: str


@dataclass(frozen=True)
class Turn:
    words: str                    # accent-free words; "@" stands for a medicine, "#" for a strength on its own
    named: tuple[Named, ...]
    strengths: tuple[str, ...]
    text: str

    @property
    def entries(self):
        return tuple(dict.fromkeys(n.entry for n in self.named if n.entry is not None))

    @property
    def others(self):
        return tuple(n for n in self.named if n.entry is None)


def _comparable(text):
    return ' '.join(t.key for t in tokens(text)[1])


def _entry_names(names):
    """{comparable name: entry number}. A name two entries share points to neither."""
    from module2_medications.text import brand_key, split_name_strength
    found = {}
    for index, name in enumerate(names):
        if not name:
            continue
        written = _comparable(name)
        base = _comparable(split_name_strength(brand_key(name))[0] or '')
        first = written.split()[0] if written else ''
        short = first if len(first) >= 5 and first.isalpha() and not VI_SYLLABLE.match(first) else ''
        for candidate in {written, base, short} - {''}:
            found[candidate] = None if candidate in found else index
    return found


def read(text, entry_names=(), mentions=()):
    """The turn with its medicines set apart, so the remaining words can be compared with closed wordings."""
    text, words = tokens(text)
    own = _entry_names(entry_names)
    known = {**{m.key: None for m in mentions}, **own}
    out, named, position, i = [], [], 0, 0
    longest = max((len(k.split()) for k in known), default=0)
    while i < len(words):
        size = next((n for n in range(min(longest, len(words) - i), 0, -1)
                     if ' '.join(w.key for w in words[i:i + n]) in known), 0)
        if not size:
            i += 1
            continue
        key, start, end = ' '.join(w.key for w in words[i:i + size]), words[i].start, words[i + size - 1].end
        name = text[start:end]
        inside = STRENGTH.search(name)
        after = None if inside else _STRENGTH_AFTER.match(text, end)
        end = after.end() if after else end
        form = _FORM_AFTER.match(text, end)
        end = form.end() if form else end
        out += [text[position:start], ' @ ']
        named.append(Named(own.get(key), name, inside.group() if inside else after['strength'] if after else None,
                           form['form'] if form else None, text[start:end]))
        position = end
        while i < len(words) and words[i].start < end:
            i += 1
    rest = ''.join([*out, text[position:]])
    strengths = tuple(m.group() for m in STRENGTH.finditer(rest))
    # "Dừng" (stop), "đừng" (do not) and "dùng" (take) are the same word without accents.
    rest = re.sub(r'(?i)(?<!\w)đừng(?!\w)', 'không', re.sub(r'(?i)(?<!\w)dừng(?!\w)', 'ngừng', rest))
    value = fold(STRENGTH.sub(' # ', rest)).lower()
    for pattern, replacement in SHORTHAND:
        value = re.sub(pattern, replacement, value)
    value = ' '.join(re.sub(r'([,;.?!])', r' \1 ', re.sub(r'[^\w\s,;.?!@#]', ' ', value)).split())
    return Turn(value, tuple(named), strengths, text)


# -- the words around it ---------------------------------------------------------------------------------------------
_PERSON = r'(?:toi|minh|em|con|chau|me|bo|ba|ong|anh|chi|vo|chong|be|co|chu|bac|nha)'
_HYPOTHETICAL = re.compile(r'\b(?:neu|gia su|gia dinh|dinh|sap|co the|co nen|nen (?:uong|dung)|muon (?:uong|dung|mua)|thu (?:uong|dung)|vi du)\b')
_USE = re.compile(rf'(?:\b{_PERSON}\b(?: \w+)?(?: (?:dang|van|co|phai|cung|hay|chi|con|moi|vua|lai|thi))*|^(?:dang|van)|\bdang|\bgio|\bnay) (?:uong|dung|xai)\b(?! (?:chung|cung nhau))'
                  r'|\b(?:duoc|bac si|bs) (?:bac si )?ke\b')
_ASKS_PERMISSION = re.compile(r'\b(?:duoc|dc) (?:khong|chua)\b')
_POLITE = r'(?:a|ah|ak|nhe|nha|nhi|ha|vay|the|voi|di|luon|giup|ho|dum|gium|cho|toi|minh|em|con|chau|bac|ban|tieu bach|duoc khong|khong|roi|\?|\.|!|,)'
_CHECKING = r'(?:kiem tra|ktra|check|danh gia|xem|coi|tra)'
_RISK = (r'(?:tuong tac|ky nhau|ki nhau|xung khac|xung dot|dung chung|uong chung|(?:uong|dung) (?:cung|voi) nhau|co sao|van de gi|co van de|nguy hiem|an toan)')
_REQUEST = re.compile(rf'\b{_CHECKING}\b(?: \S+){{0,12}}? {_RISK}\b|(?:^|[,.;] )(?:(?:ok|oke|vang|da|u|roi|xong|(?:ma )?thoi) (?:, )?)?(?:{_PERSON} )?(?:muon |can |nho (?:ban )?)?{_CHECKING}(?: (?:lai|luon|giup|di|gium|ho))+\b|^tuong tac (?:thuoc )?giup\b')
_NOT_REQUEST = re.compile(rf'\b(?:khong|chua|khoi|thoi(?!.*\b(?:giup|gium|ho|di|luon|nhe|nha)\b)|da|dung) (?:can |phai |duoc |muon )?{_CHECKING}\b|\b(?:ket qua|la gi|nghia la|the nao la|bang cach nao|lam sao de)\b')
_QUESTION_ABOUT_USE = re.compile(rf'{_RISK}|\b(?:co sao|sao khong|duoc khong|on khong)\b')
_CHECK_WORDS = frozenset('''
tuong tac ki ky xung khac dot canh bao phan ung muc do nghiem trong nguy hiem nang nhe nhat cap gay chuyen lien hop cung ket qua vua xong luc truoc
buoc sao ly giai thich lo ngai dang gap kham chi tiet het chua day du thieu tra an toan chac yen binh thuong hai tieng gio phut cach xa gian
si ok oke hien muon tieu kiem ktra check danh sach da nhan toa don ban than can phai nen lam mot moi thu tien dau toi muc anh huong van de on nhung may ngai so voi
nhau chung no nay kia ay tren ba bon nam sau bay tam kem co the voi buoi hoi dien ra xay sap xep bs nghia y gio gi dai noi khac hon lan nua boi vi ra ma ai trung noi chong chi dinh'''.split())


# Who takes it, with what food and when: the check knows nothing of these, so other routes answer.
_OTHER_SUBJECT = re.compile(r'\b(?:mang thai|co thai|co bau|ba bau|bau bi|(?:cho )?con bu|tre em|tre nho|sua|ruou|bia|(?:truoc|sau|khi|bua) (?:an|ngu|doi|no)|di ung|benh(?! (?:gi|vien)\b)|dau (?!(?:ma|vay|the|nhi|ra)\b)\w+|sot|ho|huyet ap|tac dung phu|lieu|may vien)\b')


def _only_known_words(words):
    return not _OTHER_SUBJECT.search(words) and all(w in _FOLLOW_UP or w in _CHECK_WORDS or w in {'@', '#', ',', '.', '?', '!', ';'} or w.isdigit() for w in words.split())


def other_subject(turn):
    """The turn also asks about food, drink, a disease, a dose … that no medicine-to-medicine check answers."""
    return bool(_OTHER_SUBJECT.search(turn.words))


def states_use(turn):
    """The user says that the medicines are being taken. A plan or a request for permission is not that."""
    return bool(_USE.search(turn.words)) and not _HYPOTHETICAL.search(turn.words) and not (
        _ASKS_PERMISSION.search(turn.words) and not re.search(r'\bdang (?:uong|dung|xai)\b|\bke\b', turn.words))


def asks_check(turn):
    """A request to run the check ("Kiểm tra tương tác giúp tôi"), not a question about a result."""
    return bool(_REQUEST.search(turn.words)) and not _NOT_REQUEST.search(turn.words)


def only_asks_check(turn):
    return asks_check(turn) and _only_known_words(re.sub(r'^(?:ma )?thoi\b', '', turn.words))  # "Thôi, kiểm tra giúp tôi": back to the check.


def wants_check(turn):
    """The medicines being reported are to be checked: asked for, or asked about ("… có sao không?")."""
    return asks_check(turn) or bool(_QUESTION_ABOUT_USE.search(turn.words))


_WHY = re.compile(r'\b(?:tai sao|vi sao|sao lai|ly do|nguyen nhan|co che|do dau|tai vi sao)\b')
_WHAT_NEXT = re.compile(r'\b(?:noi (?:gi|sao|the nao) (?:voi|cho)|(?:phai|nen|can|biet) lam (?:gi|sao|the nao)|lam (?:gi|sao|the nao)(?: (?:bay gio|day|tiep|tiep theo|gio|luc nay))|lam gi|xu ly (?:sao|the nao)|(?:buoc )?tiep theo|(?:nen |can |phai )?(?:hoi|gap) ai|hoi (?:bac si|duoc si)(?: \w+)? (?:gi|the nao)|(?:gap|di kham|hoi) bac si)\b')
_WHICH = re.compile(r'\b(?:thuoc|cap|loai|cai|nhung thuoc|chat|hoat chat) (?:nao|gi)\b|\b(?:do|tai|boi) thuoc nao\b')
_WORST = re.compile(r'\b(?:thuoc|cap|loai|cai|tuong tac|canh bao)(?: thuoc)? nao(?: \w+){0,3} (?:nhat|hon)\b')
_SPACING = re.compile(r'\b(?:uong |dung )?(?:cach|gian|tach)(?: \w+)? (?:nhau|xa|ra|\d+|gio|buoi|may)\b|\bcach (?:nhau )?(?:\d+|may|bao nhieu|bao lau)\b|\bkhac (?:gio|buoi)\b')
_DANGER = re.compile(r'\b(?:nguy hiem|nghiem trong|co sao|sao khong|dang (?:lo|ngai)|co hai|hai gi|muc do|muc nao|toi muc|an toan|ky nhau|ki nhau|xung khac|xung dot'
                     r'|tuong tac|co canh bao|(?:uong|dung) (?:chung|cung|voi)|van de gi|co van de|anh huong|nang (?:khong|lam|qua)|co nang|on khong|co on|yen tam|phan ung)\b')
_MAY_TAKE = re.compile(r'\b(?:uong|dung|xai)(?: tiep| luon)? (?:duoc|dc) (?:khong|chua)\b')
_COMPLETE = re.compile(r'\b(?:kiem tra (?:het|day du|du|xong)|da kiem tra|con thieu|day du chua|du chua|het chua|chua kiem tra)\b')
_EXPLAIN = re.compile(r'\bgiai thich(?: \w+){0,2} ket qua\b|\bket qua(?: \w+){0,3} (?:la gi|nghia la gi|the nao|ra sao|sao roi)\b|\b(?:xem|cho (?:toi|minh|em)(?: xem)?)(?: lai)? ket qua\b')
# "Cảnh báo này", "kết quả lúc nãy": the stored result is meant, whatever the other words are.
_ABOUT_RESULT = re.compile(r'\b(?:canh bao|ket qua(?: kiem tra)?|tuong tac) (?:nay|do|kia|tren|vua roi|vua xong|luc nay|luc truoc|truoc|cu|cua (?:toi|minh|em))\b')
_MEANING = re.compile(r'\b(?:tuong tac|canh bao)(?: thuoc)? (?:nghia )?la (?:gi|sao|the nao)\b')
_WHAT_ABOUT = re.compile(r'\b(?:con|the|the con) (?:thuoc )?@(?: (?:va|voi|,|cung) @)*(?: \w+)? thi sao\b|^(?:con )?@(?: (?:va|voi|cung) @)+(?: thi)? sao\b')


# "Vậy là không sao đúng không?": the user draws a conclusion, so the stored result is said again, with what it does not cover.
_SO_FINE = re.compile(r'(?:(?:a|u|ok|oke|vang|da) )*(?:(?:vay|the|nhu vay|nhu the|tuc|nghia)(?: (?:la|thi|nghia|tuc|co))* )(?:(?:toi|minh|em|(?:hai|cac|may|ca hai|2|3|ba) thuoc(?: nay| do)?|thuoc(?: nay| do)?|chung no|cu|van|deu|se|da) )*'
                      r'(?:khong (?:sao|co gi|co van de(?: gi)?|nguy hiem|can lo|phai lo)|on|yen tam|an toan|khoi (?:lo|so)|(?:uong|dung) (?:chung |tiep |luon |cung nhau )*(?:duoc|binh thuong|thoai mai))(?: (?:roi|het|ca|dung|phai|khong|ha|a|nhi|chu|chua|nhe|hen|ban|bot|vay|do|luon|duoc|chung))*[ ?.!]*')


def question(turn):
    """What the turn asks about a result of the check, or ``None``. Any unknown word leaves it to the other routes."""
    v = turn.words
    about = bool(_ABOUT_RESULT.search(v)) and not other_subject(turn)
    if _SO_FINE.fullmatch(v):
        return DANGER
    if not (_only_known_words(v) or about) or asks_check(turn) or 'bưởi' in turn.text.lower() or _MEANING.search(v):
        return None
    if _SPACING.search(v):
        return SPACING
    if _EXPLAIN.search(v):
        return EXPLAIN
    if _WHY.search(v) and (_DANGER.search(v) or re.search(r'\b(?:nhau|canh bao|vay|the|ky|chuyen)\b', v) or not re.search(r'\b(?:thuoc|uong)\b', v)):
        return WHY
    if _WORST.search(v) and re.search(r'\b(?:nang|nguy hiem|nghiem trong|ngai|lo|cao)\b', v):
        return WORST
    if _WHICH.search(v) and re.search(r'\b(?:gay|tuong tac|canh bao|ky|xung khac|nguy hiem|van de|nghiem trong|chuyen|anh huong)\b', v):
        return WHICH
    if _WHAT_NEXT.search(v):
        return NEXT
    if _COMPLETE.search(v) and not _USE.search(v):
        return COMPLETE
    if _DANGER.search(v) or _WHAT_ABOUT.search(v) or not turn.named and _MAY_TAKE.search(v):
        return DANGER
    return EXPLAIN if about and not turn.named else None


_SEVERAL = r'(?:thuoc|loai|cai|thu|vien)'
_PLURAL = re.compile(rf'\b(?P<count>hai|2|ba|3|bon|4|\d+)(?: {_SEVERAL})?(?: \w+)? (?:nay|do|kia|ay|tren)\b|\b(?P<both>ca hai|cap (?:nay|do|thuoc nay|thuoc do)|hai (?:cai|thu|thuoc|loai))\b'
                     rf'|\b(?:cac|may|nhung|tat ca|toan bo)(?: {_SEVERAL})?(?: \w+)?\b|\b(?:chung no|bon chung|chung (?:nay|co|gay))\b')
_SINGLE = re.compile(rf'\bno\b|\b{_SEVERAL} (?:nay|do|kia|ay|vua roi)\b')
_COUNTS = {'hai': 2, '2': 2, 'ba': 3, '3': 3, 'bon': 4, '4': 4}


def points_to(turn):
    """How many medicines "hai thuốc này" / "nó" means: a number, 0 for all of them, ``None`` when nothing is pointed at."""
    match = _PLURAL.search(turn.words)
    if match:
        return 2 if match['both'] else _COUNTS.get(match['count'], int(match['count']) if (match['count'] or '').isdigit() else 0) if match['count'] else 0
    return 1 if _SINGLE.search(turn.words) else None


# -- asking whether to stop ------------------------------------------------------------------------------------------
_STOP_ADVICE = re.compile(r'\b(?:bo|ngung|nghi|thoi|cat|dung|khong) (?:(?:han|luon|tam|uong|dung|xai) )*(?:(?:thuoc )?@|(?:mot|1)(?: \w+)?|(?:mot trong )?hai|thuoc nao|cai nao|no\b|thuoc nay|thuoc do)')


_ONLY_ONE = re.compile(r'\b(?:uong|dung|xai) (?:moi|chi|rieng|mot minh) (?:thuoc )?@|\bchi (?:uong|dung|xai) (?:thuoc )?@')


def asks_to_stop(turn):
    """"Tôi bỏ X được không?", "Nên ngừng thuốc nào?": a treatment decision, whatever the result says."""
    v = turn.words
    asked = '?' in v or re.search(r'\b(?:duoc khong|co nen|nen|co duoc|khong a)\b|\bchua$', v)
    if turn.named and ('?' in v or asked) and _ONLY_ONE.search(v):
        return True  # "Tôi uống mỗi X thôi nhé?" stops the others.
    return bool(_STOP_ADVICE.search(v) and asked and not re.search(r'\bdanh sach\b', v) and not re.search(r'\bcach (?:nhau|xa)\b', v)
                and re.search(r'\b(?:bo|ngung|nghi|thoi|cat)\b', v))


# -- changes of the list ---------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Change:
    kind: str
    named: Named | None = None
    strength: str | None = None
    written: str = ''            # the user's own words for this change


_LEAD = rf'(?:(?:thoi(?= (?:bo|xoa|khong phai)\b)|a|ah|o|oi|u|da|vang|ok|oke|xin loi|nham(?: roi)?|sai roi|quen(?: mat)?|thuc ra|hien|hien tai|hien gio|bay gio|gio|nay|luc nay|ban|hay|vui long|lam on|nho|giup|{_PERSON}|cua|thi|co|vua|moi|da|la|roi|va|nhung|,)\s+)*'
_LIST = r'(?:(?:cac |hai |2 )?(?:thuoc |loai |vien )?@(?:(?:\s*(?:,|va|voi|cung|kem|,\s*va)\s*)(?:ca )?(?:thuoc |loai )?@)*)'
_END = r'(?:\s+(?:nua|roi|luon|nhe|nha|a|ah|di|ca|vay|the|day|giup|ho|dum|cho|voi|toi|minh|em|con|han|lai|hang ngay))*'
_FROM_LIST = r'(?:\s+(?:ra|khoi|ra khoi|trong|di))+\s+(?:danh sach|toa|don|list)(?: (?:thuoc|nay|tren|kiem tra))*'
_TO_LIST = r'(?:\s+(?:vao|vo|trong))(?: (?:danh sach|toa|don|list))(?: (?:thuoc|nay|tren|kiem tra))*'
_ASK_CHECK_TOO = rf'(?:\s*,?\s*(?:roi |va |xong )?{_CHECKING}(?: \w+){{0,6}})?'
_REMOVES = re.compile(rf'{_LEAD}(?:(?:xoa|bo|loai|go|gach|lay)(?: bo| ra| di| het)*\s+{_LIST}{_FROM_LIST}|xoa(?: bo| di)?\s+{_LIST}){_END}{_ASK_CHECK_TOO}')
# "Bác sĩ cho ngưng X rồi": told to stop and done so. Without "rồi" / "đã" it may still be ahead (told_to_stop).
_TOLD = r'(?:(?:bac si|bs|duoc si|benh vien)(?: \w+)?(?: (?:da|vua|moi|cung))* (?:cho|bao|keu|dan|noi|yeu cau|bat)(?: (?:toi|minh|em|con|chau|phai))*\s+)?'
_STOPPED = re.compile(rf'{_LEAD}{_TOLD}(?:(?:khong con|khong)(?: (?:con|uong|dung|xai|su dung))+|(?:ngung|thoi|nghi)(?: (?:uong|dung|xai|han|su dung))*)\s+{_LIST}{_END}{_ASK_CHECK_TOO}'
                      # The medicine first: "X tôi không uống nữa".
                      rf'|{_LEAD}(?:thuoc )?@(?: thi)?(?: {_PERSON})?(?: da)? {_TOLD}(?:(?:khong|khong con)(?: (?:con|uong|dung|xai|su dung))+|(?:ngung|nghi|thoi)(?: (?:uong|dung|xai|han|su dung))*){_END}')
_ADDS = re.compile(rf'{_LEAD}(?:(?:con|them|cung|dang|phai|van|bo sung|ghi|nhap|bo quen|quen|chuyen sang|doi sang|doi qua|chuyen qua|sot|bo sot|thieu|uong|dung|xai|co|ca|kem|ke|duoc ke|bac si ke|bs ke|thay bang|mua)\s+)+{_LIST}(?:{_TO_LIST})?{_END}{_ASK_CHECK_TOO}')
_INSTEAD = re.compile(rf'{_LEAD}(?:khong phai|dau phai)(?: la)?\s+(?:thuoc )?@\s*,?\s*(?:ma |ma phai |phai )?la\s+(?:thuoc )?@(?: (?:moi dung|moi phai|co))?{_END}{_ASK_CHECK_TOO}'
                      rf'|{_LEAD}(?:sua|doi|thay)(?: lai| ten| giup| toi| minh)*\s+(?:thuoc )?@\s+(?:thanh|bang|la)\s+(?:thuoc )?@{_END}{_ASK_CHECK_TOO}')
_STRENGTH_FIX = re.compile(rf'{_LEAD}(?:thuoc )?@(?: cua (?:toi|minh|em))?(?: (?:moi|phai|dung|loai|co|ham luong|dung ra))* (?:la )?(?:loai )?#(?: (?:moi dung|chu khong phai|khong phai) #)?{_END}')
_SAME_NAME = re.compile(rf'{_LEAD}(?:thuoc )?@(?: (?:thoi|moi dung|moi phai))?{_END}')
_DROPS = re.compile(rf'{_LEAD}bo(?: di| ra)?\s+{_LIST}{_END}')  # "Bỏ X đi" alone may mean either the list or the medicine.
_WHY_REMOVED = re.compile(rf'{_LEAD}(?:het|khong|khong con|ngung|nghi|thoi)(?: (?:con|uong|dung|xai|no|thuoc do|loai do))*{_END}')
_POINTED = r'(?:(?:cai|thuoc|vien|loai|dong|muc|mon)(?: (?:thuoc|ghi|nhap))? ?(?:do|nay|kia|ay|vua roi|vua nay|vua xong|luc nay|cuoi cung|cuoi|vua ghi|vua nhap)?(?: (?:di|do|nay))?|no)'
_OTHERS_SLIP = r'(?:(?:toi|minh|em|con) )?(?:vua |lo |bi )*(?:(?:ghi|noi|nhap|go|viet|bam|khai|them)(?: (?:vao|lon))? )?(?:nham|lon|sai)(?: (?:roi|mat|sang|cua|thuoc|qua|ten|cho|vo|vao))*(?: \w+){0,3}'
_REMOVES_POINTED = re.compile(rf'{_LEAD}(?:xoa(?: (?:bo|di|ra|giup|ho|gium|dum|cho|toi|minh|em))*(?: (?P<which>{_POINTED}))?|(?:bo|loai|go|gach|lay)(?: (?:di|ra))* (?P<which2>{_POINTED})(?=(?: ra| di)* (?:khoi|ra khoi) (?:danh sach|toa)|.*\b(?:nham|cua)\b))'
                              rf'{_END}(?:{_FROM_LIST})?{_END}(?:\s*,?\s*(?:{_OTHERS_SLIP}|(?:{_POINTED} )?(?:la )?(?:thuoc )?cua (?:\w+ ?){{1,4}}))?')


def removes_pointed(text, count):
    """The row a turn deletes without naming it ("xóa cái vừa rồi", "xóa đi, tôi ghi nhầm của ba tôi"); -1 when it must be asked, else ``None``."""
    match = _REMOVES_POINTED.fullmatch(' '.join(re.sub(r'\s*,\s*', ' , ', fold(text)).lower().rstrip('.! ').split())) if '?' not in text else None
    if not match:
        return None
    which = match['which'] or match['which2'] or ''
    return 0 if count == 1 else count - 1 if re.search(r'\b(?:vua|cuoi|luc nay)\b', which) else -1


_ONLY_LEFT = re.compile(rf'{_LEAD}(?:(?:gio|nay|hien|hien tai|bay gio) )*(?:(?:toi|minh|em|con|tui) )?(?:(?:chi|moi)(?: con)? (?:(?:uong|dung|xai) )?(?:moi |mot |minh |duy nhat )*|con (?:(?:uong|dung|xai) )?(?:moi|duy nhat|mot minh) ){_LIST}(?: thoi)?{_END}')


def only_left(turn):
    """The turn says these medicines are the only ones still taken ("giờ chỉ còn X")."""
    return bool(turn.named) and '?' not in turn.words and bool(_ONLY_LEFT.fullmatch(turn.words)) and not _unsure(turn.text)


# "Tuần sau tôi mới bắt đầu uống X", "sắp uống X", "mới mua X mà chưa uống": not a medicine in use, so not one of the list.
_PLANNED = re.compile(r'\b(?:(?:ngay )?mai|mot|tuan (?:sau|toi)|thang (?:sau|toi)|hom sau|may bua nua|vai (?:hom|ngay|bua) nua|(?:ngay|thu) \w+ toi|toi nay|chieu nay)\b(?: \w+){0,4} (?:moi |se |bat dau |phai )+(?:(?:bat dau|duoc|uong|dung) )*(?:uong|dung|xai)\b'
                      r'|\b(?:sap|dinh|du dinh|chuan bi|tinh|sap sua|se)(?: (?:phai|duoc|bat dau|toi|minh|em|chuyen sang))* (?:uong|dung|xai)\b|\b(?:chua|khong) (?:he )?bat dau (?:uong|dung|xai)\b|\bchua (?:uong|dung|xai) (?:vien|ngay|lieu|lan|bua|goi) nao\b|\b(?:moi|vua) (?:duoc )?(?:mua|ke|lay|nhan)\b.*\bchua (?:uong|dung|xai)\b')


def planned(text, names):
    """The names whose clause says they are not taken yet. A question or a condition is left to the other routes."""
    if '?' in text or re.search(r'\b(?:neu|khi nao|duoc khong|co nen|nen uong)\b', fold(text)):
        return []
    clauses = re.split(r'(?i)(?:[;\n]|[.,](?!\d))|\s(?=(?:còn|con|nhưng|nhung)\s)', text)
    found = [n for c in clauses if _PLANNED.search(fold(c).lower()) for n in names if n.lower() in c.lower()]
    if not found and len(names) == 1 and re.search(r'\b(?:chua|khong) (?:he )?bat dau (?:uong|dung)\b|\bchua (?:uong|dung|xai)(?: (?:vien|ngay|lieu) nao)?$', fold(text).lower().rstrip('.! ')) and re.search(r'\b(?:mua|ke|nhan|lay)\b', fold(text).lower()):
        found = list(names)  # "Bác sĩ mới kê X, tôi chưa uống".
    return found


_SLIP = re.compile(r'^(?:(?:chet|a|ah|oi|ui|u|ua|khoan|xin loi|toi|minh|em)[ ,]+)*(?:(?:viet|go|noi|ghi|bam|danh) )?(?:nham|sai)(?: (?:roi|mat|ham luong|lieu))*[ ,:]+(?:(?:phai|dung ra|thuc ra) )?(?:la )?(\d+(?:[.,]\d+)? ?(?:mg|mcg|g|ml|iu))(?: (?:co|chu|moi dung|thoi|nhe|nha|a))*$')
_MISTAKE = re.compile(r'\b(?:nham|sai|dung ra|moi dung|dinh chinh|sua|chinh xac|xin loi|quen)\b')


# "Tối" (evening) and "tôi" (I) are the same word without accents, and a bare number may be a dose: the model reads those.
_EVENING_OR_DOSE = re.compile(r'\b(?:moi|buoi|uong|dung|vao|ban|hang) toi\b(?! (?:dang|cung|con|uong|dung))|\b[234]\b(?! (?:thuoc|loai|cai|thu|@))')


def _says_when(turn):
    return bool(re.search(r'(?i)(?<!\w)tối(?!\w)', unicodedata.normalize('NFC', turn.text)) or _EVENING_OR_DOSE.search(turn.words))


def _unsure(text):
    return bool(UNCERTAINTY.search(fold(text)))


def _parts(turn):
    """The turn cut at commas and full stops into statements; "A, B" inside one list stays together."""
    parts, named, strengths = [], list(turn.named), list(turn.strengths)
    for clause in re.split(r'\s*[.;!]\s*|\s*,\s+(?!(?:va |voi |cung )?(?:thuoc )?@|(?:ma |ma phai |phai )?la (?:thuoc )?@)|(?<!bay)\s+(?=(?:gio|bay gio|nay|chuyen sang|doi sang|va them) (?:toi |minh |em )?(?:uong|dung|xai|chuyen|doi|@))', turn.words):
        if not clause.strip():
            continue
        count, amounts = clause.count('@'), clause.count('#')
        parts.append((clause.strip(' ,'), named[:count], strengths[:amounts]))
        named, strengths = named[count:], strengths[amounts:]
    return parts


def strength_slip(text):
    """"Nhầm rồi, 10mg cơ": only a strength is put right. Whose it is, is clear with one medicine on the list alone."""
    value = ' '.join(fold(text).lower().split()).strip(' .!')
    found = _SLIP.match(value)
    if not found:
        return None
    written = re.search(re.escape(found[1]).replace(r'\ ', r'\s*'), text, re.I)
    return written[0] if written else None


def _after(turn, clause):
    """The statement that follows ``clause`` in the turn."""
    clauses = [c for c, *_ in _parts(turn)]
    at = clauses.index(clause) + 1
    return clauses[at] if at < len(clauses) else ''


def names_another(turn):
    """"Không phải @, là …", "đổi @ thành …": another name follows the one that was wrong."""
    return bool(re.search(r'\b(?:khong phai|dau phai)(?: la)? (?:thuoc )?@ ?,? ?(?:ma |ma phai |phai )?la\b|\b(?:sua|doi|thay)(?: \w+){0,2} (?:thuoc )?@ (?:thanh|bang|la)\b', turn.words))


def changes(turn):
    """Every change the turn states, or ``None`` when any part of it is something else, unsure, planned or asked."""
    if '?' in turn.words or not turn.named or _says_when(turn) or _HYPOTHETICAL.search(turn.words) or _unsure(turn.text) or _ASKS_PERMISSION.search(turn.words):
        return None
    found = []
    for clause, named, strengths in _parts(turn):
        if not named:
            if found and found[-1].kind in {REMOVE, STOP} and _WHY_REMOVED.fullmatch(clause):
                continue  # "Bỏ X đi, tôi hết uống rồi".
            if re.fullmatch(rf'(?:{_LEAD}){_END}{_ASK_CHECK_TOO}', clause + ' ') or re.fullmatch(rf'{_LEAD}(?:nham|sai)(?: roi| mat)*', clause) \
                    or re.fullmatch(rf'(?:{_LEAD})?{_CHECKING}(?: \w+){{0,8}}', clause) or all(re.fullmatch(_POLITE, w) or w in {'nham', 'da', 'vang', 'u'} for w in clause.split()):
                continue
            return None
        if _INSTEAD.fullmatch(clause) and len(named) == 2:
            old, new = named
            if old.entry is None:
                return None
            found += [Change(REMOVE, old, written=old.written), Change(ADD, new, written=new.written)]
        elif _REMOVES.fullmatch(clause) or _DROPS.fullmatch(clause) and _WHY_REMOVED.fullmatch(_after(turn, clause)):
            found += [Change(REMOVE, n, written=n.written) for n in named]
        elif _STOPPED.fullmatch(clause) and not (re.search(r'\b(?:bac si|bs|duoc si|benh vien)\b', clause) and not _DONE.search(clause)) and has_negation(turn.text) and negation_marker(turn.text):
            found += [Change(STOP, n, written=turn.text) for n in named]
        elif len(named) == 1 and strengths and _STRENGTH_FIX.fullmatch(clause) and _MISTAKE.search(turn.words):
            if named[0].entry is None:
                return None
            found.append(Change(STRENGTH_IS, named[0], strength=strengths[0], written=turn.text))
        elif len(named) == 1 and named[0].entry is not None and named[0].strength and _MISTAKE.search(turn.words) and _SAME_NAME.fullmatch(clause):
            found.append(Change(STRENGTH_IS, named[0], strength=named[0].strength, written=turn.text))  # "Nhầm, X 5mg thôi".
        elif _ADDS.fullmatch(clause):
            found += [Change(ADD, n, written=n.written) for n in named]
        else:
            return None
    if any(c.kind in {REMOVE, STOP, STRENGTH_IS} and c.named.entry is None for c in found):
        return None
    # Nothing is guessed when one medicine is changed twice in a turn.
    touched = [c.named.entry for c in found if c.named.entry is not None]
    return found if found and len(touched) == len(set(touched)) else None


_STARTS_CHANGE = re.compile(rf'{_LEAD}(?:them(?! (?:thong tin|chi tiet))|bo sung|xoa|bo(?! (?:lo|quen|sot|lieu|bua|mac|toi|minh|em|tui|chau|me)\b)|ngung|khong con|(?:doi|thay|chuyen) (?:sang|thanh|bang|thuoc|@))(?!\w)')


def starts_change(turn):
    """The turn opens as a change of the list, whatever else it says: it is never answered from the unchanged list."""
    return bool(_STARTS_CHANGE.match(turn.words)) and '?' not in turn.words and not _HYPOTHETICAL.search(turn.words) \
        and not _ASKS_PERMISSION.search(turn.words)


def adds_unnamed(turn):
    """"Thêm thuốc dạ dày nữa": a medicine to add of which only the class is said."""
    return class_names(turn.text) if not turn.named and starts_change(turn) and re.search(r'\b(?:them|bo sung)\b', turn.words) else []


# Told to stop, but not said to have stopped: asked about, never recorded.
_DONE = re.compile(r'\b(?:da|roi|het roi|hom qua|hom kia|tuan truoc|thang truoc)\b')
_STOP_WORD = re.compile(r'(?<!quen )\b(?:nghi|cat|ngung|thoi|bo(?! (?:lo|quen|sot|me|toi|minh|em|chau|con)\b))(?: (?!dang\b)\w+){0,2} @')


_STOP_AFTER = re.compile(rf'(?:(?: ,)? (?:gio|nay|bay gio|hien gio|hien tai))?(?: thi)?(?: {_PERSON})?(?: da)? (?:khong(?: con)? (?:uong|dung|xai)|ngung|nghi|thoi|bo(?! (?:lo|quen|sot|bua|me|toi|minh|em)\b))\b(?! (?:duoc|khong)\b)')
# "X bác sĩ cắt rồi", "X thì bác sĩ cho nghỉ".
_CUT_AFTER = re.compile(r'(?: thi)?(?: (?:da|vua|moi|bi))? (?:bac si|bs|duoc si|benh vien)(?: \w+)?(?: (?:da|vua|moi))? (?:cat|(?:cho|bao|keu|dan|noi|yeu cau)(?: (?:toi|minh|em|con|chau))? (?:ngung|nghi|thoi|cat|khong))\b')
_ONLY = re.compile(r'\b(?:moi|chi|con)(?: \w+){0,2} @ thoi\b(?! (?:khong|roi)\b)')  # "còn uống mỗi X thôi": X is the one still taken.
_IN_USE = re.compile(r'\b(?:doi|chuyen|thay|gio|nay|dang|moi|them|uong|dung|xai)\b')


def stop_of_another(turn, name):
    """``name`` follows a clause that stops another medicine and is itself said to be taken: "X tôi không uống nữa, đổi qua Y"
    stops X. A reading that marks Y as stopped took the words of X."""
    text = turn.text
    at = text.find(name)
    if at < 0:
        return False
    clauses = [(m.start(), m.end()) for m in re.finditer(r'[^,.;\n]+(?:[.,]\d[^,.;\n]*)*', text)]
    own = next((c for c in clauses if c[0] <= at < c[1]), None)
    if own is None or has_negation(text[own[0]:own[1]]) or not _IN_USE.search(fold(text[own[0]:at])):
        return False
    return any(end <= own[0] and has_negation(text[start:end]) and any(text.find(n.written, start, end) >= 0 for n in turn.named) for start, end in clauses)


# Use that is said to be over, on and off, or not remembered: "uống hết X rồi", "X lúc uống lúc không", "không nhớ còn uống X không".
_USED_UP = re.compile(r'\b(?:uong|dung|xai) (?:het|xong)(?: \w+){0,2} @|\bhet (?:thuoc )?@(?: roi)?')
_USED_UP_AFTER = re.compile(rf'(?:(?: (?:uong|dung))?(?: (?:trong|duoc|co))? (?:\d+|mot|hai|ba|may) (?:ngay|tuan|thang|dot|vien|lieu))?(?: ,)?(?: thi)?(?: {_PERSON})?(?: da| vua| moi)? (?:(?:uong|dung|xai) (?:het|xong)|het)\b(?: (?:roi|thuoc|lieu|dot))')
_ON_AND_OFF = re.compile(r'\b(?:luc|hom|bua|ngay|khi)(?: thi)? (?:uong|dung|xai|co|nho)(?: thi)?,? (?:luc|hom|bua|ngay|khi)(?: thi)? (?:khong|quen|nghi|bo)\b|\bbua duc bua cai\b')
_NOT_SURE = re.compile(r'\b(?:khong (?:nho|chac|ro|biet)|hinh nhu|chac la|quen (?:mat )?(?:la )?)\b(?: \w+){0,4} (?:con|da|dang|van)?\b')


def maybe_stopped(turn):
    """Recorded medicines that a statement seems to stop or leaves open. Used to ask, never to record."""
    return [named.entry for named in left_open(turn) if named.entry is not None]


def left_open(turn):
    """Medicines, recorded or not, whose use a statement leaves open: seemingly stopped, used up, on and off, or not remembered.

    Used to ask, never to record: a medicine wrongly taken as stopped would be missing from the check."""
    if '?' in turn.words or _HYPOTHETICAL.search(turn.words) or re.search(r'\bchua (?:ngung|nghi|bo|thoi|cat|dung han)\b', turn.words) or re.search(r'(?i)(?<!\w)(?:bố|nghĩ)(?!\w)', unicodedata.normalize('NFC', turn.text)):
        return []
    found, before = [], 0
    unsure = len(turn.named) == 1 and (_ON_AND_OFF.search(turn.words) or _NOT_SURE.search(turn.words) and re.search(r'\b(?:con|da|ngung|nghi|bo|thoi)\b', turn.words))
    only = {m.group().index('@') + m.start() + 1 for m in _ONLY.finditer(turn.words)}
    for named in turn.named:
        before = turn.words.find('@', before) + 1
        if before in only and not unsure:
            continue
        match = next((m for m in (*_STOP_WORD.finditer(turn.words), *_USED_UP.finditer(turn.words)) if turn.words.find('@', m.start()) + 1 == before), None) \
            or _STOP_AFTER.match(turn.words, before) or _USED_UP_AFTER.match(turn.words, before) or _CUT_AFTER.match(turn.words, before)
        if match or unsure:
            found.append(named)
    return found


_REPLACED = re.compile(r'^(?:(?:toi|minh|em|con) )?(?:truoc(?: (?:day|kia|gio))?|(?:hoi|luc|dot|thang|nam|tuan) (?:truoc|ngoai|roi))\b(?: (?!khong|chua)\w+){0,3} (?:thuoc )?@[^@]*\b(?:doi|chuyen|thay)(?: (?!lai|ve)\w+)? (?:qua|sang|bang|thanh)(?: (?:uong|dung|xai))? (?:thuoc )?@')


def stopped_and_used(text, names):
    """(stopped, still taken) when a statement says one medicine is over and names another one in use, else ``None``. Only for asking back."""
    turn = read(text, (), [_Name(_comparable(n)) for n in names])
    over = left_open(turn)
    if not over and len(turn.named) == 2 and _REPLACED.search(turn.words):
        over = [turn.named[0]]  # "Trước uống X, tháng này đổi qua Y".
    if not over and len(turn.named) >= 2 and (last := re.split(r' [.,;] ', turn.words.rstrip('.! '))[-1]) and _ONLY_LEFT.fullmatch(last) and last.count('@') < len(turn.named):
        over = list(turn.named[:-last.count('@')])  # "… Giờ chỉ còn Y": what was named before is over.
    used = [n for n in turn.named if n not in over]
    return (over, used) if over and used and not _unsure(text) else None


def mention(name):
    """A name found in the text, in the form ``read`` takes."""
    return _Name(_comparable(name))


_SAID_OVER = re.compile(r'\b(?:(?:doi|chuyen) (?:qua|sang)|roi|lau|nua|het|khong con|(?:thang|tuan|nam|hom|dot|lan|hoi) (?:truoc|qua|kia|ngoai|roi|nay|do)|da (?:ngung|nghi|thoi|bo|cat|dung))\b')
_SAID_USED = re.compile(r'\b(?:con|dang|gio|nay|hien|chi|moi|chuyen sang|doi sang|doi qua)\b')


def still_used(text, told):
    """The clause of the only medicine still taken, when the statement leaves no doubt about what is over and what is not ("Aspirin tôi ngưng
    lâu rồi, giờ chỉ dùng Coversyl 5mg"), else ``None``. What is over must be said as a fact, not as advice or a plan (G9.5.1)."""
    over, used = told
    if len(used) != 1 or not _SAID_OVER.search(fold(text)) or '?' in text or _HYPOTHETICAL.search(fold(text)):
        return None
    spans = [m.span() for m in re.finditer(r'[^,.;\n]+(?:[.,]\d[^,.;\n]*)*', text)]
    clause = [text[a:b] for a, b in spans if used[0].written in text[a:b]]
    if len(clause) != 1 or any(n.written in clause[0] for n in over):
        return None
    clause = re.sub(r'(?i)(?<=\w)\s+(?:thôi|mà thôi)(?:\s+(?:ạ|à|nhé|nha|á))*\s*$', '', clause[0]).strip()
    before = fold(clause[:clause.find(used[0].written)]).lower()
    return clause if used[0].written in clause and not has_negation(clause) and _SAID_USED.search(before) else None


def only_maybe_stopped(turn):
    """The whole turn is about medicines that may have been stopped, so asking is the complete answer to it."""
    open_ = left_open(turn)
    return open_ if open_ and len(open_) == len(turn.named) and not turn.strengths and all(n.entry is not None for n in open_) else []


_ASKING_WORD = re.compile(r'\b(?:gi|nao|sao|khong|chua|bao nhieu|la|tra cuu|tra|thong tin|tim|xem|hoi|cho biet|noi ve)\b')


def mentions_new(turn):
    """A statement with other words around a new medicine and its strength ("À còn sót X 5mg"), not a bare name to look up."""
    return bool(any(n.strength for n in turn.others) and '?' not in turn.words and re.search(r'\w', turn.words)
                and not _ASKING_WORD.search(turn.words) and not _HYPOTHETICAL.search(turn.words) and not other_subject(turn))


# -- a list of medicines without a model -----------------------------------------------------------------------------
_REPORT_WORDS = frozenset('''
a ah da vang chao xin em toi minh con chau me bo ba ong anh chi vo chong be co chu bac cua nha dang hien tai gio nay bay uong dung xai su thuoc loai duoc ke bs si toa don gom
va voi cung ca kem them nua hai 2 3 ba bon 4 cac may nhung deu moi vua phai mot luc la nhe nha ho giup dum gium cho biet ghi luu nhap lai ban tieu bach day nhu sau'''.split())


def medicines(turn, *, text=None):
    """The medicines of a turn that only lists them, as validated extraction, or ``None``.

    Only names the catalogue (or the list) knows, with a strength and a form written right after the name. A dose, a time, a
    negation, an unknown name or any other word leaves the whole turn to the model."""
    text = turn.text if text is None else text
    if not turn.named or turn.strengths or _says_when(turn) or has_negation(re.sub(r'(?i)\b(?:không|ko|khong)\b(?=[^\w]*(?:ạ|a|vậy|nhỉ|bác|nhé)?[^\w]*$)', ' ', text)) or _unsure(text) or _HYPOTHETICAL.search(turn.words):
        return None
    for word in _without(turn.words, also_unnamed(turn)).split():
        if word not in _REPORT_WORDS and word not in {'@', ',', '.', '?', '!'} and not (
                wants_check(turn) and (word in _CHECK_WORDS or word in {'khong', 'gi', 'xem', 'coi', 'nao'})):
            return None
    if any(all(VI_SYLLABLE.match(part) for part in _comparable(n.name).split()) for n in turn.named):
        return None  # "An thần" may be a product and may be ordinary words: the model reads the sentence.
    found = [Medication(name_raw=n.name, strength_raw=n.strength, dosage_form_raw=n.form, evidence_text=n.written) for n in turn.named]
    try:
        value = validate_understanding(Understanding(medications=found), text, [])
    except EvidenceError:
        return None
    same = [(m.name_raw, m.strength_raw, m.dosage_form_raw) for m in value.medications] == [(m.name_raw, m.strength_raw, m.dosage_form_raw) for m in found]
    return value if same and all(not m.negation_raw and not m.uncertain_fields for m in value.medications) else None


def class_names(text):
    """"thuốc huyết áp và thuốc tiểu đường": what stands where names should, as written. Never recorded."""
    source, _ = tokens(text)
    found = []
    for match in re.finditer(r'(?i)(?<!\w)(?:thuốc|thuoc)\s+[^,.;?!]+', source):
        for part in re.split(r'(?i)\s+(?:và|va|với|voi|cùng|cung|,)\s+(?=thuốc|thuoc)', match.group()):
            words = part.split()
            size = next((n for n in range(min(6, len(words)), 1, -1) if is_class_name(' '.join(words[:n]))
                         and not re.fullmatch(r'thuoc (?:nay|do|kia|cua|dang)(?: \w+)*', fold(' '.join(words[:n])).lower())), 0)
            if size:
                if fold(' '.join(words[size - 1:size + 1])).lower() == 'bac si':
                    size -= 1  # "thuốc huyết áp bác sĩ cho"
                found.append(' '.join(words[:size]))
    found += [name for _, name in supplements(text) if not any(name in other for other in found)]
    return list(dict.fromkeys(found))


_JOINED = re.compile(r'(?i)(?:(?<!\w)(?:và|va|với|voi|cùng|cung|còn|con|thêm|them|kèm|kem|cả|ca))\s+(?:(?:cả|ca|có|co|một|mot|1|loại|loai|viên|vien|uống|uong|dùng|dung|đang|dang|thêm|them)\s+)*$')


def also_unnamed(turn, read=()):
    """Medicines of a report given only by class beside named ones ("…, tôi còn thuốc huyết áp nữa").

    A class that only describes a named medicine ("Vascam là thuốc huyết áp", "thuốc huyết áp Vascam") is not another one."""
    named = [n.written for n in turn.named] or [n for n in read if n in turn.text]  # ``read``: names only the model could read.
    if not named or not (states_use(turn) or starts_change(turn)) or has_negation(turn.text):
        return []
    return beside_names(turn.text, named)


def beside_names(text, named):
    """The classes and supplements that stand beside ``named`` medicines as another one, as written."""
    text, _ = tokens(text)
    found, kinds = [], {name for _, name in supplements(text)}
    for name in class_names(text):
        at = text.find(name)
        after = text[at + len(name):].lstrip()
        joined = _JOINED.search(text[:at]) or name in kinds and (re.search(r'[,+&]\s*$', text[:at]) or re.match(r'(?i)(?:uống |dùng |uong |dung )?(?:và|va|với|voi|cùng|cung|chung với|chung voi|kèm|kem|\+|,)\s', after))
        if joined and not any(after.startswith(n) or name in n for n in named):
            found.append(name)
    return found


def only_unnamed(turn):
    """A report that names no medicine at all, only kinds ("Tôi có uống thêm vitamin nữa"): what to ask about."""
    found = class_names(turn.text) if not turn.named and not turn.strengths and states_use(turn) and '?' not in turn.words and not has_negation(turn.text) else []
    return found if all(w in _REPORT_WORDS or w in {',', '.', '!', 'co'} for w in _without(turn.words, found).split()) else []


def _without(words, names):
    for name in names:
        words = re.sub(rf'\b{re.escape(" ".join(fold(name).lower().split()))}\b', ' ', words, count=1)
    return words


_WITH_CHECK = re.compile(r'(?:(?:ok|oke|vang)[,.]?\s+)?(?:(?:toi|minh|em)\s+)?(?:xac nhan|dung(?: roi| het)?)(?:\s+(?:danh sach|toa)(?: (?:nay|thuoc))?)?\s*,?\s*(?:(?:va|roi|roi thi|luu va)\s+)?'
                         r'(?:luu va |roi )?kiem tra(?: (?:tuong tac|luon|giup|toi|minh|em|nhe|nha|di))*')


def confirms_and_checks(text, *, pending=False):
    """A whole typed turn that confirms the list on screen and asks for the check ("Xác nhận và kiểm tra").

    ``pending``: an unchanged list waits for this answer, so words of agreement may come first ("Rồi, xác nhận và kiểm tra")."""
    text = (pending and after_agreeing(text)) or text
    value = ' '.join(fold(text.strip()).rstrip('.! ').split())
    # "Đúng", "dừng" and "đừng" fold alike: without "xác nhận" the accented word itself is required.
    return '?' not in text and bool(_WITH_CHECK.fullmatch(value)) and ('xac nhan' in value or 'đúng' in text.lower())


_NEW_LIST = re.compile(r'(?:(?:toi|minh|em) )?(?:muon )?(?:(?:nhap|dung|lam|bat dau|kiem tra)(?: voi)? )?danh sach (?:moi|khac)(?: (?:nhe|a|di))?')


def starts_new_list(text):
    return bool(_NEW_LIST.fullmatch(' '.join(fold(text.strip()).rstrip('.! ').split())))
