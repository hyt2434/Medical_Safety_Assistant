"""G8.6 B1: check each medicine on its own when a message as a whole was refused.

The strict rules (validation.validate_understanding) stay as they are and always run first: what they accept is
returned unchanged. Only a refused extraction comes here. Every medicine is then read from the user's own words
beside its own name:

- a medicine that passes the same rules alone is kept;
- a detail that is not in its own words (strength, form, route, dose, time...) is left out and asked again. It is
  never taken from another medicine, never completed from the catalog and never kept because the model said so;
- a medicine that cannot be read is reported as ``unread``: the dialogue names it and blocks confirmation until
  the user writes it again or says it is not needed. It never disappears without a word.

Sentences with stopped, former, doubtful, alternative or replaced medicines are not divided: which medicine such a
word belongs to cannot be read from positions alone, so they are refused as before.
"""
from difflib import SequenceMatcher
import re

from ..models import Medication, Understanding
from .validation import (DAYPART, DOSAGE_FORM_WORDS, DOSE, EvidenceError, FREQUENCY_PROJECTION, PREVIOUS_USE,
                         QUANTITY, SHARED_SCOPE, STATUS_QUESTION, STRENGTH, UNCERTAINTY, _DETAIL_FILLER, _TRAILING_LINK, inside_a_number,
                         _negations, _raw_values, _source_span, align_medication_evidence, fold, record_request_marker, status_fold,
                         validate_medication, validate_understanding)

ASKED_AGAIN = ('strength_raw', 'dosage_form_raw', 'route_raw')
_CHOICE = re.compile(r'\b(?:hoac|hay|thay|thay bang|doi|chuyen|nham|khong phai|chu khong|hon la)\b')
_FORM = re.compile(rf'(?<!\w){DOSAGE_FORM_WORDS}(?!\w)', re.I)
_WORD = re.compile(r'[^\W_][\w\-]*')
_MAX_UNREAD_TEXT = 80


def _names(med, region):
    return [m.span() for m in re.finditer(rf'(?<!\w){re.escape(med.name_raw)}(?!\w)', region)] if med.name_raw else []


def _name_as_written(med: Medication, meds, source: str, known) -> Medication:
    """The registered name the user wrote where the model misspelled it ("Militur" for the user's "Milurit").

    Only the user's own word is used, and only when it is the single registered name left in this medicine's words."""
    if known is None or not med.name_raw or _source_span(med.name_raw, source) or med.evidence_text not in source:
        return med
    others = {fold(m.name_raw) for m in meds if m is not med and m.name_raw}
    size, words, found = len(med.name_raw.split()), list(re.finditer(r'\S+', med.evidence_text)), set()
    for i in range(len(words) - size + 1):
        span = med.evidence_text[words[i].start():words[i + size - 1].end()].strip(' ,;:.()')
        if len(span) >= 4 and fold(span) not in others and known(span):
            found.add(span)
    if len(found) != 1:
        return med
    [span] = found
    ours, theirs = fold(med.name_raw), fold(span)
    if ours[0] != theirs[0] or sorted(ours) != sorted(theirs) and SequenceMatcher(None, ours, theirs).ratio() < .8:
        return med
    return med.model_copy(update={'name_raw': span})


def _groups(meds, source):
    """Indexes of medicines whose quoted words overlap, as lists; a medicine alone in its words is not listed."""
    spans = sorted((source.find(m.evidence_text), source.find(m.evidence_text) + len(m.evidence_text), i)
                   for i, m in enumerate(meds) if m.evidence_text and m.evidence_text in source)
    groups, end = [], -1
    for start, stop, index in spans:
        if groups and start < end:
            groups[-1].append(index)
        else:
            groups.append([index])
        end = max(end, stop)
    return [g for g in groups if len(g) > 1]


