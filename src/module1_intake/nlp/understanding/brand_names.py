"""G8.2: keep the brand name exactly as the user wrote it, including its strength number.

Many registered brands contain their strength ("Hatacil 500", "DOMESIM 20 mg"). The extraction model splits
that number off the name or copies the whole phrase into it, and the exact product can then not be found.
This step only re-reads the user's OWN text at the position of the extracted name: a longer or shorter span is
used when that literal span is a registered brand name. Nothing the user did not write is ever added, no
product is selected, and a number written once with its unit ("Prednisolon 10mg") stays the strength.
"""
import re
from typing import Callable

from ..models import Medication, Understanding
from .validation import DOSAGE_FORM_WORDS, STRENGTH, fold

_WORD = re.compile(r'\S+')
_MAX_WORDS = 8
_FORM = re.compile(rf'(?<!\w){DOSAGE_FORM_WORDS}(?!\w)', re.I)


def _squash(value: str) -> str:
    return re.sub(r'\s+', '', fold(value))


def _contains(text: str, strength: str) -> bool:
    return re.search(r'(?<!\d)(?<!\d[.,])' + re.escape(_squash(strength)), _squash(text)) is not None


def _only_details(rest: str, med: Medication) -> bool:
    """True when text after the brand consists only of a strength, a dosage form and separators."""
    value = STRENGTH.sub(' ', rest)
    if med.dosage_form_raw:
        value = value.replace(med.dosage_form_raw, ' ')
    value = _FORM.sub(' ', value)
    return re.fullmatch(r'[\s,;:()\-]*(?:dạng|dang|hàm lượng|ham luong)?[\s,;:()\-]*', value, re.I) is not None


def _cuts_an_amount(source: str, position: int) -> int | None:
    """Start of the amount ("500 mg") that a name ending at ``position`` would take the number of."""
    return next((m.start() for m in STRENGTH.finditer(source) if m.start() < position < m.end()), None)


def _literal_spans(source: str, start: int, limit: int) -> list[int]:
    """End offsets of 1..8 whole words from start; a comma, bracket or sentence end closes the name."""
    ends = []
    for match in _WORD.finditer(source, start, limit):
        word = match.group()
        bare = word.rstrip(',;:.!?)')
        if '(' in bare or re.search(r'[,;](?!\d)', bare):
            break
        if bare:
            ends.append(match.start() + len(bare))
        if bare != word or len(ends) == _MAX_WORDS:
            break
    return ends


def restore_brand_names(value: Understanding, source: str, known: Callable[[str], bool],
                        decisions: list | None = None) -> Understanding:
    """``known(text)`` says whether a literal span is a registered brand name."""
    meds = []
    for index, med in enumerate(value.medications):
        meds.append(_restore(med, index, value.medications, source, known, decisions))
    return value.model_copy(update={'medications': meds})


def _restore(med, index, meds, source, known, decisions):
    at = source.find(med.evidence_text)
    if not med.name_raw or at < 0 or med.name_raw not in med.evidence_text:
        return med
    start = at + med.evidence_text.find(med.name_raw)
    end = start + len(med.name_raw)
    evidence_end = at + len(med.evidence_text)
    if (amount := _cuts_an_amount(source, end)) and source[start:amount].strip():
        # "Klar 500" read from "Klar 500 mg": the number was written once, with its unit. It is the strength.
        name = source[start:amount].rstrip()
        return _renamed(med, index, source, at, start + len(name), name, decisions)
    others = [source.find(m.evidence_text) for m in meds if m is not med]
    limit = min([o for o in others if o >= end] + [len(source)])
    if known(med.name_raw) and not any(known(source[start:e]) for e in _literal_spans(source, start, limit) if e > end):
        return med
    for stop in sorted(_literal_spans(source, start, limit), reverse=True):
        name = source[start:stop]
        if stop == end or not known(name) or _cuts_an_amount(source, stop):
            continue
        if stop < end:
            if known(med.name_raw) or not _only_details(source[stop:end], med):
                continue
        if med.strength_raw and _contains(name, med.strength_raw) and not _contains(
                source[at:start] + ' ' + source[stop:max(evidence_end, stop)], med.strength_raw):
            continue  # Written once: it is the stated strength, not proof of a numbered brand.
        return _renamed(med, index, source, at, stop, name, decisions)
    # No registered brand here: "X 10mg, viên nén" copied whole still loses its trailing strength/form words.
    head, comma, rest = med.name_raw.partition(',')
    if comma and head.strip() and not rest[:1].isdigit() and _only_details(rest, med):
        return _renamed(med, index, source, at, start + len(head.rstrip()), head.rstrip(), decisions)
    return med


def _renamed(med, index, source, at, stop, name, decisions):
    updates = {'name_raw': name}
    if stop > at + len(med.evidence_text):
        updates['evidence_text'] = source[at:stop]
    amounts = list(STRENGTH.finditer(med.strength_raw or ''))
    lead = med.strength_raw[:amounts[0].start()] if len(amounts) == 1 else ''
    if re.fullmatch(r'\d+(?:[.,]\d+)?(?:\s*,\s*|\s+)', lead) and lead.strip(' ,') in name.split():
        updates['strength_raw'] = amounts[0].group()  # "500, 500mg", "250 250mg": the first number belongs to the name.
    if decisions is not None:
        decisions.append({'medication': index, 'field': 'name_raw', 'action': 'rebound',
                          'reason': 'name_as_written'})
    return med.model_copy(update=updates)
