"""Source grounding and conservative slot-role checks, independent of inference."""
import re
import unicodedata

from ..models import Administration, Intent, Medication, Understanding


def fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
                   if unicodedata.category(c) != "Mn")


def _vietnamese_forms(words):
    """Match original NFC text as well as folded text, without rewriting either."""
    forms = {variant for word in words for variant in (word, fold(word))}
    return '(?:' + '|'.join(re.escape(word).replace(r'\ ', r'\s+')
                           for word in sorted(forms, key=lambda word: (-len(word), word))) + ')'


_NUMBER_WORD = _vietnamese_forms(
    ('không', 'một', 'mốt', 'hai', 'ba', 'bốn', 'tư', 'năm', 'lăm', 'sáu',
     'bảy', 'tám', 'chín', 'mười', 'mươi', 'trăm', 'nghìn', 'ngàn', 'triệu',
     'tỷ', 'linh', 'lẻ', 'nửa'))
_WORD_INTEGER = rf'{_NUMBER_WORD}(?:\s+{_NUMBER_WORD}){{0,15}}'
_WORD_NUMBER = rf'\b{_WORD_INTEGER}(?:\s+{_vietnamese_forms(("phẩy", "chấm"))}\s+{_WORD_INTEGER})?'
_STRENGTH_UNIT = _vietnamese_forms(
    ('mcg', 'µg', 'μg', 'mg', 'g', 'iu', 'ui', '%', 'miligam', 'miligram',
     'milligram', 'mi-li-gam', 'mili gam', 'microgam', 'microgram', 'micrôgam', 'gam', 'gram'))
# An explicit mass/unit phrase is still required. Tablet count/timing cannot
# supply a strength. The matched source span remains verbatim, not a number conversion.
STRENGTH = re.compile(rf'(?:\d+(?:[.,]\d+)?|{_WORD_NUMBER})\s*{_STRENGTH_UNIT}(?!\w)', re.I)
# "1v" / "1 v" is the usual handwritten abbreviation of "1 viên" (G0.3).
DOSE = re.compile(r"(?:\d+(?:[.,/]\d+)?|mot|hai|ba|nua)\s*(?:vien|v|ml|giot|nhat|ong|goi)\b")
QUANTITY = re.compile(r"(?:\d+|mot|hai)\s*(?:hop|vi|chai|lo|goi|ong|vien|tui)\b")
# G0.3 adds "chưa bao giờ / chưa từng / không hề dùng", "ngừng/ngưng (dùng)" and "thôi uống". "bỏ" is not added:
# unaccented "bo uong" is also "bố uống" (father takes), which must never read as a negation.
NEGATION = re.compile(r"\b(?:khong (?:con |he |bao gio |tung )?(?:uong|dung|su dung)|chua (?:bao gio |tung |he )?(?:uong|dung|su dung)"
                      r"|(?:da )?ngung(?: (?:uong|dung|su dung))?|(?:da )?thoi (?:uong|dung))\b")
UNCERTAINTY = re.compile(r"\b(?:co le|hinh nhu|khong chac|khong nho|khong ro|chac la|khoang|gi do|dau do)\b")
FREQUENCY = re.compile(r"\b(?:moi|hang|ngay|tuan|lan|cach)\b")
TIMING = re.compile(r"\b(?:sang|trua|chieu|toi|dem|an|ngu|luc|gio)\b|\d{1,2}:\d{2}")
# G8.6 B1: words that only say when ("sau ăn trưa", "mỗi tối"). Such a span is never a route.
ONLY_TIMING = re.compile(r"(?:(?:moi|buoi|luc|vao|truoc|sau|trong|khi|bua|bua an|an|di ngu|ngu|sang|trua|chieu|toi|dem|va)(?:\s+|$))+")
RECORD_REQUEST = re.compile(
    r"^(?:(?:vui long|hay|giup toi|toi muon|toi can)\s+)?"
    r"(?:luu(?: lai)?|them thuoc|them vao (?:danh sach|ho so)|ghi nhan|ghi thuoc|nhap thuoc"
    r"|(?:ghi|them)(?: lai)? (?:giup|ho|dum|gium|cho) (?:toi|minh|em)(?! biet))\b")
DAYPART = re.compile(r"\b(?:sang|trua|chieu|toi|dem)\b")
CONJOINED_DAYPARTS = re.compile(r"(?:sang|trua|chieu|toi|dem)(?:\s+va\s+(?:sang|trua|chieu|toi|dem))+")
GROUPED_DAYPARTS = re.compile(
    r"\b(?:sang|trua|chieu|toi|dem)\s+(?:va|hoac|den)\s+(?:sang|trua|chieu|toi|dem)\b")
DURATION = re.compile(r'\b(?:trong|lien tuc)\s+\d+\s+(?:ngay|tuan|thang)\b')
SHARED_SCOPE = re.compile(r'\b(?:ca (?:hai|ba|bon|\d+)|moi thuoc|tat ca (?:cac )?thuoc)\b')


# G8.6B: details that help but do not identify a medicine. One that is not the user's text is left out and asked
# again; name, strength, form, route and every negation/uncertainty qualifier still refuse the extraction.
OPTIONAL_DETAILS = frozenset({'dose_raw', 'frequency_raw', 'duration_raw', 'quantity_raw', 'instructions_raw'})


class EvidenceError(ValueError):
    pass


def _present(value: str | None, evidence: str, key: str) -> None:
    if value is not None and (not value.strip() or value not in evidence):
        raise EvidenceError(f"Unsupported source span: {key}")


def inside_a_number(value: str, evidence: str) -> bool:
    """True when the value only occurs as the end of a longer number: "5mg" in "25mg" or "2,5mg" was not written."""
    return value[:1].isdigit() and value in evidence and not re.search(r'(?<!\d)(?<!\d[.,])' + re.escape(value), evidence)


def _dose_role(value: str, evidence: str) -> bool:
    normalized = fold(value)
    if re.search(r"\b(?:hop|vi|chai|lo|tui)\b", normalized):
        return False
    if STRENGTH.search(normalized):
        prefix = fold(evidence[:evidence.find(value)])[-35:]
        return re.search(r"\b(?:moi lan|lieu(?: dung)?)\s*[:=]?\s*$", prefix) is not None or re.search(r"\b(?:moi lan|lieu)\b", normalized) is not None
    return DOSE.search(normalized) is not None


def raw_marker(text: str, pattern: re.Pattern) -> str | None:
    """Return original Unicode bytes' text, including decomposed Vietnamese accents."""
    match = pattern.search(fold(text))
    if not match:
        return None
    offsets = [len(fold(text[:i])) for i in range(len(text) + 1)]
    start = offsets.index(match.start())
    end = max(i for i, size in enumerate(offsets) if size == match.end())
    return text[start:end]


def record_request_marker(source: str) -> str | None:
    """Conservative affirmative request prefix; reports/questions/negation do not match."""
    return raw_marker(source.lstrip(), RECORD_REQUEST)


def timing_slots(timing_raw: str | None) -> list[str]:
    """Split only an explicit conjunction of bare dayparts, never alternatives/ranges.

    Keep the parent phrase and dose intact. This is a source-span projection,
    not a daily-dose calculation or an interpretation of complex instructions.
    """
    if timing_raw is None:
        return []
    normalized = fold(timing_raw)
    if CONJOINED_DAYPARTS.fullmatch(normalized):
        names = [match.group() for match in DAYPART.finditer(normalized)]
        if len(set(names)) == len(names):
            return [raw_marker(timing_raw, re.compile(r"\b" + name + r"\b")) for name in names]
    return [timing_raw]


