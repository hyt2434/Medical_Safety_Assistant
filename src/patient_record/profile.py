"""Patient-reported health profile (UC-18).

Each category is one retained health source. Saving a category appends a version that
supersedes the previous one; nothing is overwritten. The content is what the patient
confirmed, never a clinical verification.
"""
from datetime import datetime, timezone
from hashlib import sha256
import json

from shared.db.errors import DomainConflict

CATEGORIES = {
    'conditions': 'CONDITION',
    'allergies': 'ALLERGY',
    'medication_use': 'MEDICATION_USE',
    'adverse_reactions': 'ADR',
    'lifestyle': 'LIFESTYLE',
    'measurements': 'MEASUREMENT',
}
URI = 'msa://health-profile/'
LIMITATION = 'Patient-reported, not clinically verified'
# For a query on safety_assessments a: the patient saved different health information after the check started.
# Saving the same content again is not a change.
PROFILE_CHANGED = f'''EXISTS(SELECT FROM msa.patient_health_sources h
    LEFT JOIN msa.patient_health_sources p ON p.id=h.supersedes_source_id
    WHERE h.user_id=a.user_id AND h.created_at>a.started_at AND starts_with(h.source_locator->>'uri','{URI}')
    AND h.source_content IS DISTINCT FROM p.source_content)'''


def _content(category, state, items):
    if state == 'KNOWN':
        facts = [{'field': category, 'value': item, 'text_raw': item['text'],
                  'uncertainty': 'UNCERTAIN' if item['uncertain'] else None} for item in items]
    else:
        facts = [{'field': category, 'value': {'state': state}, 'text_raw': None,
                  'uncertainty': 'UNKNOWN' if state == 'UNKNOWN' else None}]
    return {'schema': 'health-source.v4', 'facts': facts, 'limitations': [LIMITATION]}


def _view(row):
    """What the patient sees for a category; without a source it was never provided."""
    if row is None:
        return {'state': 'NOT_PROVIDED', 'items': [], 'version': None, 'updated_at': None}
    values = [fact['value'] for fact in row['source_content']['facts']]
    state = values[0].get('state', 'KNOWN')
    return {'state': state, 'items': values if state == 'KNOWN' else [],
            'version': row['id'], 'updated_at': row['created_at']}


class ProfileService:
    def __init__(self, repo):
        self.repo = repo

    def _current(self):
        rows = self.repo._all('''SELECT s.* FROM msa.patient_health_sources s
            WHERE s.user_id=%s AND starts_with(s.source_locator->>'uri',%s)
            AND NOT EXISTS(SELECT FROM msa.patient_health_sources n WHERE n.supersedes_source_id=s.id)''',
            (self.repo.owner, URI))
        return {row['source_locator']['uri'].removeprefix(URI): row for row in rows}

    def get(self):
        with self.repo.domain_transaction():
            current = self._current()
        return {category: _view(current.get(category)) for category in CATEGORIES}

    def save(self, category, state, items, version, confirm):
        if confirm is not True:
            raise DomainConflict('Explicit confirmation required')
        r = self.repo
        with r.domain_transaction():
            # Two tabs saving the same profile are handled one after the other.
            r._one('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', (URI + str(r.owner),))
            previous = self._current().get(category)
            if (previous and str(previous['id'])) != (version and str(version)):
                raise DomainConflict('The profile was changed elsewhere; reload it before saving')
            content = _content(category, state, items)
            source = r._insert('msa.patient_health_sources', user_id=r.owner, origin='PATIENT_REPORTED',
                source_content=content, verification_status='PATIENT_CONFIRMED',
                source_locator={'schema': 'health-source-locator.v4', 'uri': URI + category,
                    'artifact_sha256': sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
                    'actor_id': str(r.owner), 'confirmed_at': datetime.now(timezone.utc).isoformat()},
                supersedes_source_id=previous['id'] if previous else None)
            for index, item in enumerate(items):
                fact = r.project_health_fact(source['id'], index, CATEGORIES[category])
                if category == 'medication_use':
                    r._insert('msa.patient_medication_uses', user_id=r.owner, health_fact_id=fact['id'],
                              medication_name_raw=item['text'], use_status=item['use_status'],
                              start_date=item['start_date'], end_date=item['end_date'])
            return _view(source)
