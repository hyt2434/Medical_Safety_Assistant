"""G9.4: chat answers about a stored check. Templates over Module 3 results only; the words follow the results page (G9.3).

No model writes any of this. Severity is the stored one, an unknown reason is said to be unknown, and no answer advises to
stop a medicine, to change a dose or says that a combination is safe.
"""
from itertools import groupby

from . import messages_vi as M
from .findings import finding_text, kind

URGENT = frozenset({'CONTRAINDICATED', 'MAJOR', 'SOURCE_CONFLICT'})
_ONE_LINE = frozenset({'MODERATE', 'DUPLICATE_INGREDIENT', 'UNKNOWN', 'MINOR'})  # Several pairs of a level share a line.
MAX_PAIRS, MAX_REASONS = 6, 3


def level(finding):
    group = kind(finding)
    return M.LEVEL.get(group, M.LEVEL['OTHER'] if finding['finding_type'] != 'DDI' else M.LEVEL['UNKNOWN'])


def urgent(findings):
    return any(kind(f) in URGENT for f in findings)


def _pair(view, ids):
    return M.FINDING_JOIN.join(view.names[i] for i in view.names if i in ids)


def warning_lines(view, findings):
    """Every finding once; pairs of the same milder level together."""
    lines = []
    for group, items in groupby(findings, key=kind):
        items = list(items)
        if group in _ONE_LINE and len(items) > 1:
            pairs = '; '.join(dict.fromkeys(_pair(view, view.ids(f)) for f in items))
            lines.append(M.CHECK_GROUP.format(level=M.LEVEL.get(group, M.LEVEL['UNKNOWN']), count=len(items), pairs=pairs))
        else:
            lines += [finding_text(f) for f in items]
    return lines


def steps(findings):
    """What to do next, as the most important warning asks (the same words as the results page)."""
    if not findings:
        return [M.STEP_NO_CHANGE]
    return [M.STEP_URGENT if urgent(findings) else M.STEP_ASK, M.STEP_KEEP, *([M.STEP_115] if urgent(findings) else [])]


def nothing_checked(view):
    return bool(view.pairs) and all(status == 'UNASSESSED' for status in view.pairs.values())


def headline(view):
    serious = sum(kind(f) in URGENT for f in view.warnings)
    if serious:
        return M.CHECK_URGENT.format(count=serious)
    if view.warnings:
        return M.CHECK_WARNINGS.format(count=len(view.warnings))
    if nothing_checked(view):
        return M.CHECK_NOTHING_CHECKED
    return M.CHECK_NONE


def missing(view):
    """What the check could not cover. Always said: no warning is not the same as safe."""
    lines = [M.CHECK_INTERRUPTED] if view.interrupted else []
    gaps = [name for i, name in view.names.items() if i in view.gap_ids()]
    if gaps:
        lines.append(M.CHECK_INCOMPLETE.format(names=', '.join(gaps)))
    return [*lines, M.CHECK_NOT_SAFE]


def summary(view):
    """The whole result, right after the check and whenever it is asked for again."""
    return [headline(view), *warning_lines(view, view.warnings), M.STEPS_TITLE, *('• ' + s for s in steps(view.warnings)),
            *missing(view), M.ASSESSMENT_NOT_COVERED]


def _status_line(view, ids):
    pair = _pair(view, ids)
    found = view.about(ids)
    if found:
        return f'• {pair}: ' + ', '.join(dict.fromkeys(level(f) for f in found)).lower()
    return f'• {pair}: ' + (M.PAIR_SHORT_NONE if view.pairs.get(frozenset(ids)) == 'NO_RECORD_IN_LOADED_SUBSET' else M.PAIR_SHORT_UNCHECKED)


def danger(view, ids):
    """How serious it is, for the medicines asked about. A pair without a record is never called safe."""
    if len(ids) >= len(view.names):
        return summary(view)
    findings, lines = view.about(ids), []
    lines += warning_lines(view, findings)
    warned = {frozenset(view.ids(f)) for f in findings}
    rest = [p for p in view.pairs_of(ids) if p not in warned]
    none = [p for p in rest if view.pairs[p] == 'NO_RECORD_IN_LOADED_SUBSET']
    unchecked = [p for p in rest if p not in none]
    if none:
        lines.append(M.PAIR_NONE.format(pairs='; '.join(_pair(view, p) for p in none)))
    if unchecked:
        lines.append(M.PAIR_UNCHECKED.format(pairs='; '.join(_pair(view, p) for p in unchecked)))
    if set(ids) & view.gap_ids() and findings:
        lines.append(M.CHECK_INCOMPLETE.format(names=', '.join(view.names[i] for i in ids if i in view.gap_ids())))
    return [*lines, *steps(findings), M.CHECK_NOT_SAFE]