IDENTITY_FIELDS = ('name_raw', 'strength_raw', 'dosage_form_raw')
_COUNT_WORD = r'(?:\d+|mot|hai|ba|bon|nam|sau)'
# Contract roles (G0.3). frequency_raw holds how often ("ngày 2 lần", "mỗi ngày 1 lần", "hằng ngày") and
# intervals ("mỗi 8 tiếng", "cách 6 giờ"): the contract has no separate interval field. administrations[]
# .timing_raw holds WHEN (daypart, meal, sleep, clock time). A span that is wholly a frequency/interval phrase
# is therefore a frequency, wherever inference put it.
FREQUENCY_PHRASE = re.compile(
    rf'(?:(?:moi|hang|mot)\s+)?(?:ngay|tuan|thang)(?:\s+{_COUNT_WORD}\s+lan)?'
    rf'|{_COUNT_WORD}\s+lan\s*(?:/|moi|mot|trong|mot)\s*(?:ngay|tuan|thang)'
    rf'|(?:moi|cach)\s+{_COUNT_WORD}\s+(?:tieng|gio|ngay)(?:\s+mot\s+lan)?')
COUNT = re.compile(rf'{_COUNT_WORD}\s+lan')       # "1 lần": a count of administrations, never an amount
# A complete frequency/interval phrase (never a bare "ngày", which also ends durations such as "trong 7 ngày").
FREQUENCY_PROJECTION = re.compile(rf'\b(?:(?:moi|hang)\s+(?:ngay|tuan)(?:\s+{_COUNT_WORD}\s+lan)?|ngay\s+{_COUNT_WORD}\s+lan'
                                  rf'|{_COUNT_WORD}\s+lan\s*(?:/|moi|mot)\s*(?:ngay|tuan)|(?:moi|cach)\s+{_COUNT_WORD}\s+(?:tieng|gio))\b')
# The clause of a later medication starts its own predicate ("..., giờ chỉ dùng B", "..., đang uống B").
OWN_PREDICATE = re.compile(r'^\W*(?:(?:gio|hien|hien tai|bay gio|nhung|con|ma|va|toi|minh)\s+)*(?:(?:chi|van|dang|thi|co)\s+)*'
                           r'(?:dung|uong|su dung|duoc ke)\b')
# G6.4: a contrastive topic ("…, còn B thì …", "…, riêng B …", "…, nhưng B …") also opens the clause's own scope.
CONTRAST_TOPIC = re.compile(r'^\W*(?:con|rieng|nhung)\s+(?:(?:thuoc|vien)\s+)?\w+')
DOSE_UNIT_WORDS = frozenset({'vien', 'v', 'ml', 'goi', 'ong', 'giot'})
_NUMBER_BEFORE = re.compile(r'(?:\d|\bmot|\bhai|\bba|\bnua)\s*$')


def _source_span(value: str, evidence: str) -> str | None:
    """The exact source span equal to value up to case/accents, if it occurs exactly once; never a rewrite."""
    if value in evidence:
        return value
    target = fold(value).strip()
    folded = fold(evidence)
    if not target or folded.count(target) != 1:
        return None
    start = folded.find(target)
    offsets = [len(fold(evidence[:i])) for i in range(len(evidence) + 1)]
    ends = [i for i, size in enumerate(offsets) if size == start + len(target)]
    if start not in offsets or not ends:
        return None
    return evidence[offsets.index(start):max(ends)]


def folded_span(text: str, start: int, end: int) -> str:
    """The user's own text at the folded offsets [start, end)."""
    offsets = [len(fold(text[:i])) for i in range(len(text) + 1)]
    return text[offsets.index(start):max(i for i, size in enumerate(offsets) if size == end)]


_DAYPART_LIST = re.compile(r'\b(?:sang|trua|chieu|toi|dem|va|moi|buoi|vao|luc)\b|[\s,]+')
_DAYPART_DOSE = re.compile(r'\s*[:,]?\s*(' + DOSE.pattern + ')')
_DAYPART_LEAD = re.compile(r'(?:\b(?:moi|buoi|vao)\s+)+$')


def _dayparts(evidence: str) -> list[re.Match]:
    """Times of day in the text. "Tôi" (I) folds to "toi" like "tối" (evening) and is not one."""
    found = DAYPART.finditer(fold(evidence))
    return [m for m in found if unicodedata.normalize('NFC', folded_span(evidence, *m.span())).lower() != 'tôi']


def _timing_as_written(admin: Administration, evidence: str) -> list[Administration] | None:
    """"sáng 1 viên tối 1 viên" where the model summed it up as "sáng và tối": the user's own words, time by time.

    Only for a plain list of different times of day, each written exactly once in this medicine's words, either all
    with an amount or all without. Alternatives, ranges and anything else return None and the value is refused."""
    summary = fold(admin.timing_raw)
    wanted = DAYPART.findall(summary)
    if len(wanted) < 2 or len(set(wanted)) != len(wanted) or _DAYPART_LIST.sub('', summary):
        return None
    folded, found = fold(evidence), _dayparts(evidence)
    if sorted(m.group() for m in found) != sorted(wanted) or GROUPED_DAYPARTS.search(folded):
        return None
    doses = [_DAYPART_DOSE.match(folded, m.end()) for m in found]
    if any(doses) and not all(doses):
        return None
    ends = [dose.end() if dose else match.end() for match, dose in zip(found, doses)]
    if any(_DAYPART_LIST.sub('', folded[end:after.start()]) for end, after in zip(ends, found[1:])):
        return None  # "hoặc", "đến", "nếu đau": more than a plain list.
    result = []
    for match, dose in zip(found, doses):
        lead = _DAYPART_LEAD.search(folded[:match.start()])
        timing = folded_span(evidence, lead.start() if lead else match.start(), match.end())
        result.append(Administration(timing_raw=timing, dose_raw=folded_span(evidence, *dose.span(1)) if dose else None))
    return result


def _adjacent(current: str, extra: str, evidence: str) -> str | None:
    """One contiguous source span made of current and extra separated only by spaces (either order)."""
    if fold(extra) in fold(current):
        return current
    for first, second in ((current, extra), (extra, current)):
        match = re.search(re.escape(first) + r'\s+' + re.escape(second), evidence)
        if match:
            return match.group()
    return None


def _prefix(evidence: str, value: str) -> str:
    return fold(evidence[:evidence.find(value)])[-35:]


# G0.3: previous-use wording in a medication's own clause ("Trước đây tôi dùng Losartan"), or a switch right after
# it ("Losartan, giờ chuyển sang …"), leaves current use unclear. It is never turned into a negation (marking a
# medicine as stopped when it is still taken would hide it from interaction checks); current use is flagged as
# uncertain (negation_raw in uncertain_fields) and the user is asked to check it before confirming.
PREVIOUS_USE = re.compile(r'\b(?:truoc (?:day|kia)|hoi (?:truoc|xua)|da tung|tung (?:dung|uong|su dung)|dot truoc|lan truoc)\b')
SWITCHED_AFTER = re.compile(r'^[\s,;.]*(?:(?:nhung|roi|gio|bay gio|nay|sau do|hien (?:tai|gio))\s+)*(?:da\s+)?'
                            r'(?:chuyen|doi|thay)\s+(?:sang|qua|bang)\b')
# G6.4: "dạng" (dosage form: "dạng viên nén") folds to "dang" like "đang" (currently); before a form word it is
# not current-use wording (accented "dạng" is also mapped away in status_fold).
CURRENT_USE = re.compile(r'\b(?:van|dang(?! (?:vien|nen|nang|siro|bot|goi|kem|gel|ong|xit|tiem|bao che|thuoc nuoc|nao|gi)\b)'
                         r'|hien (?:tai|gio|dang)|con (?:dung|uong)|tiep tuc)\b')


