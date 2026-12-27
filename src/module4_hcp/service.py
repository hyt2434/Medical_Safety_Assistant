"""Case workflows using the existing audited domain repository."""
from hashlib import sha256
from uuid import UUID
from shared.db.errors import DomainConflict


def evidence(schema, case_id, text):
    return {'schema': schema, 'sources': [{
        'locator': f'msa://{schema.split(".")[0]}/{case_id}',
        'sha256': sha256(text.encode()).hexdigest()}]}


class HcpService:
    def __init__(self, repo):
        self.repo = repo

    def providers(self, hcp_id=None):
        from datetime import datetime, timezone
        from sqlalchemy import select, or_
        from shared.auth.db import transaction
        from shared.auth.models import User, UserRole, Role
        with transaction() as db:
            query = select(User.user_id, User.full_name).join(
                UserRole, UserRole.user_id == User.user_id).join(Role).where(
                Role.role_code == 'hcp', User.account_status == 'active',
                UserRole.revoked_at.is_(None),
                UserRole.granted_at <= datetime.now(timezone.utc),
                or_(UserRole.expires_at.is_(None), UserRole.expires_at > datetime.now(timezone.utc))
            ).distinct()
            if hcp_id is not None:
                query = query.where(User.user_id == str(hcp_id))
            candidates = db.execute(query).all()
        candidates = [(uid, name) for uid, name in candidates if str(uid) != str(self.repo.owner)]
        if not candidates:
            return []
        with self.repo.domain_transaction():
            linked = {str(row['id']) for row in self.repo._all(
                'SELECT id FROM identity.users WHERE id = ANY(%s)',
                ([UUID(str(uid)) for uid, _ in candidates],))}
            return [{'id': uid, 'full_name': name} for uid, name in candidates if str(uid) in linked]

    def create(self, kind, hcp_id, consent, assessment_id=None, schedule_id=None,
               times=None, dose_raw=None, timezone=None):
        if consent is not True:
            raise DomainConflict('Explicit patient consent required')
        if not any(str(p['id']) == str(hcp_id) for p in self.providers(hcp_id=hcp_id)):
            raise DomainConflict('Choose an active linked healthcare provider')
        r = self.repo
        with r.domain_transaction():
            if kind == 'SAFETY' and assessment_id is None:
                raise DomainConflict('Safety review requires a completed assessment')
            if assessment_id:
                assessment = r._owned('safety_assessments', assessment_id)
                if kind == 'SAFETY' and assessment['execution_status'] != 'COMPLETED':
                    raise DomainConflict('Safety review requires a completed assessment')
            if kind == 'SCHEDULE':
                from module5_reminders.service import latest_assessment, lock_medication
                item = lock_medication(r, schedule_id)
                base = r._owned('medication_schedules', schedule_id)
                # msa.schedule_request_guard enforces the same rule; this gives the readable message.
                if r._one('''SELECT c.id FROM msa.review_cases c
                    JOIN msa.medication_schedules s ON s.id=c.schedule_id
                    JOIN msa.medication_entry_versions e ON e.id=s.entry_version_id
                    WHERE c.user_id=%s AND e.item_id=%s AND c.status NOT IN ('CLOSED','CANCELLED')
                    AND NOT EXISTS(SELECT FROM msa.review_outcomes o WHERE o.case_id=c.id)''', (r.owner, item)):
                    raise DomainConflict('A schedule request for this medication is still waiting for a decision')
                entry = r._one('''SELECT id,confirmed_at FROM msa.medication_entry_versions
                    WHERE user_id=%s AND item_id=%s ORDER BY version_no DESC LIMIT 1''', (r.owner, item))
                if entry['confirmed_at'] is None:
                    raise DomainConflict('Confirm the latest medication details before requesting a schedule change')
                if assessment_id is None:
                    assessment_id = latest_assessment(r, entry['id'])
                if not r._one('''SELECT a.id FROM msa.safety_assessments a
                    JOIN msa.snapshot_entries se ON se.snapshot_id=a.snapshot_id AND se.user_id=a.user_id
                    WHERE a.id=%s AND a.user_id=%s AND a.execution_status='COMPLETED' AND se.entry_version_id=%s''',
                    (assessment_id, r.owner, entry['id'])):
                    raise DomainConflict('Completed assessment for this exact medication is required')
                # The proposal does not supersede the current schedule, which stays usable during review.
                details = {**base['schedule_details'], **({'times': times} if times else {}),
                           **({'dose_raw': dose_raw} if dose_raw else {})}
                schedule_id = r.save_schedule(entry['id'], details, timezone or base['timezone'],
                                              origin='PROPOSED_CHANGE')['id']
            row = r.create_case(kind, assessment=assessment_id, schedule=schedule_id)
            consent_text = f'I consent to share case {row["id"]} with provider {hcp_id} for {kind} review.'
            r.grant_case_access(row['id'], hcp_id, evidence('consent.v1', row['id'], consent_text))
            return r.assign_case(row['id'], hcp_id)

    def withdraw(self, case_id):
        """Let the patient take back a request that the clinician has not decided."""
        r = self.repo
        with r.domain_transaction():
            case = r._owned('review_cases', case_id, lock=True)
            if case['status'] in ('CLOSED', 'CANCELLED') or r._one(
                    'SELECT id FROM msa.review_outcomes WHERE case_id=%s', (case_id,)):
                raise DomainConflict('Only a request that is still waiting for a decision can be withdrawn')
            return r._one('''UPDATE msa.review_cases
                SET status='CANCELLED',closed_at=clock_timestamp(),updated_at=clock_timestamp()
                WHERE id=%s AND user_id=%s RETURNING *''', (case_id, r.owner))

    def cases(self, *, mine=False):
        r = self.repo
        with r.domain_transaction():
            return r._all('''SELECT c.*, (SELECT to_jsonb(o) FROM msa.review_outcomes o
                WHERE o.case_id=c.id ORDER BY reviewed_at DESC,id DESC LIMIT 1) AS latest_outcome
                FROM msa.review_cases c WHERE ''' + ('c.user_id=%s' if mine else 'c.assigned_hcp_id=%s') +
                ' AND msa.can_access_case(c.id,c.user_id) ORDER BY c.created_at DESC,c.id', (r.owner,))

    def detail(self, case_id):
        r = self.repo
        with r.domain_transaction():
            row = r._one('SELECT * FROM msa.review_cases WHERE id=%s AND msa.can_access_case(id,user_id)', (case_id,))
            if row is None:
                raise PermissionError('Case access denied')
            row['schedule'] = r._one('''SELECT s.*, e.medication_fields->>'name_raw' AS name
                FROM msa.medication_schedules s JOIN msa.medication_entry_versions e ON e.id=s.entry_version_id
                WHERE s.id=%s''', (row['schedule_id'],)) if row['schedule_id'] else None
            row['assessment'] = r._one('SELECT * FROM msa.safety_assessments WHERE id=%s', (row['safety_assessment_id'],)) if row['safety_assessment_id'] else None
            row['medications'] = r._all('''SELECT e.id,e.medication_fields FROM msa.medication_entry_versions e
                JOIN msa.snapshot_entries se ON se.entry_version_id=e.id
                JOIN msa.safety_assessments a ON a.snapshot_id=se.snapshot_id WHERE a.id=%s''', (row['safety_assessment_id'],))
            row['findings'] = r._all('''SELECT f.*, ARRAY(SELECT e.medication_fields->>'name_raw' FROM msa.finding_entries fe
                JOIN msa.medication_entry_versions e ON e.id=fe.entry_version_id
                WHERE fe.finding_id=f.id ORDER BY 1) AS medicines
                FROM msa.safety_findings f WHERE f.assessment_id=%s
                ORDER BY array_position(ARRAY['CONTRAINDICATED','MAJOR','MODERATE','MINOR'],f.severity) NULLS LAST, f.id''',
                (row['safety_assessment_id'],))
            row['messages'] = r._all('SELECT * FROM msa.review_case_messages WHERE case_id=%s ORDER BY sent_at,id', (case_id,))
            row['outcomes'] = r._all('SELECT * FROM msa.review_outcomes WHERE case_id=%s ORDER BY reviewed_at,id', (case_id,))
            return row

    def message(self, case_id, text):
        if not text.strip():
            raise DomainConflict('Message cannot be blank')
        return self.repo.case_message(case_id, text.strip())

    def review(self, case_id, decision, notes):
        """Record the clinician's outcome; patient activation owns case closure."""
        r = self.repo
        with r.domain_transaction():
            # Serialize outcomes for this case without updating the patient-owned row.
            case = r._one('''SELECT id,assigned_hcp_id FROM msa.review_cases
                WHERE id=%s AND msa.can_access_case(id,user_id) FOR UPDATE''', (case_id,))
            # Read access (for example the patient's own) is not enough to decide the case.
            if case is None or str(case['assigned_hcp_id']) != str(r.owner):
                raise PermissionError('Case access denied')
            if r._one('SELECT id FROM msa.review_outcomes WHERE case_id=%s', (case_id,)):
                raise DomainConflict('Case already has a review outcome')
            return r.record_review(
                case_id, decision,
                evidence('review-evidence.v1', case_id, f'{decision}\n{notes}'),
                notes=notes,
            )