def _left_over(med, part):
    """What the model did not report among one medicine's own words: (detail fields, other words)."""
    name = _names(med, part)
    rest = part[name[0][1]:] if name else part
    rest = re.sub(r'^\s*\d+(?:[.,]\d+)?(?![\w.,]*\w)', ' ', rest)  # The name's own number: "Hatacil 500,".
    for value in sorted(_raw_values(med), key=len, reverse=True):
        # Repeated words of one value ("Concor 5mg 5mg") say nothing new; a schedule is counted once.
        rest = rest.replace(value, ' ') if value in (med.strength_raw, med.dosage_form_raw) else rest.replace(value, ' ', 1)
    fields = []
    for field, pattern in (('strength_raw', STRENGTH), ('dosage_form_raw', _FORM)):
        if pattern.search(rest):
            fields.append(field)
            rest = pattern.sub(' ', rest)
    text = fold(rest)
    for field, pattern in (('frequency_raw', FREQUENCY_PROJECTION), ('dose_raw', DOSE), ('quantity_raw', QUANTITY),
                           ('timing_raw', re.compile(DAYPART.pattern + r'|\b(?:truoc|sau|trong|khi) (?:an|bua an|ngu)\b'))):
        if pattern.search(text):
            fields.append(field)
            text = pattern.sub(' ', text)
    return fields, _WORD.findall(_DETAIL_FILLER.sub(' ', text))


def _divide(meds, source, decisions):
    """Give each medicine of an overlapping quotation the part from its own name to the next name.

    Returns the medicines with their own words; a group that cannot be divided keeps its quotation, and is refused
    by the overlap rule."""
    result = list(meds)
    for group in _groups(meds, source):
        start = min(source.find(meds[i].evidence_text) for i in group)
        end = max(source.find(meds[i].evidence_text) + len(meds[i].evidence_text) for i in group)
        region = source[start:end]
        folded = status_fold(region)
        found = {i: _names(meds[i], region) for i in group}
        if any(len(spans) != 1 for spans in found.values()) or _negations(folded) or any(
                p.search(folded) for p in (UNCERTAINTY, STATUS_QUESTION, PREVIOUS_USE)):
            continue
        order = sorted(group, key=lambda i: found[i][0])
        parts = {}
        for position, index in enumerate(order):
            last = position + 1 == len(order)
            stop = len(region) if last else found[order[position + 1]][0][0]
            part = region[0 if position == 0 else found[index][0][0]:stop]
            parts[index] = part if last else _TRAILING_LINK.sub('', part)
        if any(found[a][0][1] > found[b][0][0] for a, b in zip(order, order[1:])) or any(
                _CHOICE.search(fold(region[found[a][0][1]:found[b][0][0]])) for a, b in zip(order, order[1:])):
            continue
        for index, part in parts.items():
            result[index] = meds[index].model_copy(update={'evidence_text': part})
        # A schedule written once at the end may be meant for every medicine: never copied, always said.
        scheduled = {i: bool(DOSE.search(fold(parts[i])) or FREQUENCY_PROJECTION.search(fold(parts[i]))) for i in order}
        if any(scheduled.values()):
            for index in order:
                if not scheduled[index]:
                    decisions.append(_missing(index, 'dose_raw', meds[index].name_raw))
    return result


def _missing(index, field, name):
    return {'medication': index, 'field': field, 'action': 'dropped', 'reason': 'not_in_source', 'target': name}


def _own_details(med, index, decisions):
    """Leave out (and ask again) identity details that are not in this medicine's own words."""
    updates = {}
    for field in ASKED_AGAIN:
        value = getattr(med, field)
        if value is not None and (not value.strip() or _source_span(value, med.evidence_text) is None
                                  or field == 'strength_raw' and inside_a_number(value, med.evidence_text)):
            updates[field] = None
            decisions.append(_missing(index, field, med.name_raw))
    if updates:
        updates['uncertain_fields'] = [f for f in med.uncertain_fields if f not in updates]
    return med.model_copy(update=updates) if updates else med


def _unread(med, meds, source):
    """The user's own words for a medicine that could not be read; '' when the model quoted something else."""
    name = _source_span(med.name_raw, source) if med.name_raw else None
    if name is None:
        text = med.evidence_text if med.evidence_text in source and not any(
            m is not med and m.evidence_text and (m.evidence_text in med.evidence_text or med.evidence_text in m.evidence_text)
            for m in meds) else ''
    else:
        start = source.find(name)
        after = [at for m in meds if m is not med and m.name_raw and (at := source.find(m.name_raw)) > start]
        stop = min(after + [m.start() for m in re.finditer(r'[;\n]', source) if m.start() > start] + [len(source)])
        text = _TRAILING_LINK.sub('', source[start:stop])
    return text if len(text) <= _MAX_UNREAD_TEXT else text[:_MAX_UNREAD_TEXT].rsplit(' ', 1)[0] + '…'


