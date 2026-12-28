"""D8 helpers: assert structured result fields plus the user-facing Vietnamese wording.

Replaces assertions on internal codes in display text (e.g. 'DDI (MAJOR)', 'coverage=PARTIAL').
Safety-relevant findings must still be visible to the user, so each helper checks both.
"""
from module1_intake.nlp.presentation import messages_vi as M


def facts(answers):
    return [fact for answer in answers for fact in answer.facts]


def finding_shown(text, answers, finding_type, severity=None):
    found = [f for f in facts(answers) if f.get('kind') == 'finding' and f['finding_type'] == finding_type
             and (severity is None or str(f['severity']).upper() == severity)]
    visible = M.FINDING_KINDS.get(finding_type, 'Phát hiện') in text and (severity is None or M.SEVERITY[severity] in text)
    return bool(found) and visible


def incomplete_shown(text, uncovered=()):
    """An incomplete check says so itself (G9.5). ``uncovered``: the medicines the check could not cover, as named in the list.

    When some medicine is not covered, the general line about DDInter is not enough: it stands under every result, so it
    proves nothing about this one. Each uncovered medicine must be named in the "chưa đầy đủ" line. Only a check that
    covered every medicine may rest on the general line."""
    if M.CHECK_INTERRUPTED in text or M.CHECK_NOTHING_CHECKED in text and not uncovered:
        return True
    start, end = M.CHECK_INCOMPLETE.split('{names}')
    lines = [line[line.index(start) + len(start):line.index(end)] for line in text.split('\n') if start in line and end in line]
    if uncovered:
        return bool(lines) and all(any(name in line for line in lines) for name in uncovered)
    return not lines and M.CHECK_NOT_SAFE in text  # A named gap the caller did not expect is a failure too.


def check_coverage_shown(text, answers, coverage, *, uncovered):
    """The stored coverage and what the user reads agree. The caller must say which medicines were not covered (or none)."""
    stored = any(f.get('kind') == 'assessment_check' and f['coverage'] == coverage for f in facts(answers))
    return stored and (M.ASSESSMENT_STATUS[coverage] in text or coverage != 'ASSESSED' and incomplete_shown(text, uncovered))


def issue_shown(text, answers, code):
    return any(code in item for answer in answers for item in answer.limitations) and M.ISSUES[code] in text