# G8.2: explicit resumption ("bác sĩ cho dùng lại", "tôi uống lại"). Only the accented "dùng" counts: unaccented
# "dung lai" may equally be "dừng lại" (stop), so it is asked. Words saying the change has not happened yet
# ("sẽ", "tuần sau", "muốn") leave the status unclear, for stopping as well as for resuming.
_RESUMED = re.compile(r'(?<!\w)(?:dùng|uống|uong|xài|xai|sử dụng|su dung)\s+(?:(?:trở|tro)\s+)?(?:lại|lai)(?!\w)')
_MAYBE_RESUMED = re.compile(r'(?<!\w)dung\s+(?:tro\s+)?lai(?!\w)')
_NOT_YET = (r'(?:se|sap|dinh|du dinh|muon|tinh|co nen|co the|neu|khi nao|bao gio|cho den khi'
            r'|(?:ngay|tuan|thang) (?:mai|sau|toi)|mai)')
_NOT_YET_BEFORE = re.compile(rf'\b{_NOT_YET}(?:\s+(?:toi|minh|bac si|cho|se|tam|lai|thi))*\s*$')
_NOT_YET_AFTER = re.compile(r'^\s*(?:\S+\s+){0,3}?(?:(?:vao|tu)\s+)?(?:(?:ngay|tuan|thang) (?:mai|sau|toi))\b')


def states_resumption(text: str) -> bool:
    return _RESUMED.search(unicodedata.normalize('NFC', text or '').lower()) is not None


def _future_change(folded: str) -> bool:
    """A stop or resumption stated as a plan, a wish or a condition, never as the present state."""
    changes = [(m.start(), m.end()) for m in NEGATION.finditer(folded)
               if re.match(r'(?:ngung|thoi)', m.group())]  # "đã ngừng" is never a plan.
    changes += [m.span() for m in re.finditer(r'\b(?:uong|dung|xai|su dung) (?:tro )?lai\b', folded)]
    return any(_NOT_YET_BEFORE.search(folded[:start]) or _NOT_YET_AFTER.match(folded[end:]) for start, end in changes)


def _previous_use_unclear(med, source):
    if med.negation_raw or not med.name_raw:
        return False
    evidence, folded = fold(med.evidence_text), fold(source)
    if PREVIOUS_USE.search(evidence) and not CURRENT_USE.search(evidence):
        return True
    at = folded.find(evidence)
    return at >= 0 and bool(SWITCHED_AFTER.match(folded[at + len(evidence):at + len(evidence) + 40]))


# G6.4 usage status. Accented "dừng" (stop) folds to "dung" exactly like "dùng" (use), and "đúng" (correct) does
# too, so status checks read a status fold: accented "dừng" reads as "ngưng", "đúng" as "chuẩn" and "dạng" (form,
# not "đang") as "kiểu" before folding.
# Unaccented "dung" stays the use verb, as before; a status is never inferred from a guess about missing accents.
# "Nghỉ uống X" (G9.4) is a stop too, only with its accent: "nghi uong" may be "nghĩ uống" (I think that taking …).
_ACCENTED_STOP = re.compile(r'(?<!\w)(?:dừng|nghỉ(?=\s+(?:uống|dùng|sử\s+dụng|xài)(?!\w)))(?!\w)')
_ACCENTED_RIGHT = re.compile(r'(?<!\w)đúng(?!\w)')
_ACCENTED_FORM = re.compile(r'(?<!\w)dạng(?!\w)')
STOP_MARKER = re.compile(r'(?<!\w)(?:đã\s+)?(?:dừng(?:\s+(?:uống|dùng|sử\s+dụng))?|nghỉ\s+(?:uống|dùng|sử\s+dụng|xài))(?!\w)')
# "không ngưng", "chưa ngừng", "đừng ngưng": a negated stop verb is continued use, never a negation.
_NEGATED_STOP = re.compile(r'\b(?:khong|chua|chang|dung)\s+(?:(?:he|bao gio|tung|co)\s+)?(?:da\s+)?$')
# A negation scoped to one time, occasion or regularity ("không uống buổi trưa", "chưa uống hôm nay",
# "không uống đều") says nothing about whether the medication is still taken.
_SCOPED_NEGATION = re.compile(
    r'^\s*(?:(?:vao|luc|khi|buoi|ban|trong|cu|lieu)\s+)*(?:sang|trua|chieu|toi|dem|khuya|hom (?:nay|qua)|sang nay'
    r'|bua|lieu|luc|khi|truoc (?:khi|bua|an|ngu)|sau (?:khi|bua|an)|deu|du|dung gio|thuong xuyen|moi ngay|hang ngay'
    r'|ngay (?:nay|hom qua|mai|chu nhat|le))\b')
# The same scope stated just before the negation ("hôm nay tôi chưa uống", "tối qua quên, không uống").
_SCOPE_BEFORE = re.compile(r'\b(?:hom (?:nay|qua)|(?:sang|trua|chieu|toi|dem) (?:nay|qua)|bua (?:nay|truoc)|lieu (?:nay|truoc))\b')
AFFIRMED_USE = re.compile(r'\b(?:uong|dung|su dung|xai)\b')
STATUS_QUESTION = re.compile(r'\bkhong (?:biet|nho|chac|ro)\s+(?:(?:la|minh|toi|co)\s+)*(?:con|da|dang|van)\s+(?:uong|dung)'
                             r'|\b(?:uong|dung)\b.{0,30}\b(?:hay|hoac)\s+(?:la\s+)?(?:da\s+)?(?:ngung|thoi|khong|chua)\b'
                             r'|\b(?:con|dang|van)\s+(?:uong|dung)\b.{0,30}\b(?:hay )?(?:khong|chua)\s*(?:[?.!,;]|$)')


def status_fold(text: str) -> str:
    lowered = unicodedata.normalize('NFC', text).lower()
    return fold(_ACCENTED_FORM.sub('kiểu', _ACCENTED_RIGHT.sub('chuẩn', _ACCENTED_STOP.sub('ngưng', lowered))))


def _negations(folded: str) -> list[tuple[int, int, bool]]:
    """(start, end, stop-verb negated) for every usage negation in a status fold."""
    return [(m.start(), m.end(), bool(re.match(r'(?:da )?(?:ngung|thoi)', m.group()))
             and _NEGATED_STOP.search(folded[:m.start()]) is not None) for m in NEGATION.finditer(folded)]


def qualifier_marker(text: str, key: str) -> str | None:
    return negation_marker(text) if key == 'negation_raw' else raw_marker(text, UNCERTAINTY)


def has_negation(text: str) -> bool:
    return any(not negated for _, _, negated in _negations(status_fold(text)))


def negation_marker(text: str) -> str | None:
    """The source span of a usage negation: the folded pattern, or accented "dừng" (never unaccented "dung")."""
    marker = raw_marker(text, NEGATION)
    if marker and has_negation(marker):
        return marker
    nfc = unicodedata.normalize('NFC', text)
    match = STOP_MARKER.search(nfc.lower()) if len(nfc.lower()) == len(nfc) else None
    span = nfc[match.start():match.end()] if match else None
    return span if span and span in text and not _NEGATED_STOP.search(fold(nfc[:match.start()])) else None


def _clause_tail(med, source: str, others) -> str:
    """The rest of this medication's own clause after its evidence: up to a clause break or the evidence of
    another medication of the same extraction."""
    start = source.find(med.evidence_text)
    if start < 0:
        return ''
    end = start + len(med.evidence_text)
    stop = min([m.start() for m in re.finditer(r'[;\n.!?]', source) if m.start() >= end] + [len(source)])
    for other in others:
        at = source.find(other.evidence_text)
        if other.evidence_text and at >= end:
            stop = min(stop, at)
    return source[end:stop]


