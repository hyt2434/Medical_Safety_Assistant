"""Locate each extracted field on the page so the review screen can show it.

The parser keeps field values as literal OCR text. This module finds the OCR
words that produced each value and reports their box (in full normalized image
pixels) and their lowest word confidence. It never changes a value: a field
that cannot be located simply has no evidence, and the user still reviews it.
"""
from difflib import SequenceMatcher
import statistics

import numpy as np

from module1_intake.ocr.common.text_geometry import center

# Tesseract word confidence (0-100) below which a field is shown as unclear.
LOW_CONFIDENCE = 70
APPROXIMATE_RATIO = 0.8
FIELDS = ('name_raw', 'strength_raw', 'dosage_form_raw', 'dose_raw', 'quantity_raw', 'instructions_raw')


def _key(text):
    return ''.join(ch for ch in str(text).casefold() if ch.isalnum())


def _reading_order(words):
    """Row-wise order (top to bottom, then left to right) of words with text."""
    usable = [w for w in words if _key(w.get('text', '')) and w.get('bbox')]
    if not usable:
        return []
    height = statistics.median(max(1, w['bbox']['y1'] - w['bbox']['y0']) for w in usable)
    lines = []
    for word in sorted(usable, key=center):
        if lines and abs(center(word) - statistics.median(center(w) for w in lines[-1])) <= height * .5:
            lines[-1].append(word)
        else:
            lines.append([word])
    return [w for line in lines for w in sorted(line, key=lambda w: w['bbox']['x0'])]


def _inside(word, region):
    if not isinstance(region, dict) or not {'left', 'top', 'right', 'bottom'} <= region.keys():
        return False
    x = (word['bbox']['x0'] + word['bbox']['x1']) / 2
    return region['left'] <= x <= region['right'] and region['top'] <= center(word) <= region['bottom']


def _find(order, keys, value, start, end):
    """All (start, stop, exact) word windows in [start, end) that read as value."""
    target = _key(value)
    count = len(value.split())
    if not target or count == 0:
        return []
    exact, approximate = [], []
    for i in range(start, end):
        for length in range(max(1, count - 1), count + 2):
            j = i + length
            if j > end:
                break
            window = ''.join(keys[i:j])
            if window == target:
                exact.append((i, j, True))
            elif not exact:
                matcher = SequenceMatcher(None, window, target, autojunk=False)
                if matcher.real_quick_ratio() >= APPROXIMATE_RATIO and matcher.quick_ratio() >= APPROXIMATE_RATIO \
                        and matcher.ratio() >= APPROXIMATE_RATIO:
                    approximate.append((i, j, False, matcher.ratio()))
    if exact:
        return exact
    best = max((m[3] for m in approximate), default=0)
    return [m[:3] for m in approximate if m[3] == best]


def _pick(matches, order, regions):
    """First match, preferring one that lies inside the parser's own regions."""
    if not matches:
        return None
    inside = [m for m in matches if any(_inside(order[k], r) for r in regions for k in range(m[0], m[1]))]
    return (inside or matches)[0]


def _to_full(box, matrix):
    corners = np.array([[box[0], box[1], 1], [box[2], box[1], 1], [box[0], box[3], 1], [box[2], box[3], 1]], dtype=float)
    mapped = corners @ np.asarray(matrix, dtype=float).T
    return {'left': int(np.floor(mapped[:, 0].min())), 'top': int(np.floor(mapped[:, 1].min())),
            'right': int(np.ceil(mapped[:, 0].max())), 'bottom': int(np.ceil(mapped[:, 1].max()))}


def _evidence(order, match, matrix):
    words = order[match[0]:match[1]]
    box = (min(w['bbox']['x0'] for w in words), min(w['bbox']['y0'] for w in words),
           max(w['bbox']['x1'] for w in words), max(w['bbox']['y1'] for w in words))
    confidence = min(float(w.get('confidence') or 0) for w in words)
    return {'box': _to_full(box, matrix), 'min_confidence': round(confidence, 1),
            'low_confidence': confidence < LOW_CONFIDENCE, 'match': 'exact' if match[2] else 'approximate'}


def field_values(medication):
    values = {field: getattr(medication, field) for field in FIELDS}
    if medication.administrations:
        values['timing_raw'] = medication.administrations[0].timing_raw
    return {field: value for field, value in values.items() if value and str(value).strip()}


def attach_field_evidence(extraction, words, ocr_to_full):
    """Set medication.field_evidence for every medication of the extraction.

    Each medication is searched between its own name and the next medication's
    name (row-wise reading order), so a repeated value such as "1 viên" is taken
    from the right row. A field found only outside that span gets no evidence.
    """
    order = _reading_order(words or [])
    keys = [_key(w['text']) for w in order]
    medications = extraction.medications
    names, cursor = [], 0
    for medication in medications:
        regions = [r for r in (medication.product_region, medication.schedule_region) if r]
        match = _pick(_find(order, keys, medication.name_raw or '', cursor, len(order)), order, regions) \
            if medication.name_raw else None
        names.append(match)
        if match:
            cursor = match[1]
    for index, medication in enumerate(medications):
        name = names[index]
        if name is None:
            medication.field_evidence = {}
            continue
        following = next((m[0] for m in names[index + 1:] if m), len(order))
        regions = [r for r in (medication.product_region, medication.schedule_region) if r]
        evidence = {}
        for field, value in field_values(medication).items():
            match = name if field == 'name_raw' else _pick(_find(order, keys, str(value), name[0], following), order, regions)
            if match:
                evidence[field] = _evidence(order, match, ocr_to_full)
        medication.field_evidence = evidence
