"""Core safety adapter with an in-memory repository and a synthetic interaction dataset."""
from itertools import count
from uuid import UUID

import pytest

from module3_interactions.engine import BoundedDataset
from shared.db.repository import empty_checks
from shared.db.safety_adapter import run_safety

BUILD = 'b' * 64
NAMES = {1: 'Alpha', 2: 'Beta', 3: 'Gamma', 4: 'Delta'}
_ids = count(1)


def uid():
    return str(UUID(int=next(_ids)))


def row(a, b, level):
    return {'DDInterID_A': f'DDInter{a}', 'Drug_A': NAMES[a], 'DDInterID_B': f'DDInter{b}', 'Drug_B': NAMES[b], 'Level': level}


def dataset(*rows):
    rows = list(rows or [row(1, 2, 'Major'), row(3, 4, 'Minor')])
    return BoundedDataset(rows, {'loaded_rows': len(rows), 'synthetic_fixture': True, 'release': 'test'})


class Repository:
    """Keeps what the adapter reads and writes; the SQL itself is covered by the PostgreSQL tests."""

    def __init__(self):
        self.rows, self.mappings, self.components, self.ingredients = [], [], {}, {}
        self.findings, self.finished, self.started = [], None, None
        self.status = 'RUNNING'

    def medicine(self, *targets, ingredient=None, coverage='COMPLETE', build=BUILD, status='SELECTED'):
        """One medicine with one component, mapped to each DDInter number in `targets`."""
        entry, product, component = uid(), uid(), uid()
        if ingredient:
            self.ingredients[ingredient] = {'id': ingredient, 'source_locator': {'csv': 'ingredients.csv'}}
        self.components[component] = {'dataset_build': build, 'medication_id': product, 'ingredient_id': ingredient}
        refs = []
        for target in targets:
            mapping = {'id': uid(), 'component_id': component, 'dataset_build': build, 'target_catalog_sha256': 'c' * 64,
                       'target_id': f'DDInter{target}' if target else None, 'source_locator': {'row': target}, 'retrieval_evidence': []}
            self.mappings.append(mapping)
            refs.append({'mapping_id': mapping['id']})
        self.rows.append({'entry_version_id': entry, 'item_id': uid(), 'component_context': {
            'reference_build': build, 'product_id': product, 'identification_status': status, 'component_coverage': coverage,
            'mapping_refs': refs, 'components': [{'component_id': component, 'ingredient_id': ingredient}]}})
        return entry

    def snapshot_context(self, snapshot):
        return self.rows

    def _all(self, query, params):
        return [m for m in self.mappings if m['id'] in params[0]]

    def _one(self, query, params):
        return self.components.get(params[0]) if 'medication_ingredients' in query else self.ingredients.get(params[0])

    def start_assessment(self, snapshot, knowledge, *, request_key=None, retry_of=None):
        self.started = knowledge
        checks = empty_checks()
        checks['ddi']['scope']['reminder_hold'] = {'required': True}
        return {'id': uid(), 'execution_status': self.status, 'check_results': checks}

    def record_finding(self, assessment, key, kind, severity, explanation, evidence, entries=(), *, source_severity=None, next_step=None):
        self.findings.append({'id': uid(), 'kind': kind, 'severity': severity, 'evidence': evidence,
                              'entries': [str(e) for e in entries], 'source_severity': source_severity})
        return self.findings[-1]

    def finish_assessment(self, assessment, checks, *, error=None):
        self.finished = {'checks': checks, 'error': error}
        return {'id': assessment, 'check_results': checks}


@pytest.fixture
def repo():
    return Repository()


def kinds(repo):
    return [(f['kind'], f['severity']) for f in repo.findings]


@pytest.mark.parametrize('level,severity,held', [
    ('Contraindicated', 'CONTRAINDICATED', True), ('Major', 'MAJOR', True), ('Moderate', 'MODERATE', False),
    ('Minor', 'MINOR', False), ('Unknown', 'UNKNOWN', False)])
def test_interaction_keeps_the_source_level_and_holds_only_severe_reminders(repo, level, severity, held):
    entries = [repo.medicine(1), repo.medicine(2)]
    _, result = run_safety(repo, 'snapshot', dataset(row(1, 2, level)))
    assert kinds(repo) == [('DDI', severity)]
    finding = repo.findings[0]
    assert finding['source_severity'] == level and finding['entries'] == entries
    assert finding['evidence']['sources'][0]['locator']['csv_record_1_based'] == 1
    assert finding['evidence']['reminder_hold']['required'] is held
    assert result['reminder_hold']['entry_version_ids'] == (sorted(entries) if held else [])
    assert result['checks']['ddi']['pair_results'][0]['status'] == 'INTERACTION_DETECTED'
    # A bounded dataset can never support a safe conclusion.
    assert result['checks']['ddi']['coverage'] == 'PARTIAL'
    assert result['safe_to_take'] is None and result['no_interactions'] is None and result['requires_hcp_review'] is True


def test_conflicting_source_levels_stay_a_conflict(repo):
    repo.medicine(1), repo.medicine(2)
    _, result = run_safety(repo, 'snapshot', dataset(row(1, 2, 'Major'), row(2, 1, 'Minor')))
    assert kinds(repo) == [('SOURCE_CONFLICT', 'UNKNOWN')]
    assert result['checks']['ddi']['pair_results'][0]['status'] == 'SOURCE_CONFLICT'
    assert len(result['checks']['ddi']['pair_results'][0]['source_record_refs']) == 2
    assert result['reminder_hold']['required'] is True  # One of the two levels is Major.


