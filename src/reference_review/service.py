"""Medication reference data review (UC-14).

Published reference builds are immutable: a decision never changes a medicine, an ingredient or a mapping. It records
what a reviewer concluded about one source record of one dataset build. The latest decision is the review status.
"""
from shared.auth.directory import account_names
from shared.db.errors import DomainConflict

SUBJECTS = ('MEDICATION', 'COMPONENT', 'DDINTER_MAPPING')
PAGE_SIZE = 30
# Latest decision of each subject in the current build.
LATEST = '''SELECT DISTINCT ON (subject_type,source_record_id) id,subject_type,source_record_id,decision,reason,decided_at
    FROM msa.dataset_review_decisions WHERE dataset_build=%s ORDER BY subject_type,source_record_id,decided_at DESC,id DESC'''
UNMAPPED = '''EXISTS (SELECT FROM msa_ref.medication_ingredients c WHERE c.medication_id=m.id
    AND NOT EXISTS (SELECT FROM msa_ref.ddinter_mappings d WHERE d.component_id=c.id AND d.target_id IS NOT NULL))'''


class ReferenceReviewService:
    def __init__(self, repo, build):
        self.repo, self.build = repo, build

    def records(self, q='', status=None, unmapped=False, page=1):
        """Medicines of the current build with their review status; status is a decision or UNREVIEWED."""
        pattern = '%' + q.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
        condition, params = 'm.dataset_build=%s AND m.brand_name ILIKE %s', [self.build, pattern]
        if status == 'UNREVIEWED':
            condition += ' AND l.id IS NULL'
        elif status:
            condition += ' AND l.decision=%s'
            params.append(status)
        if unmapped:
            condition += ' AND ' + UNMAPPED
        source = f'''FROM msa_ref.medications m LEFT JOIN ({LATEST}) l
            ON l.subject_type='MEDICATION' AND l.source_record_id=m.source_medication_id WHERE {condition}'''
        r = self.repo
        with r.domain_transaction():
            total = r._one(f'SELECT count(*) AS n {source}', (self.build, *params))['n']
            rows = r._all(f'''SELECT m.source_medication_id AS id,m.brand_name,m.dosage_form,l.decision,l.decided_at,{UNMAPPED} AS unmapped,
                (SELECT string_agg(c.ingredient_name_raw,', ' ORDER BY c.ordinal) FROM msa_ref.medication_ingredients c WHERE c.medication_id=m.id) AS ingredients
                {source} ORDER BY m.brand_name,m.source_medication_id LIMIT %s OFFSET %s''',
                (self.build, *params, PAGE_SIZE, (page - 1) * PAGE_SIZE))
        return {'total': total, 'page': page, 'page_size': PAGE_SIZE, 'records': rows}

    def summary(self):
        r = self.repo
        with r.domain_transaction():
            total = r._one('SELECT count(*) AS n FROM msa_ref.medications WHERE dataset_build=%s', (self.build,))['n']
            rows = r._all(f"SELECT decision,count(*) AS n FROM ({LATEST}) l WHERE subject_type='MEDICATION' GROUP BY decision", (self.build,))
        counts = {row['decision']: row['n'] for row in rows}
        return {'dataset_build': self.build, 'total': total, 'unreviewed': total - sum(counts.values()),
                'accepted': counts.get('ACCEPT', 0), 'needs_correction': counts.get('PROPOSE_CORRECTION', 0) + counts.get('NEEDS_REVIEW', 0),
                'rejected': counts.get('REJECT', 0)}

    def record(self, medication_id):
        r = self.repo
        with r.domain_transaction():
            medicine = r._one('''SELECT id,source_medication_id,brand_name,dosage_form,route,manufacturer,source_locator,
                product_details->>'registration_token' AS registration FROM msa_ref.medications
                WHERE dataset_build=%s AND source_medication_id=%s''', (self.build, medication_id))
            if medicine is None:
                return None
            components = r._all('''SELECT c.source_component_id,c.ingredient_name_raw,c.ingredient_text_raw,c.source_locator,
                d.source_mapping_id,d.target_id,d.source_locator AS mapping_locator,
                coalesce(d.source_locator->'source_attributes'->>'source_name',d.retrieval_evidence->0->>'source_name') AS target_name
                FROM msa_ref.medication_ingredients c LEFT JOIN msa_ref.ddinter_mappings d ON d.component_id=c.id
                WHERE c.medication_id=%s ORDER BY c.ordinal,d.source_mapping_id''', (medicine['id'],))
            ids = [medication_id] + [row[key] for row in components for key in ('source_component_id', 'source_mapping_id') if row[key]]
            decisions = r._all('''SELECT id,subject_type,source_record_id,decision,reason,decided_at,reviewer_user_id,dataset_build
                FROM msa.dataset_review_decisions WHERE source_record_id=ANY(%s) AND subject_type=ANY(%s)
                ORDER BY decided_at DESC,id DESC''', (ids, list(SUBJECTS)))
        latest = {}
        for row in decisions:
            if row['dataset_build'] == self.build:
                latest.setdefault((row['subject_type'], row['source_record_id']), row)

        def subject(kind, record_id, locator):
            decision = latest.get((kind, record_id))
            return {'type': kind, 'id': record_id, 'source': _source(locator), 'decision': decision and decision['decision'],
                    'decision_id': decision and decision['id']}
        return {'dataset_build': self.build, 'brand_name': medicine['brand_name'], 'dosage_form': medicine['dosage_form'],
                'route': medicine['route'], 'manufacturer': medicine['manufacturer'], 'registration': medicine['registration'],
                'subject': subject('MEDICATION', medication_id, medicine['source_locator']),
                'components': [{'name': row['ingredient_name_raw'], 'text': row['ingredient_text_raw'],
                    'subject': subject('COMPONENT', row['source_component_id'], row['source_locator']),
                    'mapping': {'target_id': row['target_id'], 'target_name': row['target_name'],
                                'subject': subject('DDINTER_MAPPING', row['source_mapping_id'], row['mapping_locator'])}
                               if row['source_mapping_id'] else None} for row in components],
                'history': self._history(decisions)}

    def decide(self, medication_id, subject_type, subject_id, decision, reason, dataset_build, seen_decision_id=None):
        """Record a decision on what the reviewer saw; a newer build or decision asks for a reload first."""
        r = self.repo
        with r.domain_transaction():
            r._one('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))::text AS locked', (f'reference-review:{medication_id}',))
            record = self.record(medication_id)
            if record is None:
                return None
            if dataset_build != self.build:
                raise DomainConflict('Reference data changed; reload the record')
            subjects = [record['subject']] + [item['subject'] for item in record['components']] + [
                item['mapping']['subject'] for item in record['components'] if item['mapping']]
            subject = next((item for item in subjects if (item['type'], item['id']) == (subject_type, subject_id)), None)
            if subject is None:
                raise DomainConflict('Subject does not belong to this record')
            if (str(subject['decision_id']) if subject['decision_id'] else None) != (str(seen_decision_id) if seen_decision_id else None):
                raise DomainConflict('Record was reviewed meanwhile; reload the record')
            r._insert('msa.dataset_review_decisions', review_batch_id=f'web:{medication_id}', subject_type=subject_type,
                      source_record_id=subject_id, dataset_build=self.build, decision=decision, reason=reason, reviewer_user_id=r.owner,
                      evidence={'schema': 'review-evidence.v1', 'sources': [subject['source']]})
            return self.record(medication_id)

    def history(self, page=1):
        """Decisions of every reviewer, newest first, with the medicine each one is about."""
        r = self.repo
        with r.domain_transaction():
            total = r._one('SELECT count(*) AS n FROM msa.dataset_review_decisions')['n']
            rows = r._all('''SELECT d.id,d.subject_type,d.source_record_id,d.decision,d.reason,d.decided_at,d.reviewer_user_id,d.dataset_build,
                m.brand_name,m.source_medication_id AS medication_id,coalesce(c.ingredient_name_raw,x.ingredient_name_raw) AS ingredient
                FROM (SELECT * FROM msa.dataset_review_decisions ORDER BY decided_at DESC,id DESC LIMIT %s OFFSET %s) d
                LEFT JOIN msa_ref.medication_ingredients c ON d.subject_type='COMPONENT' AND c.dataset_build=d.dataset_build AND c.source_component_id=d.source_record_id
                LEFT JOIN msa_ref.ddinter_mappings p ON d.subject_type='DDINTER_MAPPING' AND p.dataset_build=d.dataset_build AND p.source_mapping_id=d.source_record_id
                LEFT JOIN msa_ref.medication_ingredients x ON x.id=p.component_id
                LEFT JOIN msa_ref.medications m ON m.dataset_build=d.dataset_build
                    AND (m.id=coalesce(c.medication_id,x.medication_id) OR (d.subject_type='MEDICATION' AND m.source_medication_id=d.source_record_id))
                ORDER BY d.decided_at DESC,d.id DESC''', (PAGE_SIZE, (page - 1) * PAGE_SIZE))
        return {'total': total, 'page': page, 'page_size': PAGE_SIZE, 'decisions': [
            {**view, **{key: row[key] for key in ('brand_name', 'medication_id', 'ingredient')}} for row, view in zip(rows, self._history(rows))]}

    def _history(self, rows):
        names = account_names([row['reviewer_user_id'] for row in rows])
        return [{**{key: row[key] for key in ('id', 'subject_type', 'source_record_id', 'decision', 'reason', 'decided_at')},
                 'reviewer': names.get(str(row['reviewer_user_id'])), 'current_build': row['dataset_build'] == self.build} for row in rows]


def _source(locator):
    """Where the record comes from: file, row id and the digest of the source row."""
    reference = locator['source_ref']
    return {'locator': f"{locator['csv']}#{locator['source_id']}", 'sha256': reference['record_sha256']}
