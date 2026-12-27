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


def check_coverage_shown(text, answers, coverage):
    # G9.4: the reply uses the words of the results page. An incomplete check must still say that it is incomplete:
    # which medicine was not covered, or (every check of the loaded DDInter subset is PARTIAL) that the source is not exhaustive.
    incomplete = coverage != 'ASSESSED' and any(words in text for words in (M.CHECK_INCOMPLETE.split('{')[0], M.CHECK_NOTHING_CHECKED, M.CHECK_NOT_SAFE))
    return (any(f.get('kind') == 'assessment_check' and f['coverage'] == coverage for f in facts(answers))
            and (M.ASSESSMENT_STATUS[coverage] in text or incomplete))


def issue_shown(text, answers, code):
    return any(code in item for answer in answers for item in answer.limitations) and M.ISSUES[code] in text
