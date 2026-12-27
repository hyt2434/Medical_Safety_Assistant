"""G8.3: stored findings are shown in Vietnamese with both medicines; severity and evidence are untouched."""
from copy import deepcopy

import pytest

from module1_intake.nlp.presentation import messages_vi as M
from module1_intake.nlp.presentation.findings import finding_text, with_medicines
from module1_intake.nlp.presentation.renderer import friendly_limitations
from module1_intake.nlp.qa_pipeline.structured import _ingredient_label

ENGLISH = 'DDInter source interaction for an approved target combination; applicability and incomplete coverage require review'
ENTRIES = {'e1': 'Loral', 'e2': 'Paracetamol 500mg'}
COMPONENTS = {'c1': 'Loratadine', 'c2': 'Paracetamol'}
MAPPINGS = {'m1': ('c1', 'DDInter1091'), 'm2': ('c2', 'DDInter14')}


class Repo:
    """Answers the three read-only queries of with_medicines."""
    owner = 'owner'

    def __init__(self, findings):
        self.findings, self.queries = findings, []

    def _all(self, query, params):
        self.queries.append(query)
        if 'finding_entries' in query:
            assert params[1] == self.owner
            return [{'finding_id': f['id'], 'entry_version_id': e, 'name': ENTRIES[e]} for f in self.findings
                    if f['id'] in params[0] for e in f['entries']]
        if 'medication_ingredients' in query:
            return [{'id': c, 'ingredient_name_raw': COMPONENTS[c]} for c in set(params[0]) & set(COMPONENTS)]
        return [{'id': m, 'component_id': MAPPINGS[m][0], 'target_id': MAPPINGS[m][1]} for m in set(params[0]) & set(MAPPINGS)]


def finding(identity, kind='DDI', severity='MAJOR', *, sources=True, refs=True, entries=('e1', 'e2')):
    row = {'DDInterID_A': 'DDInter14', 'Drug_A': 'Acetaminophen', 'DDInterID_B': 'DDInter1091', 'Drug_B': 'Loratadine', 'Level': 'x'}
    return {'id': identity, 'finding_type': kind, 'severity': severity, 'source_severity': 'x', 'explanation': ENGLISH, 'entries': entries,
            'evidence': {'sources': [{'record': {'raw_source_row': row}}] if sources else [], 'mapping_ids': ['m1', 'm2'] if sources else [],
                         'component_refs': [{'entry_version_id': 'e1', 'component_id': 'c1'}, {'entry_version_id': 'e2', 'component_id': 'c2'}] if refs else []}}


def shown(*findings):
    return with_medicines(Repo(findings), list(findings))


def test_each_medicine_gets_its_own_ingredient_and_source_name():
    # The CSV row lists the pair in the opposite order, so position must not decide who is who.
    first, second = shown(finding('f'))[0]['medicines']
    assert (first['name'], first['ingredient'], first['source_name']) == ('Loral', 'Loratadine', 'Loratadine')
    assert (second['name'], second['ingredient'], second['source_name']) == ('Paracetamol 500mg', 'Paracetamol', 'Acetaminophen')


def test_stored_values_are_kept_and_only_medicines_is_added():
    original = finding('f', severity='UNKNOWN')
    result = shown(deepcopy(original))[0]
    result.pop('medicines')
    assert result == original


def test_most_important_first_and_no_finding_is_dropped():
    rows = [finding('minor', severity='MINOR'), finding('gap', 'UNRESOLVED', 'UNKNOWN', refs=False, entries=('e1',)), finding('unrated', severity='UNKNOWN'),
            finding('twin', 'DUPLICATE_INGREDIENT', 'UNKNOWN'), finding('moderate', severity='MODERATE'), finding('conflict', 'SOURCE_CONFLICT', 'UNKNOWN'),
            finding('major'), finding('contra', severity='CONTRAINDICATED')]
    assert [f['id'] for f in shown(*rows)] == ['contra', 'major', 'conflict', 'moderate', 'twin', 'unrated', 'minor', 'gap']


@pytest.mark.parametrize('kind,severity,word', [('DDI', 'MAJOR', 'nghiêm trọng'), ('DDI', 'MODERATE', 'trung bình'), ('DDI', 'MINOR', 'nhẹ'),
    ('DDI', 'UNKNOWN', 'chưa rõ'), ('DDI', 'CONTRAINDICATED', 'chống chỉ định'), ('DUPLICATE_INGREDIENT', 'UNKNOWN', 'Trùng hoạt chất'),
    ('SOURCE_CONFLICT', 'UNKNOWN', 'không tự chọn một mức'), ('SYSTEM_ISSUE', 'UNKNOWN', 'cần xem lại')])
def test_text_names_both_medicines_without_codes_or_english(kind, severity, word):
    text = finding_text(shown(finding('f', kind, severity))[0])
    assert 'Loral (Loratadine) và Paracetamol 500mg (Paracetamol)' in text and word in text
    assert ENGLISH not in text and severity not in text and (kind == 'DDI' or kind not in text)


def test_unresolved_medicine_is_named_and_missing_names_stay_visible():
    text = finding_text(shown(finding('f', 'UNRESOLVED', 'UNKNOWN', sources=False, refs=False, entries=('e1',)))[0])
    assert 'Loral' in text and 'Chưa kiểm tra đủ' in text
    assert M.FINDING_MEDICINE_UNKNOWN in finding_text(shown(finding('f', sources=False, refs=False, entries=()))[0])


def test_no_findings_reads_nothing():
    repo = Repo([])
    assert with_medicines(repo, []) == [] and not repo.queries


def test_module3_limitations_have_a_specific_vietnamese_text():
    codes = ['Loaded interaction coverage is not exhaustive', 'NO_MAPPING_RECORD_FOR_COMPONENT', 'MULTIPLE_APPROVED_TARGETS_APPLICABILITY_NOT_DISAMBIGUATED',
             'MAPPING_TARGET_MISSING_OR_OUTSIDE_LOADED_IDENTITY_SCOPE', 'A processing error interrupted this attempt; committed findings remain available', M.ASSESSMENT_NOT_COVERED]
    texts = friendly_limitations(codes)
    assert len(texts) == len(codes) and M.LIMITATION_GENERIC not in texts and not any(code in texts for code in codes[:-1])
    assert 'dị ứng' in texts[-1] and 'mang thai' in texts[-1]


@pytest.mark.parametrize('strength,label', [('Clarithromycin 500mg', 'Clarithromycin 500mg'), ('500mg', 'Clarithromycin 500mg'), (None, 'Clarithromycin')])
def test_ingredient_name_is_shown_once(strength, label):
    assert _ingredient_label({'normalized_ingredient': 'Clarithromycin', 'strength_raw': strength}) == label
