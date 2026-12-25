"""G8.2: corrections and usage statuses that are fully stated in the message need no inference call.

"Sửa thuốc 1 thành 10mg" names one recorded entry and one value; the model adds nothing and was seen to return
no medication for it. Only complete, closed wordings are read here. Anything else (a new name, a dose, extra
words) returns None and goes to inference exactly as before. A wording that may be a wish to change treatment
("đổi thuốc 1 thành 10mg", "tăng thuốc 1 lên 10mg") is reported as ADVICE, so the user is asked and nothing is
edited. Values are the user's own spans; they are validated and merged like any extracted value.
"""
from dataclasses import dataclass
import re
import unicodedata

from .validation import (CURRENT_USE, DOSAGE_FORM_WORDS, STRENGTH, UNCERTAINTY, fold, has_negation, states_resumption,
                         status_fold)

EDIT, ADVICE = 'EDIT', 'ADVICE'
# Why a correction cannot be applied as written (the target may still be known).
NO_UNIT, NOT_A_VALUE, SEVERAL_VALUES, SEVERAL_ENTRIES, UNSURE = (
    'NO_UNIT', 'NOT_A_VALUE', 'SEVERAL_VALUES', 'SEVERAL_ENTRIES', 'UNSURE')

_ORDINALS = {'mot': 1, 'nhat': 1, 'dau': 1, 'dau tien': 1, 'hai': 2, 'nhi': 2, 'ba': 3, 'tu': 4, 'bon': 4, 'nam': 5,
             'sau': 6, 'bay': 7, 'tam': 8, 'chin': 9, 'muoi': 10, 'cuoi': -1, 'cuoi cung': -1}
_NUMBER = r'(?:\d{1,2}|' + '|'.join(sorted(_ORDINALS, key=len, reverse=True)) + ')'
_ENTRY = re.compile(rf'(?:cua )?(?:(?:thuoc|loai)(?: (?:so|thu))?|so|thu) (?P<number>{_NUMBER})(?!\w)')
_THIS = re.compile(r'(?:cua )?(?:thuoc|loai)(?: (?:nay|do|tren|vua roi))?')
_LEAD = (r'(?:(?:vui long|lam on|nho(?: ban)?|hay|xin|giup(?: (?:toi|minh|em))?|cho (?:toi|minh|em)|ban|a|da|vang'
         r'|nham roi)[\s,]+)*')
_FIX = r'(?:sua|dinh chinh|chinh|cap nhat)(?: (?:lai|giup|cho|toi|minh|em))*|ghi lai|thay lai|doi lai'
_CHANGE = r'(?:thay doi|thay|doi|chuyen|tang|giam|nang|ha)(?: (?:giup|cho|toi|minh|em))*'
_COMMAND = re.compile(rf'^{_LEAD}(?P<want>(?:(?:toi|minh|em)\s+)?(?:muon|can|dinh|(?:co )?nen|co the)\s+)?'
                      rf'(?:(?P<fix>{_FIX})|(?P<change>{_CHANGE}))\s+')
_LINK = re.compile(r'\s*(?:(?<!\w)(?:thanh|sang|qua|len|xuong|la)(?!\w)(?: la)?|[:=]|[-–]>|→)\s*')
_FIELD = re.compile(rf'(?:cua )?(?<!\w)(?P<field>ham luong|nong do|dang(?: bao che| thuoc(?! (?:(?:so|thu) )?{_NUMBER}(?!\w)))?)(?!\w)')
_TAIL = re.compile(r'(?:[\s,]+(?:nhe|nha|a|di|giup(?: (?:toi|minh|em))?|cho (?:toi|minh|em)|voi))*[\s.!]*$')
_QUESTION = re.compile(r'(?:[\s,]+(?:co )?(?:duoc|phai|dung) (?:khong|chua))?\s*\?*[\s.!]*$')
_AMOUNT = r'(?:\d+(?:[.,]\d+)?\s*)?'
_BASIS = r'(?:ml|viên|vien|gói|goi|ống|ong|liều|lieu|giọt|giot|nhát|nhat|giờ|gio|h)'
_STRENGTH = re.compile(rf'{STRENGTH.pattern}(?:\s*[/+]\s*(?:{STRENGTH.pattern}|{_AMOUNT}{_BASIS})(?!\w))*', re.I)
_FORM = re.compile(rf'(?:(?:dạng|dang)(?:\s+(?:thuốc|thuoc))?\s+)?(?P<form>{DOSAGE_FORM_WORDS})', re.I)
_PREVIOUS = re.compile(rf'(?<!\w)tu (?P<value>{STRENGTH.pattern})$', re.I)
_VALUE_FIELD = re.compile(r'^(?:hàm lượng|ham luong|nồng độ|nong do)\s+(?:là\s+|la\s+)?', re.I)