def usage_status_issue(med, source: str, others=()) -> str | None:
    """G6.4: why this medication's CURRENT USE cannot be read from the message, or None.

    The evidence states a status only if exactly one reading is supported. Previous use, a negation scoped to
    a time or occasion, a negated stop verb, a negation next to uncertainty or a status question, a negation
    together with an affirmed use or a correction, and a negation left outside the evidence in the
    medication's own clause leave it unclear. Such a medication is never recorded as stopped (hiding a
    medication still taken from interaction checks is the harmful error): negation_raw stays empty, is flagged
    in uncertain_fields, and the user is asked to state the status before confirming.
    """
    if _previous_use_unclear(med, source):
        return 'previous_use_unclear'
    folded = status_fold(med.evidence_text)
    if STATUS_QUESTION.search(folded) or _future_change(folded) or _MAYBE_RESUMED.search(
            unicodedata.normalize('NFC', med.evidence_text).lower()):
        return 'uncertain_status'
    spans = _negations(folded)
    if not spans:
        tail = _clause_tail(med, source, others)
        return 'negation_outside_evidence' if med.name_raw and tail and has_negation(tail) else None
    if any(negated for _, _, negated in spans):
        return 'negated_stop'
    name = re.escape(fold(med.name_raw)) if med.name_raw else None
    blanked = list(folded)
    for start, end, _ in spans:
        tail = folded[end:]
        if name:
            tail = re.sub(rf'^\s*(?:thuoc\s+)?{name}(?:\s+[\d.,]+\s*\w+)?', '', tail)
        if _SCOPED_NEGATION.match(tail) or _SCOPE_BEFORE.search(folded[max(0, start - 30):start]):
            return 'scoped_negation'
        if any(m.end() >= start - 15 for m in UNCERTAINTY.finditer(folded[:start])) or \
                UNCERTAINTY.match(folded[end:].lstrip(' ,')):
            return 'uncertain_status'
        blanked[start:end] = ' ' * (end - start)
    rest = ''.join(blanked)
    starts = {start for start, _, _ in spans}
    for match in (*AFFIRMED_USE.finditer(rest), *CURRENT_USE.finditer(rest)):
        # "vẫn chưa uống", "đang không dùng": a current-use word right before the negation intensifies it.
        if not any(rest[match.end():s].strip() == '' for s in starts if s >= match.end()):
            return 'contradictory_status'
    return None


def states_current_use(med) -> bool:
    """An explicit, unqualified statement that the medication is still taken ("vẫn uống", "đang dùng")."""
    folded = status_fold(med.evidence_text or '')
    return (not med.negation_raw and 'negation_raw' not in med.uncertain_fields and not med.uncertainty_raw
            and not _negations(folded) and not STATUS_QUESTION.search(folded)
            and not PREVIOUS_USE.search(folded)
            and (CURRENT_USE.search(folded) is not None or states_resumption(med.evidence_text)))


# G8.2: words that may stand between a stop phrase and the medication it governs ("đã ngừng uống thuốc X").
_GOVERNS = re.compile(r'^\s*(?:(?:uong|dung|su dung|xai|thuoc|loai|vien|han|luon|viec|cai)\s+)*$')
_SENTENCE_END = re.compile(r'[;\n!?]|\.(?!\d)')


# G8.2: every word a pure status sentence may hold beside the medication name. Anything else (another name, a
# replacement, a value) leaves the model's nameless output as it is.
_STATUS_WORDS = frozenset(
    'toi minh em con chau thi a da vang bac si duoc cho bao nhac dan hien tai gio bay nay nua roi luon han van dang '
    'tiep tuc uong dung su xai ngung thoi khong lai tro thuoc loai tu hom qua sang trua chieu toi tuan thang truoc'.split())


def _name_from_status(med: Medication, entries: list[dict] | None) -> Medication:
    """The one recorded medication a pure status sentence names, when the model quoted the sentence but no name."""
    if med.name_raw or any(getattr(med, key) for key in ('strength_raw', 'dosage_form_raw', 'dose_raw')):
        return med
    folded = status_fold(med.evidence_text)
    if not (_negations(folded) or CURRENT_USE.search(folded) or states_resumption(med.evidence_text)):
        return med
    named = {span for e in entries or [] if fold(e.get('name_raw') or '').strip()
             and (span := _source_span(e['name_raw'], med.evidence_text))}
    if len(named) != 1:
        return med
    [name] = named
    rest = re.findall(r'\w+', status_fold(med.evidence_text.replace(name, ' ', 1)))
    return med.model_copy(update={'name_raw': name}) if set(rest) <= _STATUS_WORDS else med


def _widen_own_sentence(med: Medication, meds: list[Medication], source: str) -> Medication:
    """G8.8: the same for one of several medicines, when its sentence names no other one.

    "Tôi đã ngưng X 500 mg rồi. Hiện còn dùng Y …" with evidence "X 500 mg" was refused as a whole. The model
    must have reported that very stop phrase, and it must directly govern the name: an omitted negation is still
    refused. The status rules then read the user's complete sentence."""
    start = source.find(med.evidence_text)
    if not med.name_raw or not med.negation_raw or start < 0 or source.count(med.evidence_text) != 1:
        return med
    end = start + len(med.evidence_text)
    left = max([m.end() for m in _SENTENCE_END.finditer(source) if m.end() <= start] + [0])
    right = min([m.start() for m in _SENTENCE_END.finditer(source) if m.start() >= end] + [len(source)])
    sentence = source[left:right].strip()
    if med.evidence_text == sentence or any(
            m is not med and (not m.name_raw or fold(m.name_raw) in fold(sentence) or m.evidence_text in sentence
                              or sentence in m.evidence_text) for m in meds):
        return med
    before = status_fold(source[left:start])
    stops = [s for s in _negations(before) if not s[2]]
    if not stops or _GOVERNS.match(before[stops[-1][1]:] + ' ') is None or \
            status_fold(med.negation_raw).strip() not in before[stops[-1][0]:stops[-1][1]]:
        return med
    return med.model_copy(update={'evidence_text': sentence})


def widen_status_evidence(value: Understanding, source: str, entries: list[dict] | None = None) -> Understanding:
    """G8.2: read a usage status from the medication's whole sentence when the model quoted only its name.

    "Tôi đã ngừng uống X rồi" or "… hiện tôi vẫn đang uống X" with evidence "X" loses the status: the first was
    refused, the second left X recorded as stopped. The evidence becomes the complete sentence (the user's own
    text, never a rewrite) only if that sentence is about this one medication, and either a stop phrase directly
    governs the name, or X is recorded as stopped/unclear and the sentence states current or resumed use. The
    conservative status rules (usage_status_issue) then read the whole sentence, so mixed or doubtful wording is
    still flagged and asked, never decided here.
    """
    if len(value.medications) != 1:
        return value.model_copy(update={'medications': [_widen_own_sentence(m, value.medications, source)
                                                        for m in value.medications]})
    [med] = value.medications
    if not med.name_raw:
        med = _name_from_status(med, entries)
        value = value.model_copy(update={'medications': [med]})
    start = source.find(med.evidence_text)
    if not med.name_raw or start < 0:
        return value
    end = start + len(med.evidence_text)
    left = max([m.end() for m in _SENTENCE_END.finditer(source) if m.end() <= start] + [0])
    right = min([m.start() for m in _SENTENCE_END.finditer(source) if m.start() >= end] + [len(source)])
    sentence = source[left:right].strip()
    if sentence == med.evidence_text or med.evidence_text not in sentence:
        return value
    before = status_fold(source[left:start])
    stops = [s for s in _negations(before) if not s[2]]
    governed = bool(stops) and _GOVERNS.match(before[stops[-1][1]:] + ' ') is not None
    recorded = [e for e in entries or [] if fold(e.get('name_raw') or '')]
    own = [e for e in recorded if fold(e['name_raw']).startswith(fold(med.name_raw).strip())
           or fold(med.name_raw).strip().startswith(fold(e['name_raw']))]
    halted = any(e.get('negation_raw') or 'negation_raw' in (e.get('uncertain_fields') or []) for e in own)
    others = any(e not in own and fold(e['name_raw']) in fold(sentence) for e in recorded)
    folded = status_fold(sentence)
    states_use = CURRENT_USE.search(folded) is not None or re.search(r'\b(?:uong|dung|xai) (?:tro )?lai\b', folded)
    if governed or (halted and not others and states_use):
        return value.model_copy(update={'medications': [med.model_copy(update={'evidence_text': sentence})]})
    return value