def validate_each(value: Understanding, source: str, decisions: list, known=None) -> Understanding:
    """Strict rules first; if they refuse, medicine by medicine. Raises EvidenceError when nothing can be kept.

    ``value`` has already been through align_medication_evidence. ``known(name)`` says whether a name is registered."""
    log = []
    try:
        accepted = validate_understanding(value, source, log)
    except EvidenceError as refusal:
        value, relabelled = _without_unknown_request(value, source)
        try:
            if not relabelled:
                raise refusal
            log = []
            accepted = validate_understanding(value, source, log)
        except EvidenceError as refusal:
            if SHARED_SCOPE.search(fold(source)):
                raise
            accepted, log = _each(value, source, known, refusal)
    decisions.extend(log)
    return accepted


def _without_unknown_request(value, source):
    """(extraction, changed): leave out a request phrase of the user that is not one of the known ones.

    "Nhờ ghi giúp" is the user's own text but no recognized request prefix. The field authorizes nothing, and
    routing.complete_intents sets it again from the source, so it is no reason to refuse the medicines. A phrase
    that is not in the message at all is still refused."""
    intents = [c.model_copy(update={'record_request_raw': None})
               if c.record_request_raw and c.record_request_raw.strip() and c.record_request_raw in source
               and c.record_request_raw in c.evidence_text and record_request_marker(c.record_request_raw) is None
               else c for c in value.intents]
    return value.model_copy(update={'intents': intents}), intents != list(value.intents)


def _each(value, source, known, refusal):
    head = validate_understanding(value.model_copy(update={'medications': []}), source)  # Intents stay strict.
    meds = [_name_as_written(m, value.medications, source, known) for m in value.medications]
    notes = []
    quoted = align_medication_evidence(value.model_copy(update={'medications': meds}), source).medications
    quoted = _divide(quoted, source, notes)
    crowded = {i for group in _groups(quoted, source) for i in group}
    kept, unread = [], []
    for index, med in enumerate(quoted):
        own = [n for n in notes if n['medication'] == index]
        others = tuple(m for m in quoted if m is not med)
        try:
            if index in crowded or not med.name_raw:
                raise EvidenceError('Overlapping or unnamed medication evidence')
            med = validate_medication(_own_details(med, index, own), source, own, index, others)
            if med.evidence_text != value.medications[index].evidence_text:
                left, words = _left_over(med, med.evidence_text)
                if any(w[0].isupper() for w in _WORD.findall(_after_name(med)) if fold(w) in words):
                    raise EvidenceError('Another name stands among the words of this medicine')
                named = {n['field'].split('.')[-1] for n in own if n['action'] == 'dropped'}
                own += [_missing(index, f, med.name_raw) for f in [*left, *(['instructions_raw'] if words else [])]
                        if f not in named]
        except EvidenceError:
            unread.append(med)
            continue
        kept.append((med, own))
    if not kept:
        raise refusal
    log = [{**note, 'medication': position} for position, (_, own) in enumerate(kept) for note in own]
    log += [{'medication': None, 'field': 'medication', 'action': 'unread', 'reason': 'not_readable',
             'target': _unread(med, quoted, source)} for med in unread]
    return head.model_copy(update={'medications': [m for m, _ in kept]}), log


# -- Which waiting medicine has been written again (G8.8) --------------------------------------------------------
_NUMBER = re.compile(r'\d+(?:[.,]\d+)?')
_LEAD_WORDS = frozenset('toi minh ba me bo ong bac anh con hien dang van uong dung su xai ghi '
                        'nhap them luu va voi cung thuoc ten la mot loai nua'.split())


def _identity(name):
    """Name words without numbers, their units and a bracketed ingredient: "Klar 500" -> ['klar']."""
    value = STRENGTH.sub(' ', re.sub(r'\([^()]*\)', ' ', name))
    return [w for w in re.findall(r'[^\W_]+', fold(value)) if not w.isdigit()]


