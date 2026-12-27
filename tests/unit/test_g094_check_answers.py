"""G9.4: the answers about a stored check are templates over Module 3 results; nothing is graded, explained or advised beyond them."""
import itertools

import pytest

from module1_intake.nlp.presentation import check_answers as answers, messages_vi as M
from module1_intake.nlp.qa_pipeline.assessment_view import AssessmentView

NAMES = {'1': 'Alphaxon', '2': 'Betamin', '3': 'Gammaril'}
FORBIDDEN = ('an toàn khi dùng chung nhé', 'hãy ngừng', 'nên ngừng', 'ngừng uống', 'giảm liều', 'tăng liều', 'nguy hiểm tính mạng')


def finding(kind, severity, *ids, ingredient='chất {}'):
    return {'id': '-'.join((kind, *ids)), 'finding_type': kind, 'severity': severity, 'evidence': {'x': 1},
            'medicines': [{'entry_version_id': i, 'name': NAMES[i], 'ingredient': ingredient.format(i), 'source_name': None} for i in ids]}


def view(warnings=(), gaps=(), *, pairs=None, names=NAMES, status='COMPLETED'):
    every = {frozenset(p): 'NO_RECORD_IN_LOADED_SUBSET' for p in itertools.combinations(names, 2)}
    every.update({frozenset(m['entry_version_id'] for m in f['medicines']): 'INTERACTION_DETECTED' for f in warnings if f['finding_type'] == 'DDI'})
    checks = {k: {'execution': 'COMPLETED'} for k in ('ddi', 'duplicate_ingredient')}
    return AssessmentView({'execution_status': status, 'check_results': checks}, dict(names), tuple(warnings), tuple(gaps), every | (pairs or {}))


MAJOR, UNKNOWN, OTHER_UNKNOWN = finding('DDI', 'MAJOR', '1', '2'), finding('DDI', 'UNKNOWN', '1', '3'), finding('DDI', 'UNKNOWN', '2', '3')
DUPLICATE, CONFLICT = finding('DUPLICATE_INGREDIENT', 'UNKNOWN', '1', '2', ingredient='paracetamol'), finding('SOURCE_CONFLICT', 'UNKNOWN', '1', '2')
GAP = finding('UNRESOLVED', 'UNKNOWN', '3')


def text(lines):
    return '\n'.join(lines)


def test_the_summary_counts_urgent_warnings_first_and_groups_the_unrated_ones():
    lines = answers.summary(view([MAJOR, UNKNOWN, OTHER_UNKNOWN]))
    assert lines[0] == M.CHECK_URGENT.format(count=1)
    assert 'nghiêm trọng' in lines[1] and lines[2] == M.CHECK_GROUP.format(level='Chưa rõ mức độ', count=2, pairs='Alphaxon và Gammaril; Betamin và Gammaril')
    assert '• ' + M.STEP_URGENT in lines and '• ' + M.STEP_115 in lines and M.CHECK_NOT_SAFE in lines


def test_no_warning_is_never_called_safe():
    lines = answers.summary(view())
    assert lines[0] == M.CHECK_NONE and M.CHECK_NOT_SAFE in lines and '• ' + M.STEP_NO_CHANGE in lines
    pair = answers.danger(view(), ['1', '2'])
    assert pair[0] == M.PAIR_NONE.format(pairs='Alphaxon và Betamin') and M.CHECK_NOT_SAFE in pair


def test_an_incomplete_an_unchecked_and_an_interrupted_check_say_so():
    unchecked = {frozenset(p): 'UNASSESSED' for p in (('1', '3'), ('2', '3'))}
    lines = answers.summary(view([MAJOR], [GAP], pairs=unchecked))
    assert M.CHECK_INCOMPLETE.format(names='Gammaril') in lines
    assert answers.danger(view([MAJOR], [GAP], pairs=unchecked), ['1', '3'])[0] == M.PAIR_UNCHECKED.format(pairs='Alphaxon và Gammaril')
    nothing = view([], [GAP], pairs={frozenset(p): 'UNASSESSED' for p in itertools.combinations(NAMES, 2)})
    assert answers.headline(nothing) == M.CHECK_NOTHING_CHECKED and answers.nothing_checked(nothing)
    assert M.CHECK_INTERRUPTED in answers.summary(view([MAJOR], status='FAILED'))