@dataclass(frozen=True)
class Correction:
    kind: str                       # EDIT or ADVICE
    entry: int | None = None        # 1-based number, -1 for the last entry
    name: str | None = None         # a name written instead of a number
    strength: str | None = None
    form: str | None = None
    problem: str | None = None
    previous: str | None = None     # "từ 500mg thành …": the value the user believes is recorded


def aligned(text: str) -> str:
    """Accent-free lower-case copy with the same offsets as the (NFC) text."""
    return ''.join((fold(c) or c)[:1] for c in text)


def entry_number(folded: str) -> int | None:
    """The one entry a phrase names ("thuốc 2", "thuốc thứ hai", "số 3"), else None."""
    found = {_ORDINALS.get(m['number']) or int(m['number']) for m in _ENTRY.finditer(folded)}
    return found.pop() if len(found) == 1 else None


def _value(raw: str, field: str | None):
    """(strength, form, problem); all None when the text is not a strength or a form at all."""
    raw = _VALUE_FIELD.sub('', raw)
    folded = fold(raw)
    if UNCERTAINTY.search(folded):
        return None, None, UNSURE
    if re.search(rf'(?:thuoc|so|thu) {_NUMBER}(?!\w)', folded):
        return None, None, SEVERAL_ENTRIES
    amounts = [m.group() for m in STRENGTH.finditer(raw)]
    if len(amounts) > 1 and re.search(r'\b(?:hoac|hay|den)\b|\d\s*[-–]\s*\d', folded):
        return None, None, SEVERAL_VALUES
    match = _STRENGTH.match(raw)
    strength = match.group() if match and raw[:1].isalnum() else None
    rest = re.sub(r'^[\s,;]+', '', raw[len(strength):]) if strength else raw
    form = _FORM.fullmatch(rest) if rest else None
    if rest and not form:
        if strength:
            return None, None, SEVERAL_VALUES if len(amounts) > 1 else None
        if re.fullmatch(r'\d+(?:[.,]\d+)?', raw):
            return None, None, NO_UNIT
        return None, None, NOT_A_VALUE if field else None
    if strength and re.match(r'0+(?:[.,]0+)?(?!\d|[.,]\d)', strength):
        return None, None, NOT_A_VALUE
    if (field == 'strength' and form) or (field == 'form' and (strength or not form)):
        return None, None, NOT_A_VALUE
    return strength, form['form'] if form else None, None