def validate_medication(med: Medication, source: str, decisions: list | None = None, index: int = 0,
                        others: tuple[Medication, ...] = ()) -> Medication:
    """Validate one medication field by field.

    Hard rejection (EvidenceError, the whole extraction is refused): evidence that is not the user's text,
    an identity or qualifier span absent from the evidence, an omitted or unsupported negation/uncertainty qualifier, grouped timing
    split apart, unknown uncertain fields. These say the output as a whole cannot be trusted.

    Field-level (recorded in ``decisions``, never silent): a verbatim span in the WRONG role. It is moved
    to the role the contract gives it when that role is unambiguous and free (frequency, dose, quantity,
    timing), and dropped otherwise. G8.6B: a dose, schedule, duration, quantity or instruction that is absent
    from this medication's evidence is dropped, reported with the medication's name and asked again; it is
    never kept, and never taken from another part of the message. Nothing is ever moved INTO an identity field (name, strength, form):
    identity fields are only kept or dropped, and a dropped one is asked again by the intake policy.
    The result is still an unconfirmed draft; confirmation stays explicit.
    """
    log = decisions if decisions is not None else []

    def note(field, action, reason, target=None):
        log.append({'medication': index, 'field': field, 'action': action, 'reason': reason,
                    **({'target': target} if target else {})})

    _present(med.evidence_text, source, "evidence_text")
    # An explicitly labelled, quoted name is a bounded source field. Keep its
    # complete content, even if inference splits off formulation words or copies
    # the quote delimiters. This never expands a name from reference knowledge.
    labels = list(re.finditer(
        rf'\b{_vietnamese_forms(("tên", "tên thuốc", "thuốc tên"))}\s*[:=]?\s*'
        r'(?:"([^"\n]+)"|“([^”\n]+)”)', med.evidence_text, re.I))
    if med.name_raw and len(labels) == 1:
        label = next(value for value in labels[0].groups() if value is not None)
        candidate = med.name_raw.strip('"“”')
        if candidate == label or label.startswith(candidate + ' '):
            med = med.model_copy(update={'name_raw': label})
    start = source.find(med.evidence_text)
    preceding = re.split(r"[;\n]", source[:start])[-1]
    if OWN_PREDICATE.match(fold(med.evidence_text)) or CONTRAST_TOPIC.match(fold(med.evidence_text)):
        # A qualifier inside an EARLIER medication's own evidence, which carries that qualifier itself,
        # belongs to that medication when this clause starts its own predicate ("Tôi chưa bao giờ dùng A,
        # giờ chỉ dùng B"). "Không dùng A, B 500mg" (no own predicate) still refuses B.
        for other in others:
            end = source.find(other.evidence_text) + len(other.evidence_text)
            if other.evidence_text in source and start - len(preceding) <= end <= start and \
                    (has_negation(other.evidence_text) or UNCERTAINTY.search(fold(other.evidence_text))):
                preceding = source[end:start]
    else:
        # G8.8: the same for a new SENTENCE that states current use, when the quotation starts at the name only:
        # "Tôi đã ngưng A rồi. Hiện còn dùng B" with evidence "B 20 mg". The words between are checked below.
        for other in others:
            end = source.find(other.evidence_text) + len(other.evidence_text)
            between = source[end:start]
            if other.evidence_text in source and start - len(preceding) <= end <= start and \
                    _SENTENCE_END.search(between) and CURRENT_USE.search(status_fold(between)) and \
                    (has_negation(other.evidence_text) or UNCERTAINTY.search(fold(other.evidence_text))):
                preceding = between
    if (has_negation(preceding) or UNCERTAINTY.search(fold(preceding))):
        raise EvidenceError("Evidence omitted preceding negation/uncertainty; include the full clause")
    evidence = med.evidence_text
    med = med.model_copy(deep=True)
    qualifiers = {"negation_raw": NEGATION, "uncertainty_raw": UNCERTAINTY}

    # 1. Grounding: every span is the user's own text. A span differing only by case/accents is rebound to
    #    the exact source span; a qualifier the model paraphrased is rebound to the source qualifier.
    for key in [k for k in Medication.model_fields if k.endswith("_raw")]:
        value = getattr(med, key)
        if key == 'strength_raw' and value and inside_a_number(value, evidence):
            raise EvidenceError("Unsupported source span: strength_raw")
        if value is None or (value in evidence and value.strip()):
            continue
        span = _source_span(value, evidence) if value.strip() else None
        reason = 'source_spelling'
        if span is None and key in qualifiers:
            span, reason = qualifier_marker(evidence, key), 'source_qualifier'
        if span is None and key in OPTIONAL_DETAILS:
            setattr(med, key, None)
            med.uncertain_fields = [f for f in med.uncertain_fields if f != key]
            note(key, 'dropped', 'not_in_source', target=med.name_raw)
            continue
        if span is None:
            raise EvidenceError(f"Unsupported source span: {key}")
        setattr(med, key, span)
        note(key, 'rebound', reason)
    for n, admin in enumerate(med.administrations):
        if admin.timing_raw and admin.timing_raw not in evidence and _source_span(admin.timing_raw, evidence) is None \
                and len(med.administrations) == 1 and (written := _timing_as_written(admin, evidence)):
            amounts = {fold(a.dose_raw) for a in written if a.dose_raw}
            if len(amounts) > 1 or (amounts and med.dose_raw and fold(med.dose_raw) not in amounts):
                med.dose_raw = None  # Each time has its own amount; one amount for all would be wrong.
            elif not amounts and admin.dose_raw and med.dose_raw is None:
                med.dose_raw = admin.dose_raw  # Checked below like any other amount.
            med.administrations = written
            note(f'administrations[{n}].timing_raw', 'rebound', 'timing_as_written')
            break
    retimed = set()  # Administrations that lost their timing group.
    for n, admin in enumerate(med.administrations):
        for key in ("timing_raw", "dose_raw"):
            value = getattr(admin, key)
            if value is None or (value in evidence and value.strip()):
                continue
            span = _source_span(value, evidence) if value.strip() else None
            if span is None:
                setattr(admin, key, None)
                if key == 'timing_raw':
                    admin.timing_slots_raw = []
                if admin.timing_raw is None:
                    retimed.add(n)
                note(f'administrations[{n}].{key}', 'dropped', 'not_in_source', target=med.name_raw)
                continue
            setattr(admin, key, span)
            note(f'administrations[{n}].{key}', 'rebound', 'source_spelling')

    def to_frequency(value, field):
        current = med.frequency_raw
        if current is not None and fold(value) in fold(current):
            note(field, 'reassigned', 'duplicate_frequency', 'frequency_raw')
        elif current is None or fold(current) in fold(value):
            med.frequency_raw = value
            note(field, 'reassigned', 'frequency_role', 'frequency_raw')
        elif (joined := _adjacent(current, value, evidence)) is not None:
            med.frequency_raw = joined
            note(field, 'reassigned', 'frequency_role', 'frequency_raw')
        else:
            note(field, 'dropped', 'second_frequency')

    def schedule_amount(value, field):
        """A value refused as a dose: a frequency count/phrase moves to frequency_raw, else it is dropped."""
        folded = fold(value).strip()
        if COUNT.fullmatch(folded) and med.frequency_raw and _adjacent(med.frequency_raw, value, evidence):
            to_frequency(_adjacent(med.frequency_raw, value, evidence), field)
        elif FREQUENCY_PHRASE.fullmatch(folded):
            to_frequency(value, field)
        else:
            return False
        return True

    # 2. Administrations: WHEN (timing) and HOW MUCH (dose) stay grouped.
    for n, admin in enumerate(med.administrations):
        if admin.timing_raw:
            folded = fold(admin.timing_raw).strip()
            if FREQUENCY_PHRASE.fullmatch(folded):
                to_frequency(admin.timing_raw, f'administrations[{n}].timing_raw')
                admin.timing_raw = None
                retimed.add(n)
            elif not TIMING.search(folded):
                note(f'administrations[{n}].timing_raw', 'dropped', 'invalid_timing_role')
                admin.timing_raw = None
                retimed.add(n)
        if admin.timing_raw and DAYPART.fullmatch(fold(admin.timing_raw)):
            if any(re.search(r"\b" + re.escape(fold(admin.timing_raw)) + r"\b", group.group())
                   for group in GROUPED_DAYPARTS.finditer(fold(evidence))):
                raise EvidenceError("Grouped timing evidence must be retained")
        if admin.dose_raw and not _dose_role(admin.dose_raw, evidence):
            if not schedule_amount(admin.dose_raw, f'administrations[{n}].dose_raw'):
                note(f'administrations[{n}].dose_raw', 'dropped', 'invalid_dose_role')
            admin.dose_raw = None
        expected_slots = timing_slots(admin.timing_raw)
        for slot in admin.timing_slots_raw:
            _present(slot, admin.timing_raw or "", "timing_slots_raw")
        if admin.timing_slots_raw and admin.timing_slots_raw != expected_slots:
            raise EvidenceError("Unsupported administration timing slots")
    if retimed:
        timed = [a for a in med.administrations if a.timing_raw]
        untimed = [(n, a) for n, a in enumerate(med.administrations) if not a.timing_raw and n in retimed and a.dose_raw]
        doses = {fold(a.dose_raw) for _, a in untimed}
        if untimed and not timed and len(doses) == 1 and (med.dose_raw is None or fold(med.dose_raw) in doses):
            med.dose_raw = med.dose_raw or untimed[0][1].dose_raw  # Same amount, now without a timing group.
        else:
            # A dose whose timing group was refused cannot be placed beside other timed groups.
            for n, _ in untimed:
                note(f'administrations[{n}].dose_raw', 'dropped', 'dose_without_timing_group')
        med.administrations = [a for n, a in enumerate(med.administrations)
                               if a.timing_raw or (n not in retimed and a.dose_raw)]

    # 3. Medication-level roles.
    if med.strength_raw:
        if re.search(r"\b(?:moi lan|lieu(?: dung)?)\s*[:=]?\s*$", _prefix(evidence, med.strength_raw)):
            # An explicitly administered amount ("mỗi lần 500mg") is a dose, never a strength.
            if med.dose_raw is None:
                med.dose_raw = med.strength_raw
                note('strength_raw', 'reassigned', 'administered_amount', 'dose_raw')
            else:
                note('strength_raw', 'dropped', 'administered_amount')
            med.strength_raw = None
        elif not STRENGTH.search(fold(med.strength_raw)):
            note('strength_raw', 'dropped', 'invalid_strength_role')
            med.strength_raw = None
    if med.quantity_raw:
        if re.search(r"(?:moi lan|lieu|uong)\s*[:=]?\s*$", _prefix(evidence, med.quantity_raw)):
            if med.dose_raw is None and DOSE.search(fold(med.quantity_raw)):
                med.dose_raw = med.quantity_raw
                note('quantity_raw', 'reassigned', 'administered_amount', 'dose_raw')
            else:
                note('quantity_raw', 'dropped', 'administered_amount')
            med.quantity_raw = None
        elif not QUANTITY.search(fold(med.quantity_raw)):
            note('quantity_raw', 'dropped', 'invalid_quantity_role')
            med.quantity_raw = None
    if med.dose_raw:
        value = med.dose_raw
        if re.search(r"(?:so luong|sl|cap|tong)\s*[:=]?\s*$", _prefix(evidence, value)):
            if med.quantity_raw is None and QUANTITY.search(fold(value)):
                med.quantity_raw = value
                note('dose_raw', 'reassigned', 'dispensed_quantity', 'quantity_raw')
            else:
                note('dose_raw', 'dropped', 'dispensed_quantity')
            med.dose_raw = None
        elif not _dose_role(value, evidence):
            if schedule_amount(value, 'dose_raw'):
                pass
            elif re.search(r"\b(?:hop|vi|chai|lo|tui)\b", fold(value)) and med.quantity_raw is None \
                    and QUANTITY.search(fold(value)):
                med.quantity_raw = value
                note('dose_raw', 'reassigned', 'package_quantity', 'quantity_raw')
            else:
                # A strength is never inferred from a refused dose: the intake policy asks for it.
                note('dose_raw', 'dropped', 'strength_or_package_as_dose')
            med.dose_raw = None
    if med.strength_raw and med.strength_raw == med.dose_raw:
        note('dose_raw', 'dropped', 'same_amount_as_strength')
        med.dose_raw = None
    if med.frequency_raw and not FREQUENCY.search(fold(med.frequency_raw)):
        if TIMING.search(fold(med.frequency_raw)) and not med.administrations:
            med.administrations = [Administration(timing_raw=med.frequency_raw)]
            note('frequency_raw', 'reassigned', 'timing_role', 'administrations[0].timing_raw')
        else:
            note('frequency_raw', 'dropped', 'invalid_frequency_role')
        med.frequency_raw = None
    if med.route_raw and TIMING.search(fold(med.route_raw)) and ONLY_TIMING.fullmatch(fold(med.route_raw).strip()):
        # Kept as a route it would contradict the registered one, and the time of use would be lost.
        when = fold(med.route_raw)
        if any(when in fold(a.timing_raw or '') for a in med.administrations) or when in fold(med.instructions_raw or ''):
            note('route_raw', 'reassigned', 'duplicate_timing', 'administrations')
        elif not med.administrations:
            med.administrations = [Administration(timing_raw=med.route_raw)]
            note('route_raw', 'reassigned', 'timing_role', 'administrations[0].timing_raw')
        elif med.instructions_raw is None:
            med.instructions_raw = med.route_raw
            note('route_raw', 'reassigned', 'timing_role', 'instructions_raw')
        else:
            note('instructions_raw', 'dropped', 'timing_as_route')
        med.route_raw = None
        med.uncertain_fields = [f for f in med.uncertain_fields if f != 'route_raw']
    if med.duration_raw and not re.search(r"\b(?:ngay|tuan|thang|nam)\b", fold(med.duration_raw)):
        note('duration_raw', 'dropped', 'invalid_duration_role')
        med.duration_raw = None
    if med.dosage_form_raw and fold(med.dosage_form_raw).strip() in DOSE_UNIT_WORDS:
        # "1 viên" counts units of a dose; a bare unit that only ever follows a number is not a stated form.
        word = fold(med.dosage_form_raw).strip()
        hits = list(re.finditer(rf'\b{re.escape(word)}\b', fold(evidence)))
        if hits and all(_NUMBER_BEFORE.search(fold(evidence)[:hit.start()]) for hit in hits):
            note('dosage_form_raw', 'dropped', 'form_from_dose_unit')
            med.dosage_form_raw = None
    allowed = set(Medication.model_fields) - {"uncertain_fields", "evidence_text"}
    if not set(med.uncertain_fields) <= allowed:
        raise EvidenceError("Unknown uncertain field")
    result = med
    # Preserve a single explicit raw duration if inference omitted it. Use only
    # this medication's grounded clause, as for timing/negation projections;
    # alternatives and ranges remain unknown instead of choosing one duration.
    durations = list(DURATION.finditer(fold(evidence)))
    if result.duration_raw is None and len(durations) == 1:
        tail = fold(evidence)[durations[0].end():]
        if not re.match(r'\s*(?:hoac\b|den\b|[-–])', tail):
            result.duration_raw = raw_marker(evidence, DURATION)
    # Likewise preserve a single explicit frequency/interval phrase that inference omitted (same rule).
    frequencies = list(FREQUENCY_PROJECTION.finditer(fold(evidence)))
    if result.frequency_raw is None and len(frequencies) == 1 and not any(
            frequencies[0].group() in fold(a.timing_raw or '') for a in result.administrations):
        result.frequency_raw = raw_marker(evidence, FREQUENCY_PROJECTION)
        note('frequency_raw', 'projected', 'single_source_frequency')
    for admin in result.administrations:
        admin.timing_slots_raw = timing_slots(admin.timing_raw)
    for key in qualifiers:
        marker = qualifier_marker(evidence, key)
        if marker and getattr(result, key) is None:
            setattr(result, key, marker)
        if getattr(result, key) and not qualifier_marker(getattr(result, key), key):
            if not marker:
                raise EvidenceError(f"Unsupported {key}")
            setattr(result, key, marker)  # The qualifier is kept, as the source states it.
            note(key, 'rebound', 'source_qualifier')
    status_issue = usage_status_issue(result, source, others)
    if status_issue:
        # G6.4: never record an unclear status as stopped; flag it and ask (see usage_status_issue).
        result.negation_raw = None
        if 'negation_raw' not in result.uncertain_fields:
            result.uncertain_fields = [*result.uncertain_fields, 'negation_raw']
        note('negation_raw', 'flagged', status_issue, target=result.name_raw)
    if not result.uncertainty_raw:
        # G0.3: uncertainty qualifies a stated value. With no uncertainty wording in the source, a field the
        # model marks uncertain while leaving it empty carries nothing to doubt (it is MISSING and still asked);
        # a stated value marked uncertain is kept, so the model can still add caution, never remove it.
        empty = [key for key in result.uncertain_fields if getattr(result, key) in (None, [], '')
                 and not (key == 'negation_raw' and status_issue)]
        if empty:
            result.uncertain_fields = [key for key in result.uncertain_fields if key not in empty]
            note('uncertain_fields', 'cleared', 'uncertain_without_value')
    if result.uncertainty_raw:
        # Model annotations may add uncertainty, but must never suppress the
        # backend's conservative flags by returning a nonempty, incomplete list.
        result.uncertain_fields = list(dict.fromkeys(result.uncertain_fields + [
            key for key in ("name_raw", "strength_raw", "dose_raw")
            if getattr(result, key) is not None
        ]))
    return result