def _substance(medicine):
    return medicine['ingredient'] or medicine['source_name'] or medicine['name'] or M.FINDING_MEDICINE_UNKNOWN


def why(view, ids):
    """Which ingredients and which source. The reason itself is given only if the source gives one; DDInter's files do not."""
    findings = view.about(ids)
    if not findings:
        return danger(view, ids)
    lines, silent = [], False
    for f in findings[:MAX_REASONS]:  # The most important first.
        parts = M.FINDING_JOIN.join(M.INGREDIENT_IN.format(ingredient=_substance(m), name=m['name'] or M.FINDING_MEDICINE_UNKNOWN) for m in f['medicines'])
        if f['finding_type'] == 'DUPLICATE_INGREDIENT':
            lines.append(M.WHY_DUPLICATE.format(pair=_pair(view, view.ids(f)), ingredient=_substance(f['medicines'][0]) if f['medicines'] else ''))
        elif f['finding_type'] == 'SOURCE_CONFLICT':
            lines.append(M.WHY_CONFLICT.format(parts=parts))
            silent = True
        elif f['finding_type'] == 'DDI':
            lines.append(M.WHY_INTERACTION.format(parts=parts, level=M.SEVERITY.get(f['severity'], M.SEVERITY['UNKNOWN'])))
            silent = True
        else:
            lines.append(finding_text(f))
            silent = True
    more = [M.WHY_MORE.format(count=len(findings) - MAX_REASONS)] if len(findings) > MAX_REASONS else []
    return [*lines, *more, *([M.WHY_UNKNOWN] if silent else []), M.STEP_KEEP]


def which(view, findings):
    if not findings:
        return [headline(view), *missing(view)]
    lines = []
    for f in findings:
        medicines = M.FINDING_JOIN.join(M.MEDICINE_WITH.format(name=m['name'] or M.FINDING_MEDICINE_UNKNOWN, ingredient=_substance(m)) for m in f['medicines'])
        lines.append(f'• {medicines}: {level(f).lower()}')
    return [M.WHICH_TITLE, *dict.fromkeys(lines), M.WHICH_NOTE, M.STEP_KEEP]


def top(view):
    return [f for f in view.warnings if kind(f) == kind(view.warnings[0])]


def worst(view):
    if not view.warnings:
        return [headline(view), *missing(view)]
    highest = top(view)
    rest = len(view.warnings) - len(highest)
    return [M.WORST_TITLE, *warning_lines(view, highest), *steps(highest), *([M.WORST_REST.format(count=rest)] if rest else [])]


def next_steps(view):
    pairs = '; '.join(dict.fromkeys(_pair(view, view.ids(f)) for f in view.warnings if not urgent(view.warnings) or kind(f) in URGENT))
    return [*([M.NEXT_ABOUT.format(pairs=pairs)] if pairs else [headline(view)]), *('• ' + s for s in steps(view.warnings)), *([] if view.warnings else missing(view))]


def spacing(view, ids):
    pairs = '; '.join(dict.fromkeys(_pair(view, view.ids(f)) for f in view.about(ids)))
    return [M.SPACING_UNKNOWN.format(about=M.SPACING_ABOUT.format(pairs=pairs) if pairs else ''), M.STEP_KEEP]


def complete(view):
    total = len(view.pairs)
    count = lambda *statuses: sum(s in statuses for s in view.pairs.values())
    parts = [text.format(count=n) for text, n in ((M.COUNT_FOUND, count('INTERACTION_DETECTED')), (M.COUNT_CONFLICT, count('SOURCE_CONFLICT')),
             (M.COUNT_NONE, count('NO_RECORD_IN_LOADED_SUBSET')), (M.COUNT_UNCHECKED, count('UNASSESSED'))) if n]
    return [M.COMPLETE_TITLE.format(total=total, parts=', '.join(parts)), *missing(view), M.ASSESSMENT_NOT_COVERED]


def choose(view, pairs):
    """"Hai thuốc này" with more than two medicines: the pairs are named with what was found, so one look is enough."""
    shown = pairs[:MAX_PAIRS]
    return [M.WHICH_PAIR.format(names=', '.join(view.names.values())), *(_status_line(view, p) for p in shown),
            *([M.MORE_PAIRS.format(count=len(pairs) - len(shown))] if len(pairs) > len(shown) else []), M.CHECK_NOT_SAFE]