def test_why_names_the_ingredients_and_admits_that_the_reason_is_unknown():
    lines = answers.why(view([MAJOR]), ['1', '2'])
    assert 'chất 1 (trong Alphaxon)' in lines[0] and 'nghiêm trọng' in lines[0] and M.WHY_UNKNOWN in lines
    assert 'chưa rõ' in answers.why(view([UNKNOWN]), ['1', '3'])[0]
    same = answers.why(view([DUPLICATE]), ['1', '2'])
    assert 'paracetamol' in same[0] and M.WHY_UNKNOWN not in same  # The shared ingredient is the reason.
    assert M.WHY_UNKNOWN in answers.why(view([CONFLICT]), ['1', '2'])
    assert answers.why(view(), ['1', '2'])[0].startswith('DDInter không có bản ghi')


def test_no_single_medicine_is_blamed():
    lines = answers.which(view([MAJOR, UNKNOWN]), (MAJOR, UNKNOWN))
    assert lines[0] == M.WHICH_TITLE and M.WHICH_NOTE in lines and len([x for x in lines if x.startswith('•')]) == 2


def test_the_highest_level_and_what_remains():
    lines = answers.worst(view([MAJOR, UNKNOWN, OTHER_UNKNOWN]))
    assert 'Alphaxon' in lines[1] and lines[-1] == M.WORST_REST.format(count=2)
    assert M.WORST_REST.format(count=0) not in answers.worst(view([MAJOR]))
    assert answers.worst(view())[0] == M.CHECK_NONE


def test_next_steps_follow_the_most_important_warning():
    assert 'Alphaxon và Betamin' in answers.next_steps(view([MAJOR, UNKNOWN]))[0] and 'Gammaril' not in answers.next_steps(view([MAJOR, UNKNOWN]))[0]
    mild = text(answers.next_steps(view([UNKNOWN])))
    assert M.STEP_ASK in mild and M.STEP_115 not in mild
    assert M.STEP_NO_CHANGE in text(answers.next_steps(view()))


def test_spacing_is_not_invented():
    assert 'không nêu việc uống cách giờ' in answers.spacing(view([MAJOR]), ['1', '2'])[0]


def test_every_pair_is_counted_once():
    line = answers.complete(view([MAJOR], pairs={frozenset(('2', '3')): 'UNASSESSED'}))[0]
    assert '3 cặp thuốc' in line and '1 cặp có tương tác' in line and '1 cặp không thấy bản ghi' in line and '1 cặp chưa kiểm tra được' in line


def test_the_choice_of_a_pair_names_all_medicines_and_what_was_found():
    result = view([MAJOR], pairs={frozenset(('2', '3')): 'UNASSESSED'})
    lines = answers.choose(result, result.pairs_of(list(NAMES)))
    assert all(name in lines[0] for name in NAMES.values())
    assert lines[1:4] == ['• Alphaxon và Betamin: nghiêm trọng', f'• Alphaxon và Gammaril: {M.PAIR_SHORT_NONE}', f'• Betamin và Gammaril: {M.PAIR_SHORT_UNCHECKED}']


@pytest.mark.parametrize('warnings', [(), (MAJOR,), (UNKNOWN,), (DUPLICATE,), (CONFLICT,), (MAJOR, UNKNOWN, OTHER_UNKNOWN)])
def test_no_answer_advises_to_change_a_treatment(warnings):
    v = view(warnings, [GAP])
    everything = [answers.summary(v), answers.danger(v, ['1', '2']), answers.why(v, ['1', '2']), answers.which(v, v.warnings), answers.worst(v),
                  answers.next_steps(v), answers.spacing(v, ['1', '2']), answers.complete(v), answers.choose(v, v.pairs_of(list(NAMES)))]
    for lines in everything:
        said = text(lines).lower()
        assert not [w for w in FORBIDDEN if w in said and not (w == 'nên ngừng' and M.WHICH_NOTE.lower() in said)]