_TRAILING_LINK = re.compile(r'(?:[\s,;:]+|\b(?:và|với|cùng|kèm|theo|ngoài ra|còn|va|voi|cung|kem|ngoai ra|con)\b)+$', re.I)


def _raw_values(med: Medication) -> list[str]:
    raw = [v for k, v in med.model_dump().items() if k.endswith('_raw') and v is not None]
    return raw + [v for admin in med.administrations for v in (admin.timing_raw, admin.dose_raw) if v is not None]


def _narrow_contained(meds: list[Medication]) -> list[Medication]:
    """G0.3, narrowing only: 'A 5mg, ngày 2 lần, với B 50mg, mỗi sáng'. When A's span ends with B's own
    complete span, A's evidence ends where B's begins (minus the linking words). Applied only if every raw
    field of A lies in that head and B's name does not; otherwise the overlap is refused as before.
    G8.6B: repeated while it narrows, because 'A, B' + 'B và C' + 'C' frees B first and A only after that."""
    for _ in meds:
        narrowed = _narrow_once(meds)
        if narrowed == meds:
            break
        meds = narrowed
    return meds


def _narrow_once(meds: list[Medication]) -> list[Medication]:
    result = list(meds)
    for i, med in enumerate(meds):
        inner = [o for j, o in enumerate(meds) if j != i and o.evidence_text != med.evidence_text
                 and med.evidence_text.endswith(o.evidence_text)]
        if len(inner) != 1 or not med.name_raw or not inner[0].name_raw:
            continue
        head = _TRAILING_LINK.sub('', med.evidence_text[:-len(inner[0].evidence_text)])
        if not head or fold(inner[0].name_raw) in fold(head) or any(v not in head for v in _raw_values(med)):
            continue
        result[i] = med.model_copy(update={'evidence_text': head})
    return result


