"""Medication and safety history (UC-10). Read only: nothing here changes a record."""
from datetime import timedelta

from patient_record.profile import PROFILE_CHANGED

ZONE = 'Asia/Ho_Chi_Minh'
# Same rule as msa.domain_access_completion: any newer version makes an entry outdated.
OUTDATED_ENTRY = '''EXISTS(SELECT FROM msa.medication_entry_versions n
    WHERE n.item_id=e.item_id AND n.version_no>e.version_no)'''
NAME = "coalesce(e.medication_fields->>'name_raw','')"
SNAPSHOT = f'''SELECT coalesce(array_agg({NAME} ORDER BY {NAME},e.id),'{{}}') AS names,
    coalesce(bool_or({OUTDATED_ENTRY}),false) AS outdated
    FROM msa.snapshot_entries se JOIN msa.medication_entry_versions e ON e.id=se.entry_version_id'''
HISTORY = f'''
    SELECT 'MEDICATION' AS kind,e.id,e.confirmed_at AS at,ARRAY[{NAME}] AS names,'CONFIRMED' AS status,
        {OUTDATED_ENTRY} AS outdated,NULL::bigint AS finding_count,NULL AS severity,NULL AS notes,
        NULL AS case_type,NULL::uuid AS assessment_id,NULL AS coverage,false AS profile_changed
    FROM msa.medication_entry_versions e WHERE e.user_id=%(owner)s AND e.confirmed_at IS NOT NULL
    UNION ALL
    SELECT 'ASSESSMENT',a.id,coalesce(a.finished_at,a.started_at),s.names,a.execution_status,s.outdated,
        f.total,f.severity,NULL,NULL,a.id,msa.coverage(a.check_results),{PROFILE_CHANGED}
    FROM msa.safety_assessments a
    CROSS JOIN LATERAL ({SNAPSHOT} WHERE se.snapshot_id=a.snapshot_id) s
    CROSS JOIN LATERAL (SELECT count(*) AS total,(array_agg(severity ORDER BY array_position(
        ARRAY['CONTRAINDICATED','MAJOR','MODERATE','MINOR','UNKNOWN'],severity)))[1] AS severity
        FROM msa.safety_findings WHERE assessment_id=a.id) f
    WHERE a.user_id=%(owner)s
    UNION ALL
    SELECT 'REVIEW',o.id,o.reviewed_at,s.names,o.decision,s.outdated,NULL,NULL,o.notes,o.review_type,c.safety_assessment_id,NULL,false
    FROM msa.review_outcomes o JOIN msa.review_cases c ON c.id=o.case_id
    LEFT JOIN msa.medication_schedules m ON m.id=c.schedule_id
    LEFT JOIN msa.safety_assessments a ON a.id=c.safety_assessment_id
    CROSS JOIN LATERAL (SELECT coalesce(array_agg({NAME} ORDER BY {NAME},e.id),'{{}}') AS names,
        coalesce(bool_or({OUTDATED_ENTRY}),false) AS outdated FROM msa.medication_entry_versions e
        WHERE e.id=m.entry_version_id OR (m.id IS NULL AND e.id IN (
            SELECT entry_version_id FROM msa.snapshot_entries WHERE snapshot_id=a.snapshot_id))) s
    WHERE o.user_id=%(owner)s'''
FILTER = '''(%(kind)s::text IS NULL OR kind=%(kind)s)
    AND (%(name)s::text IS NULL OR EXISTS(SELECT FROM unnest(names) n WHERE strpos(lower(n),lower(%(name)s))>0))
    AND (%(start)s::date IS NULL OR at>=%(start)s::date::timestamp AT TIME ZONE %(zone)s)
    AND (%(stop)s::date IS NULL OR at<%(stop)s::date::timestamp AT TIME ZONE %(zone)s)'''


class HistoryService:
    def __init__(self, repo):
        self.repo = repo

    def list(self, kind=None, name=None, start=None, end=None, page=1, size=20):
        """Newest first; both dates are included, in Vietnam time."""
        values = {'owner': self.repo.owner, 'kind': kind, 'name': name or None, 'start': start,
                  'stop': end + timedelta(days=1) if end else None, 'zone': ZONE,
                  'size': size, 'offset': (page - 1) * size}
        with self.repo.domain_transaction():
            total = self.repo._one(f'SELECT count(*) AS n FROM ({HISTORY}) h WHERE {FILTER}', values)['n']
            items = self.repo._all(f'''SELECT * FROM ({HISTORY}) h WHERE {FILTER}
                ORDER BY at DESC,kind,id LIMIT %(size)s OFFSET %(offset)s''', values)
        return {'items': items, 'total': total, 'page': page, 'page_size': size}

    def medication(self, entry_id):
        """The confirmed versions of one medicine, newest first."""
        with self.repo.domain_transaction():
            entry = self.repo._owned('medication_entry_versions', entry_id)
            rows = self.repo._all(f'''SELECT e.id,e.confirmed_at,e.medication_fields,{OUTDATED_ENTRY} AS outdated
                FROM msa.medication_entry_versions e
                WHERE e.item_id=%s AND e.user_id=%s AND e.confirmed_at IS NOT NULL ORDER BY e.version_no DESC''',
                (entry['item_id'], self.repo.owner))
        return {'versions': [{'id': row['id'], 'confirmed_at': row['confirmed_at'], 'outdated': row['outdated'],
                              **{key: row['medication_fields'].get(f'{key}_raw')
                                 for key in ('name', 'strength', 'dose', 'instructions')}} for row in rows]}

    def assessment(self, assessment_id):
        r = self.repo
        with r.domain_transaction():
            row = r._owned('safety_assessments', assessment_id)
            medicines = r._one(SNAPSHOT + ' WHERE se.snapshot_id=%s', (row['snapshot_id'],))
            changed = r._one(f'SELECT {PROFILE_CHANGED} AS changed FROM msa.safety_assessments a WHERE a.id=%s', (assessment_id,))['changed']
            findings = r._all(f'''SELECT f.id,f.finding_type,f.severity,f.source_severity,f.explanation,
                (SELECT coalesce(array_agg({NAME} ORDER BY {NAME},e.id),'{{}}') FROM msa.finding_entries fe
                 JOIN msa.medication_entry_versions e ON e.id=fe.entry_version_id WHERE fe.finding_id=f.id) AS names
                FROM msa.safety_findings f WHERE f.assessment_id=%s AND f.user_id=%s
                ORDER BY array_position(ARRAY['CONTRAINDICATED','MAJOR','MODERATE','MINOR','UNKNOWN'],f.severity),f.recorded_at,f.id''',
                (assessment_id, r.owner))
            reviews = r._all('''SELECT c.id,c.case_type,c.status,c.created_at,o.decision,o.notes,o.reviewed_at
                FROM msa.review_cases c LEFT JOIN LATERAL (SELECT * FROM msa.review_outcomes
                    WHERE case_id=c.id ORDER BY reviewed_at DESC,id DESC LIMIT 1) o ON true
                WHERE c.safety_assessment_id=%s AND c.user_id=%s ORDER BY c.created_at DESC,c.id''',
                (assessment_id, r.owner))
        return {'id': row['id'], 'at': row['finished_at'] or row['started_at'], 'status': row['execution_status'],
                'names': medicines['names'], 'outdated': medicines['outdated'], 'profile_changed': changed,
                'checks': {key: {part: value[part] for part in ('execution', 'coverage', 'limitations')}
                           for key, value in row['check_results'].items() if isinstance(value, dict)},
                'findings': findings, 'reviews': reviews}