def parse_correction(text: str) -> Correction | None:
    text = unicodedata.normalize('NFC', text).strip()
    if len(text) > 200 or '\n' in text or has_negation(text):
        return None
    folded = aligned(text)
    command = _COMMAND.match(folded)
    if not command:
        return None
    question = _QUESTION.search(folded)
    asked = bool(question and question.group().strip(' .!'))
    end = question.start() if asked else len(folded)
    end = min(end, _TAIL.search(folded[:end]).start())
    link = _LINK.search(folded, command.end(), end)
    if not link or link.end() >= end:
        return None
    head, value = folded[command.end():link.start()].strip(' ,'), text[link.end():end]
    if re.search(r'\blieu\b', head):
        return None  # A dose, not the recorded strength: refused or read by the existing paths.
    previous = _PREVIOUS.search(head)
    if previous:
        head = head[:previous.start()].rstrip(' ,')
    fields = {'form' if m['field'].startswith('dang') else 'strength' for m in _FIELD.finditer(head)}
    field = fields.pop() if len(fields) == 1 else None
    strength, form, problem = _value(value, field)
    if not (strength or form or problem):
        return None
    rest = ' '.join(_FIELD.sub(' ', head).split())
    entry = entry_number(rest)
    name = None
    if _ENTRY.fullmatch(rest):
        pass
    elif not rest or _THIS.fullmatch(rest):
        entry = None
    elif len(_ENTRY.findall(rest)) > 1:
        entry, problem = None, SEVERAL_ENTRIES
    else:
        entry = None
        name = re.sub(r'^(?:cua )?(?:thuoc )?', '', rest)
    if problem in {NO_UNIT, SEVERAL_ENTRIES} and name and not field:
        return None  # "Sửa X thành Y 2" is a new name, not a value.
    # A change verb is a correction only with the recorded field named and no wish or question around it.
    wish = (command['want'] or '').strip()
    changing = command['change'] or ''
    advice = (bool(changing) and (not field or bool(wish) or asked or re.match(r'(?:tang|giam|nang|ha)\b', changing))
              or re.search(r'\bnen\b', wish) is not None)
    return Correction(ADVICE if advice else EDIT, entry, name, strength, form, problem,
                      previous['value'] if previous else None)


_SUBJECT = (r'(?:(?:a|da|vang|co|u|thuc ra|hien(?: tai| gio| nay)?|bay gio|gio|toi|minh|em|con|chau|thi|bac si)[\s,]+)*')
_ENTRY_PHRASE = rf'(?:(?:thuoc|loai)(?: (?:so|thu))? {_NUMBER}|(?:thuoc|loai) (?:nay|do))'
_USING = r'(?:(?:van|dang|con|tiep tuc)\s+)+(?:uong|dung|su dung|xai)(?: tiep| binh thuong| deu(?: dan)?| hang ngay)?'
_RESUMING = r'(?:(?:van|dang|cho)\s+)*(?:uong|dung|su dung|xai) (?:tro )?lai(?: binh thuong)?'
_STOPPED = r'(?:(?:da|tam)\s+)*(?:ngung|thoi|khong con)(?: lai)?(?: (?:uong|dung|su dung|xai))?'
_STATUS = re.compile(rf'^{_SUBJECT}(?:(?P<before>{_ENTRY_PHRASE})[\s,]+{_SUBJECT})?(?:(?P<using>{_RESUMING}|{_USING})|(?P<stopped>{_STOPPED}))'
                     rf'(?:\s+(?P<after>{_ENTRY_PHRASE}))?(?: (?:roi|nua|han|luon|a|nhe))*[\s.!]*$')


@dataclass(frozen=True)
class StatusReply:
    stopped: bool
    entry: int | None = None


def parse_status(text: str) -> StatusReply | None:
    """A message that is only a usage status, with at most an entry number ("đã ngừng", "đã uống lại thuốc 2")."""
    text = unicodedata.normalize('NFC', text).strip()
    if len(text) > 80 or '?' in text:
        return None
    folded = ' '.join(status_fold(text).split())
    match = _STATUS.match(folded)
    if not match or UNCERTAINTY.search(folded):
        return None
    stopped = match['stopped'] is not None
    # Only wording the shared status rules read the same way is accepted.
    resuming = not stopped and re.search(r'\blai\b', match['using']) is not None   # unaccented "dung lai" may be a stop
    if stopped != has_negation(text) or (resuming and not states_resumption(text)) or (
            not stopped and not resuming and not CURRENT_USE.search(folded)):
        return None
    return StatusReply(stopped, entry_number(' '.join(filter(None, (match['before'], match['after'])))))