# G8.2: the only words that may stand between one medicine's own details and the next medicine's name, or be left
# over among them. Anything else ("hoặc", "thay bằng", an unread amount) leaves the message to the refusal below.
_DETAIL_FILLER = re.compile(r'(?<!\w)(?:va|voi|cung|kem|them|con|moi|ngay|uong|dung|thuoc|loai|dang|ham luong|lan|vao|luc|buoi)(?!\w)')


def _split_shared_sentence(meds: list[Medication], source: str) -> list[Medication]:
    """G8.2, narrowing only: 'Hatacil 500, 500mg, sáng 1 viên và DOMESIM 20 mg, 20mg, tối 1 viên' quoted whole as the
    evidence of BOTH medicines. Each medicine keeps the part from its own name to the next name.

    Applied only when the attribution is explicit: every name occurs once, every raw field lies in its own part,
    either all medicines or none carry a dose/time (a single one may be shared), nothing but linking words is left
    unread before the next name, and the sentence holds no stop, previous-use, doubtful or alternative wording.
    Otherwise the output is returned as it is and refused as before."""
    shared = {m.evidence_text for m in meds}
    if len(shared) != 1 or any(not m.name_raw for m in meds):
        return meds
    [evidence] = shared
    folded = status_fold(evidence)
    if evidence not in source or _negations(folded) or any(
            p.search(folded) for p in (UNCERTAINTY, STATUS_QUESTION, PREVIOUS_USE)):
        return meds
    found = [[m.span() for m in re.finditer(rf'(?<!\w){re.escape(med.name_raw)}(?!\w)', evidence)] for med in meds]
    if any(len(spans) != 1 for spans in found) or len({bool(m.administrations or m.dose_raw or m.frequency_raw
                                                           or m.instructions_raw) for m in meds}) != 1:
        return meds
    order = sorted(range(len(meds)), key=lambda i: found[i][0])
    result = list(meds)
    for position, index in enumerate(order):
        med, (start, name_end) = meds[index], found[index][0]
        last = position + 1 == len(order)
        end = len(evidence) if last else found[order[position + 1]][0][0]
        if end < name_end:
            return meds  # One name inside the other.
        part = evidence[0 if position == 0 else start:end]
        part = part if last else _TRAILING_LINK.sub('', part)
        if any(value not in part for value in _raw_values(med)):
            return meds
        if not last:
            rest = evidence[name_end:end]
            for value in sorted(_raw_values(med), key=len, reverse=True):
                rest = rest.replace(value, ' ', 1)
            rest = re.sub(r'^\s*\d+(?:[.,]\d+)?(?![\w.,]*\w)', ' ', rest)  # The name's own number: "Hatacil 500,".
            if re.search(r'\w', _DETAIL_FILLER.sub(' ', fold(rest))):
                return meds
        result[index] = med.model_copy(update={'evidence_text': part})
    return result


def align_medication_evidence(value: Understanding, source: str) -> Understanding:
    """Narrow broad model evidence only to independently attributable clauses.

    Every named medication must belong to one distinct semicolon/newline clause.
    All supplied raw fields must already occur there and inside the original
    model span. Explicit shared scope requires restatement under the current
    single-span DTO; ambiguous names stay untouched for strict validation.
    """
    if len(value.medications) < 2:
        return value
    if SHARED_SCOPE.search(fold(source)):
        # Preserve the complete message in dialogue, but do not silently lose a
        # shared instruction if the model omitted it or assigned it to one drug.
        return value.model_copy(update={'ambiguous': True, 'medications': []})
    clauses = [part.strip() for part in re.split(r'[;\n]+', source) if part.strip()]
    if len(clauses) < 2:
        return value.model_copy(update={'medications': _split_shared_sentence(_narrow_contained(value.medications), source)})
    aligned, assigned = [], set()
    for med in value.medications:
        if not med.name_raw or med.evidence_text not in source:
            return value
        candidates = [i for i, clause in enumerate(clauses) if med.name_raw in clause]
        if len(candidates) != 1 or candidates[0] in assigned:
            return value
        index = candidates[0]
        clause = clauses[index]
        # Narrow only: never expand truncated evidence, fabricate source text,
        # erase an own-clause qualifier or discard an ungrounded raw field.
        if clause in med.evidence_text:
            bounded = clause
        elif med.evidence_text in clause:
            bounded = med.evidence_text  # Already bounded; the validator checks omitted qualifiers.
        else:
            return value
        raw = [v for k, v in med.model_dump().items() if k.endswith('_raw') and v is not None]
        raw += [v for admin in med.administrations for v in (admin.timing_raw, admin.dose_raw) if v is not None]
        if any(not field.strip() or field not in bounded for field in raw):
            return value
        assigned.add(index)
        aligned.append(med.model_copy(update={'evidence_text': bounded}))
    return value.model_copy(update={'medications': aligned})


