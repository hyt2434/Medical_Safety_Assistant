"""G9.4: one stored Module 3 assessment, ready to answer questions about it. Read-only: nothing is assessed or re-graded."""
from dataclasses import dataclass, field

from ..presentation.findings import with_medicines

GAPS = frozenset({'UNRESOLVED', 'COVERAGE_LIMITATION', 'SYSTEM_ISSUE'})
FOUND, CONFLICT, NO_RECORD, UNCHECKED = 'INTERACTION_DETECTED', 'SOURCE_CONFLICT', 'NO_RECORD_IN_LOADED_SUBSET', 'UNASSESSED'


@dataclass(frozen=True)
class AssessmentView:
    assessment: dict
    names: dict                  # entry id -> name, in the order of the confirmed list
    warnings: tuple              # findings about medicines, the most important first
    gaps: tuple                  # findings that say a medicine could not be checked fully
    pairs: dict = field(default_factory=dict)  # frozenset of two entry ids -> interaction status

    @property
    def interrupted(self):
        checks = self.assessment['check_results']
        return self.assessment['execution_status'] != 'COMPLETED' or any(
            checks.get(key, {}).get('execution') != 'COMPLETED' for key in ('ddi', 'duplicate_ingredient'))

    def ids(self, finding):
        """The medicines of a finding, in the order of the list."""
        about = {str(m['entry_version_id']) for m in finding['medicines']}
        return [i for i in self.names if i in about]

    def about(self, ids):
        """Warnings between the given medicines, or every warning of a single one."""
        wanted = set(ids)
        if len(wanted) == 1:
            return tuple(f for f in self.warnings if wanted & set(self.ids(f)))
        return tuple(f for f in self.warnings if set(self.ids(f)) <= wanted)

    def pairs_of(self, ids):
        wanted = set(ids)
        order = list(self.names)
        chosen = [p for p in self.pairs if (wanted & p if len(wanted) == 1 else p <= wanted)]
        return sorted(chosen, key=lambda p: sorted(order.index(i) for i in p))

    def gap_ids(self):
        return {i for f in self.gaps for i in self.ids(f)}


def load(repo, handoff, assessment_id):
    """The view for the exact confirmed list, or ``None`` when the assessment is about other medicines."""
    assessment = repo._owned('safety_assessments', assessment_id)
    active = [e for e in handoff.entries if not e.medication.negation_raw]
    if {str(e.entry_version_id) for e in active} != {str(r['entry_version_id']) for r in repo.snapshot_context(assessment['snapshot_id'])}:
        return None
    written = [(e.medication.name_raw or '').strip().lower() for e in handoff.entries]
    names = {}
    for number, entry in enumerate(handoff.entries, 1):
        name = entry.medication.name_raw or f'thuốc số {number}'
        names[str(entry.entry_version_id)] = f'{name} (thuốc số {number})' if written.count(name.strip().lower()) > 1 else name
    names = {str(e.entry_version_id): names[str(e.entry_version_id)] for e in active}
    findings = [f for f in with_medicines(repo, repo._all(
        'SELECT * FROM msa.safety_findings WHERE assessment_id=%s AND user_id=%s ORDER BY recorded_at,id', (assessment['id'], repo.owner)))
        if f.get('evidence')]
    pairs = {frozenset(map(str, p['entry_version_ids'])): p['status'] if p['status'] in {FOUND, CONFLICT, NO_RECORD} else UNCHECKED
             for p in assessment['check_results'].get('ddi', {}).get('pair_results') or []}
    return AssessmentView(assessment, names, tuple(f for f in findings if f['finding_type'] not in GAPS),
                          tuple(f for f in findings if f['finding_type'] in GAPS), pairs)