def _numbers(*texts):
    return {n.replace(',', '.') for text in texts if text for n in _NUMBER.findall(text)}


def is_written_again(waiting: str, med, *, answering=False) -> bool:
    """``med`` is the medicine the user's words ``waiting`` are about, so the question about it is settled.

    The whole name must be the same and no stated number may disagree: "Panadol" never settles "Panadol Extra",
    and "Stavid 10mg" never settles "Stavid 20mg". Only a direct answer to the question about ``waiting``
    (``answering``) may also correct its strength, or a name misspelled by a letter or two. Anything else stays
    open until the user says it is not needed."""
    if not waiting or not med.name_raw:
        return False
    cut = min([m.start() for m in (STRENGTH.search(waiting), _FORM.search(waiting)) if m] + [len(waiting)])
    ours, theirs = _identity(waiting[:cut]), _identity(med.name_raw)
    while len(ours) > len(theirs) and ours[0] in _LEAD_WORDS:
        ours = ours[1:]
    if not theirs or not ours:
        return False
    stated = [m.group() for m in STRENGTH.finditer(waiting)]
    here, there = _numbers(_name_part(waiting, cut), *stated), _numbers(med.name_raw, med.strength_raw)
    agree = not here or not there or here <= there or there <= here
    form, own = _FORM.search(waiting), fold(med.dosage_form_raw or '').strip()
    if form and own:  # "viên" and "viên nén" agree, "viên nén" and "viên nang" do not.
        written = fold(form.group()).strip()
        agree = agree and (f' {written} ' in f' {own} ' or f' {own} ' in f' {written} ')
    if ours == theirs:
        return agree or answering
    a, b = ''.join(ours), ''.join(theirs)
    return (answering and agree and len(ours) == len(theirs) and a[0] == b[0]
            and SequenceMatcher(None, a, b).ratio() >= .8)


def _name_part(text, cut):
    return re.sub(r'\([^()]*\)', ' ', text[:cut])


def merge_waiting(texts) -> list[str]:
    """One line per medicine: "X 20mg" adds nothing beside "X 20mg viên nén"."""
    unique = list(dict.fromkeys(texts))
    return [t for t in unique if not (t and any(o is not t and len(o) > len(t) and re.match(
        re.escape(fold(t).strip()) + r'(?!\w)', fold(o).strip()) for o in unique))]


def _after_name(med):
    name = _names(med, med.evidence_text)
    return med.evidence_text[name[0][1]:] if name else ''


def unread_names(source: str, meds, recorded, known) -> list[str]:
    """Registered names the user wrote, with a strength right after them, that the model left out altogether.

    A name inside brackets (an ingredient), a name already recorded and a word of a medicine that was read do not
    count. The strength is required: many ordinary words are also registered names."""
    masked = re.sub(r'\([^()]*\)', lambda m: ' ' * len(m.group()), source)
    for med in meds:
        # Only this medicine's own words are taken out: "Panadol" read here must not hide "Panadol Extra 500mg".
        at = max(source.find(med.evidence_text), 0)
        for text in dict.fromkeys(filter(None, (med.name_raw, *_raw_values(med)))):
            start = masked.find(text, at)
            start = masked.find(text) if start < 0 else start
            if start >= 0:
                masked = masked[:start] + ' ' * len(text) + masked[start + len(text):]
    seen = [*meds, *(Medication(name_raw=r.get('name_raw'), strength_raw=r.get('strength_raw'), evidence_text=r.get('name_raw'))
                     for r in recorded or [] if r.get('name_raw'))]
    names = []
    for amount in STRENGTH.finditer(masked):
        words = list(re.finditer(r'\S+', masked[:amount.start()]))[-4:]
        for i in range(len(words)):
            start = words[i].start()
            span = source[start:amount.start()].strip(' ,;:.')
            if len(span) >= 4 and '\n' not in span and known(span):
                if not any(is_written_again(source[start:amount.end()], med) for med in seen):
                    names.append(source[start:amount.end()])
                break
    return list(dict.fromkeys(names))