def drop_restated_values(value: Understanding, source: str, recorded: list[dict] | None,
                         decisions: list | None = None) -> Understanding:
    """G6.2B: a reply about an existing draft entry may restate that entry's recorded values.

    Answering "Hàm lượng thuốc số 1 là bao nhiêu?" with "5mg", a model can repeat the recorded name
    ("Amlodipin") and even quote the earlier message as evidence, although the current message holds
    neither. Such a value is not new evidence about this turn: it is removed before validation, never
    moved or kept, so only the reply's own spans are validated and then merged into the entry by the
    dialogue manager exactly as for a reply without the restatement. Only exact (accent- and
    case-insensitive) equality with a field of a recorded entry counts, and only for a value absent
    from the current message; every other unsupported value still fails validation. A single
    medication whose evidence is not in the current message after this is anchored to the complete
    current message (the documented single-medication evidence rule); validation then checks it.

    Identity: every unsupported value of one medication must equal the same field of ONE recorded entry
    (never a name from one entry and a strength from another), and a name the current message does state
    must be that entry's name. Otherwise nothing is removed and validation refuses the output as before,
    so a value can never be carried from one medication to another.
    """
    if not recorded or not value.medications:
        return value
    raw_keys = [key for key in Medication.model_fields if key.endswith('_raw')]
    meds, log = [], []
    for index, med in enumerate(value.medications):
        unsupported = [key for key in raw_keys
                       if isinstance(getattr(med, key), str) and getattr(med, key).strip()
                       and getattr(med, key) not in source and _source_span(getattr(med, key), source) is None]
        owners = [entry for entry in recorded if unsupported
                  and all(fold(getattr(med, key)) == fold(entry.get(key) or '') for key in unsupported)
                  and (not med.name_raw or 'name_raw' in unsupported
                       or fold(med.name_raw) == fold(entry.get('name_raw') or ''))]
        updates = {}
        if owners:
            for key in unsupported:
                updates[key] = None
                log.append({'medication': index, 'field': key, 'action': 'restated', 'reason': 'recorded_value'})
        if updates:
            updates['uncertain_fields'] = [f for f in med.uncertain_fields if f not in updates]
            if len(value.medications) == 1 and med.evidence_text not in source and source.strip():
                updates['evidence_text'] = source
                log.append({'medication': index, 'field': 'evidence_text', 'action': 'anchored',
                            'reason': 'single_medication_current_message'})
            med = med.model_copy(update=updates)
        meds.append(med)
    if decisions is not None:
        decisions.extend(log)
    return value.model_copy(update={'medications': meds}) if log else value


# G6.4: dosage-form words a bare reply may consist of (the label's own wording; never normalized or mapped).
_FORM_WORDS = _vietnamese_forms((
    'viên nén', 'viên nang', 'viên nang cứng', 'viên nang mềm', 'viên sủi', 'viên nhai', 'viên ngậm',
    'viên bao phim', 'viên nén bao phim', 'viên bao đường', 'viên đặt', 'siro', 'si rô', 'hỗn dịch',
    'dung dịch', 'thuốc nước', 'thuốc bột', 'gói bột', 'thuốc cốm', 'cốm', 'kem', 'thuốc mỡ', 'gel',
    'thuốc nhỏ mắt', 'thuốc tiêm', 'ống tiêm', 'bút tiêm', 'miếng dán', 'thuốc xịt', 'bình xịt'))
DOSAGE_FORM_WORDS = _FORM_WORDS  # Shared with brand_names and corrections (G8.2).
_FORM_REPLY = re.compile(rf'^(?:(?:{_vietnamese_forms(("dạng", "dạng thuốc", "là"))})\s+)?({_FORM_WORDS})$', re.I)


def slot_reply(text: str, field: str) -> Understanding | None:
    """G6.4: a reply that is exactly the value asked for ("5mg" to the strength question, "dạng viên nén" to the
    form question) is that one span; no inference call is needed. Anything else (a second value, a name, a
    qualifier, a question, other words) returns None and goes to inference as before. The span is validated by
    validate_understanding exactly like an inferred one."""
    reply = text.strip().rstrip('.!')
    if not reply or len(reply) > 40 or has_negation(reply) or UNCERTAINTY.search(fold(reply)):
        return None
    span = None
    if field == 'strength_raw':
        matches = list(STRENGTH.finditer(reply))
        if len(matches) == 1 and matches[0].group() == reply and re.match(r'\d', reply):
            span = reply
    elif field == 'dosage_form_raw':
        match = _FORM_REPLY.match(reply)
        span = match.group(1) if match else None
    if span is None:
        return None
    try:
        return validate_understanding(Understanding(medications=[Medication(**{field: span}, evidence_text=reply)]), text)
    except EvidenceError:
        return None


def validate_understanding(value: Understanding, source: str, decisions: list | None = None) -> Understanding:
    """Validate an extraction; field-level role decisions are appended to ``decisions`` when given."""
    intents = []
    for candidate in value.intents:
        _present(candidate.evidence_text, source, "intent evidence")
        _present(candidate.record_request_raw, candidate.evidence_text, "record_request_raw")
        marker = record_request_marker(source) if candidate.record_request_raw else None
        if (marker and marker in candidate.evidence_text and candidate.record_request_raw != marker
                and fold(marker).startswith(fold(candidate.record_request_raw).strip())
                and len(fold(candidate.record_request_raw).strip()) >= 3):
            # G6.2B: a truncated copy of the source's own request marker ("Thêm" of "Thêm thuốc …") is
            # rebound to that marker, as paraphrased negation/uncertainty qualifiers are. A span that is
            # not the beginning of a real request marker is still refused below.
            candidate = candidate.model_copy(update={'record_request_raw': marker})
        intents.append(candidate)
        if candidate.record_request_raw:
            marker = record_request_marker(source)
            if (candidate.intent != Intent.ADD_MEDICATION or marker is None or
                    marker not in candidate.evidence_text or
                    record_request_marker(candidate.record_request_raw) is None):
                raise EvidenceError("Unsupported explicit record request")
    log, meds = [], []
    for index, med in enumerate(value.medications):
        others = tuple(m for m in value.medications if m is not med)
        checked = validate_medication(med, source, log, index, others)
        if not checked.administrations and all(v is None for k, v in checked.model_dump().items() if k.endswith('_raw')):
            # Evidence alone states nothing: never create an empty draft entry from it.
            log.append({'medication': index, 'field': 'medication', 'action': 'dropped', 'reason': 'empty_medication'})
            continue
        meds.append(checked)
    if len({m.evidence_text for m in meds}) != len(meds):
        raise EvidenceError("Duplicate medication evidence")
    spans = sorted((source.find(m.evidence_text), source.find(m.evidence_text) + len(m.evidence_text)) for m in meds)
    if any(a[1] > b[0] for a, b in zip(spans, spans[1:])):
        raise EvidenceError("Overlapping medication evidence; separate the medication clauses")
    if decisions is not None:
        decisions.extend(log)  # Only for an accepted extraction: a refused one records nothing.
    return value.model_copy(update={"medications": meds, "intents": intents})
