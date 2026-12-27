"""Sharing a confirmed health summary with one clinician (UC-13)."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from module4_hcp.service import HcpService, evidence
from shared.auth.db import transaction
from shared.auth.models import User
from shared.db.errors import DomainConflict

ACTIVE = '(s.revoked_at IS NULL AND (s.expires_at IS NULL OR s.expires_at>statement_timestamp()))'


def account_names(ids):
    """Display names from the Auth store, keyed by the shared account UUID."""
    if not ids:
        return {}
    with transaction() as db:
        rows = db.execute(select(User.user_id, User.full_name).where(User.user_id.in_({str(value) for value in ids}))).all()
    return {str(uid): name for uid, name in rows}


class SharingService:
    def __init__(self, repo):
        self.repo = repo

    # Patient
    def list(self):
        r = self.repo
        with r.domain_transaction():
            rows = r._all(f'''SELECT s.id,s.hcp_id,s.summary_id,h.version_no AS version,s.allowed_sections AS sections,
                s.granted_at,s.expires_at,s.revoked_at,
                CASE WHEN s.revoked_at IS NOT NULL THEN 'REVOKED' WHEN {ACTIVE} THEN 'ACTIVE' ELSE 'EXPIRED' END AS status,
                CASE WHEN s.scope='FULL' THEN h.summary_content->'sections' ELSE (SELECT jsonb_agg(e)
                    FROM jsonb_array_elements(h.summary_content->'sections') e WHERE s.allowed_sections ? (e->>'key')) END AS shared
                FROM msa.summary_shares s JOIN msa.patient_health_summaries h ON h.id=s.summary_id AND h.user_id=s.user_id
                WHERE s.user_id=%s ORDER BY s.granted_at DESC,s.id''', (r.owner,))
        names = account_names([row['hcp_id'] for row in rows])
        return [{**{key: row[key] for key in ('id', 'hcp_id', 'summary_id', 'version', 'granted_at', 'expires_at', 'revoked_at', 'status')},
                 'hcp_name': names.get(str(row['hcp_id'])),
                 'sections': [section['title'] for section in row['shared']]} for row in rows]

    def share(self, summary_id, hcp_id, sections, expires_in_days, consent):
        if consent is not True:
            raise DomainConflict('Explicit patient consent required')
        r = self.repo
        if not HcpService(r).providers(hcp_id=hcp_id):
            raise DomainConflict('Choose an active linked healthcare provider')
        with r.domain_transaction():
            available = [section['key'] for section in r._owned('patient_health_summaries', summary_id)['summary_content']['sections']]
            chosen = [key for key in available if key in sections]
            if not chosen or set(sections) - set(available):
                raise DomainConflict('Choose sections of this summary')
            # One active grant per clinician: a new choice replaces the earlier one, also when sent twice at once.
            r._one('SELECT pg_advisory_xact_lock(hashtextextended(%s,0)) AS locked', (f'summary-share:{r.owner}:{hcp_id}',))
            for row in r._all(f'SELECT s.id FROM msa.summary_shares s WHERE s.user_id=%s AND s.hcp_id=%s AND {ACTIVE}', (r.owner, hcp_id)):
                r.revoke_access(row['id'], summary=True)
            expires_at = datetime.now(timezone.utc) + timedelta(days=expires_in_days) if expires_in_days else None
            text = (f'I consent to share sections {", ".join(chosen)} of summary {summary_id} with provider {hcp_id} '
                    f'until {expires_at.isoformat() if expires_at else "revoked"}.')
            share = r.share_summary(summary_id, hcp_id, evidence('consent.v1', summary_id, text), sections=chosen, expires_at=expires_at)
        return {key: share[key] for key in ('id', 'granted_at', 'expires_at')}

    def revoke(self, share_id):
        return {key: value for key, value in self.repo.revoke_access(share_id, summary=True).items() if key in ('id', 'revoked_at')}

    # Clinician
    def patients(self):
        rows = self._active()
        names = account_names([row['user_id'] for row in rows])
        return [{'id': row['user_id'], 'full_name': names.get(str(row['user_id'])),
                 'granted_at': row['granted_at'], 'expires_at': row['expires_at']} for row in rows]

    def patient_summary(self, patient_id):
        r = self.repo
        with r.domain_transaction():
            rows = self._active(patient_id)
            if not rows:
                raise PermissionError('Summary is not shared with this clinician')
            content = r.shared_summary(rows[0]['id'])
        return {'as_of': content['as_of'], 'sections': [
            {'key': section['key'], 'title': section['title'], 'lines': section['text'].split('\n')} for section in content['sections']]}

    def _active(self, patient_id=None):
        r = self.repo
        with r.domain_transaction():
            return r._all(f'''SELECT * FROM (SELECT DISTINCT ON (s.user_id) s.id,s.user_id,s.granted_at,s.expires_at
                FROM msa.summary_shares s WHERE s.hcp_id=%s AND {ACTIVE} AND (%s::uuid IS NULL OR s.user_id=%s)
                ORDER BY s.user_id,s.granted_at DESC,s.id) latest ORDER BY granted_at DESC,id''', (r.owner, patient_id, patient_id))