def test_missing_pair_is_reported_as_no_record_not_as_safe(repo):
    repo.medicine(1), repo.medicine(3)
    _, result = run_safety(repo, 'snapshot', dataset())
    assert repo.findings == []
    pair = result['checks']['ddi']['pair_results'][0]
    assert pair['status'] == 'NO_RECORD_IN_LOADED_SUBSET' and pair['reason']
    assert result['checks']['ddi']['coverage'] == 'PARTIAL'
    assert result['checks']['duplicate_ingredient']['pair_results'][0]['status'] == 'NO_DUPLICATE_IN_ASSESSED_SCOPE'


@pytest.mark.parametrize('ingredient,rule', [(None, 'same-approved-ddinter-target'), ('local-1', 'same-local-ingredient-id')])
def test_same_ingredient_is_a_duplicate_and_not_an_interaction(repo, ingredient, rule):
    repo.medicine(1, ingredient=ingredient), repo.medicine(1, ingredient=ingredient)
    _, result = run_safety(repo, 'snapshot', dataset())
    assert kinds(repo) == [('DUPLICATE_INGREDIENT', 'UNKNOWN')]
    assert repo.findings[0]['evidence']['rule_id'] == rule
    assert result['checks']['duplicate_ingredient']['pair_results'][0]['status'] == 'DUPLICATE_DETECTED'
    assert result['checks']['ddi']['pair_results'][0]['status'] == 'UNASSESSED'
    assert result['checks']['ddi']['scope']['component_pair_results'][0]['target_pair_results'][0]['status'] == 'DUPLICATE_RULE_ONLY'


@pytest.mark.parametrize('targets,reason', [
    ((), 'NO_MAPPING_RECORD_FOR_COMPONENT'),
    ((None,), 'MAPPING_TARGET_MISSING_OR_OUTSIDE_LOADED_IDENTITY_SCOPE'),
    ((99,), 'MAPPING_TARGET_MISSING_OR_OUTSIDE_LOADED_IDENTITY_SCOPE'),
    ((1, 3), 'MULTIPLE_APPROVED_TARGETS_APPLICABILITY_NOT_DISAMBIGUATED')])
def test_unreliable_identity_is_recorded_with_its_reason(repo, targets, reason):
    entry = repo.medicine(*targets)
    repo.medicine(2)
    _, result = run_safety(repo, 'snapshot', dataset())
    unresolved = [f for f in repo.findings if f['kind'] == 'UNRESOLVED']
    assert [f['entries'] for f in unresolved] == [[entry]]
    assert reason in unresolved[0]['evidence']['limitations'] and reason in result['checks']['ddi']['limitations']
    # An ambiguous mapping still warns: a possible Major interaction is not dropped.
    assert (('DDI', 'MAJOR') in kinds(repo)) is (1 in targets)


def test_unselected_product_is_never_checked_against_the_dataset(repo):
    repo.medicine(1, status='AMBIGUOUS'), repo.medicine(2)
    _, result = run_safety(repo, 'snapshot', dataset())
    assert kinds(repo) == [('UNRESOLVED', 'UNKNOWN')]
    assert result['checks']['ddi']['pair_results'][0]['status'] == 'UNASSESSED'


def test_one_medicine_has_no_pair_to_check(repo):
    repo.medicine(1)
    _, result = run_safety(repo, 'snapshot', dataset())
    assert {result['checks'][k]['coverage'] for k in ('ddi', 'duplicate_ingredient')} == {'NOT_APPLICABLE'}


def test_a_failed_lookup_keeps_the_findings_already_saved(repo):
    repo.medicine(1), repo.medicine(2), repo.medicine(3)
    data, calls = dataset(), []
    lookup = data.lookup

    def failing(a, b):
        calls.append((a, b))
        if len(calls) > 1:
            raise OSError('index closed')
        return lookup(a, b)

    data.lookup = failing
    _, result = run_safety(repo, 'snapshot', data)
    assert kinds(repo) == [('DDI', 'MAJOR')]
    assert repo.finished['error']['code'] == 'OSError'
    ddi = result['checks']['ddi']
    assert (ddi['execution'], ddi['coverage']) == ('FAILED', 'PARTIAL')
    assert [p['status'] for p in ddi['pair_results']] == ['INTERACTION_DETECTED', 'UNASSESSED', 'UNASSESSED']
    assert result['checks']['duplicate_ingredient']['execution'] == 'COMPLETED'


def test_changed_component_stops_both_checks(repo):
    repo.medicine(1), repo.medicine(2)
    next(iter(repo.components.values()))['medication_id'] = 'another product'
    _, result = run_safety(repo, 'snapshot', dataset())
    assert {result['checks'][k]['execution'] for k in ('ddi', 'duplicate_ingredient')} == {'FAILED'}
    assert 'Frozen component' in repo.finished['error']['message'] and repo.findings == []


def test_finished_attempt_is_reused(repo):
    repo.medicine(1), repo.medicine(2)
    repo.status = 'COMPLETED'
    _, result = run_safety(repo, 'snapshot', dataset(), request_key='again')
    assert result['reused_attempt'] is True and result['reminder_hold'] == {'required': True}
    assert repo.findings == [] and repo.finished is None


def test_inputs_that_cannot_be_trusted_are_refused_before_starting(repo):
    repo.medicine(1), repo.medicine(2, build='d' * 64)
    with pytest.raises(ValueError, match='One consistent reference'):
        run_safety(repo, 'snapshot', dataset())
    repo.rows.pop()
    kept, repo.mappings = repo.mappings, []
    with pytest.raises(ValueError, match='Frozen mapping'):
        run_safety(repo, 'snapshot', dataset())
    repo.mappings = kept
    real = dataset()
    real.coverage['synthetic_fixture'] = False
    with pytest.raises(ValueError, match='eight-CSV'):
        run_safety(repo, 'snapshot', real)
    assert repo.started is None
