"""Patient health summary (UC-12): drafted from stored records, saved once the patient confirms it."""
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
from zoneinfo import ZoneInfo

from module5_reminders.service import ReminderService
from patient_record.history import OUTDATED_ENTRY
from patient_record.profile import PROFILE_CHANGED, ProfileService
from shared.db.errors import DomainConflict

ZONE = ZoneInfo('Asia/Ho_Chi_Minh')
ADHERENCE_DAYS = 30
GENERATION = {'schema': 'summary-generation.v4', 'generator_version': 'patient-record-summary.v1',
              'template_version': 'vi.v1', 'model_ref': None, 'limitations': []}
CATEGORIES = {'allergies': 'Dị ứng', 'conditions': 'Bệnh nền', 'medication_use': 'Thuốc đã và đang dùng',
              'adverse_reactions': 'Phản ứng có hại của thuốc', 'lifestyle': 'Gia đình và lối sống',
              'measurements': 'Chỉ số sức khỏe'}
STATES = {'NONE_REPORTED': 'Không có', 'UNKNOWN': 'Chưa rõ', 'NOT_PROVIDED': 'Chưa khai báo'}
SOURCES = {'SELF': 'tự khai', 'CLINICIAN': 'bác sĩ cho biết', 'DOCUMENT': 'theo giấy tờ y tế'}
USES = {'CURRENT': 'đang dùng', 'DISCONTINUED': 'đã ngừng', 'UNKNOWN': 'chưa rõ còn dùng không'}
SEVERITIES = {'CONTRAINDICATED': 'Chống chỉ định', 'MAJOR': 'Nghiêm trọng', 'MODERATE': 'Trung bình',
              'MINOR': 'Nhẹ', 'UNKNOWN': 'Chưa rõ mức độ'}
FINDINGS = {'DDI': 'tương tác thuốc', 'DUPLICATE_INGREDIENT': 'trùng hoạt chất', 'UNRESOLVED': 'chưa nhận diện được thuốc',
            'SOURCE_CONFLICT': 'các nguồn dữ liệu không thống nhất', 'COVERAGE_LIMITATION': 'chưa đủ dữ liệu để kiểm tra',
            'SYSTEM_ISSUE': 'lỗi khi kiểm tra'}


class NoSummaryData(DomainConflict):
    """The patient has neither a confirmed medicine nor a declared health detail."""


def _day(value):
    if isinstance(value, str):
        value = date.fromisoformat(value)
    elif isinstance(value, datetime):
        value = value.astimezone(ZONE).date()
    return value.strftime('%d/%m/%Y')


def _section(key, title, lines, sources):
    return {'key': key, 'title': title, 'text': '\n'.join(lines), 'source_keys': sources}


def _health_item(item):
    notes = [USES[item['use_status']]] if item.get('use_status') else []
    notes += [f'{word} {_day(item[key])}' for word, key in (('từ', 'start_date'), ('đến', 'end_date')) if item.get(key)]
    notes.append(SOURCES[item['source']])
    if item['uncertain']:
        notes.append('chưa chắc chắn')
    return f"{item['text']} ({', '.join(notes)})"


def _profile_lines(profile):
    lines = []
    for key, label in CATEGORIES.items():
        record = profile[key]
        if record['state'] == 'KNOWN':
            lines.append(f"{label}: {'; '.join(map(_health_item, record['items']))}")
        # Missing allergies and conditions matter to a reader; the other categories are optional.
        elif record['state'] != 'NOT_PROVIDED' or key in ('allergies', 'conditions'):
            lines.append(f"{label}: {STATES[record['state']]}")
    updated = [record['updated_at'] for record in profile.values() if record['updated_at']]
    return lines + ([f'Cập nhật {_day(max(updated))}'] if updated else [])


def _medicine_name(fields):
    return fields.get('name_raw') or 'Thuốc chưa rõ tên'


def _medicine_line(row):
    fields = row['medication_fields']
    name = ' '.join(filter(None, (_medicine_name(fields), fields.get('strength_raw'))))
    return f"{', '.join(filter(None, (name, fields.get('dose_raw'), fields.get('instructions_raw'))))} (xác nhận {_day(row['confirmed_at'])})"


def _safety_lines(assessment, findings, missing):
    if assessment is None:
        return ['Chưa kiểm tra an toàn thuốc']
    when = _day(assessment['finished_at'])
    lines = [f"{SEVERITIES[f['severity']]}: {FINDINGS[f['finding_type']]}" +
             (f" ({', '.join(name or 'Thuốc chưa rõ tên' for name in f['names'])})" if f['names'] else '') for f in findings]
    if assessment['execution_status'] == 'FAILED':
        lines.append('Lần kiểm tra bị lỗi, kết quả chưa đầy đủ')
    elif assessment['coverage'] not in ('ASSESSED', 'NOT_APPLICABLE'):
        lines.append('Chưa kiểm tra đủ do thiếu dữ liệu')
    elif not findings:
        lines.append('Chưa thấy cảnh báo, điều này không có nghĩa là an toàn')
    if assessment['outdated']:
        lines.append('Danh sách thuốc đã thay đổi sau lần kiểm tra này')
    if assessment['profile_changed']:
        lines.append('Thông tin sức khỏe đã thay đổi sau lần kiểm tra này')
    if missing:
        lines.append(f"Chưa được kiểm tra: {', '.join(missing)}")
    return [f'Kiểm tra ngày {when}', *lines]


def _adherence_lines(doses):
    if not doses:
        return [f'Không có lần uống nào đến hạn trong {ADHERENCE_DAYS} ngày qua']
    taken, skipped = (sum(dose['status'] == status for dose in doses) for status in ('TAKEN', 'SKIPPED'))
    lines = [f'{ADHERENCE_DAYS} ngày qua: đã uống {taken}/{len(doses)} lần đến hạn']
    if skipped:
        lines.append(f'Bỏ qua: {skipped} lần')
    if len(doses) - taken - skipped:
        lines.append(f'Quên hoặc chưa ghi nhận: {len(doses) - taken - skipped} lần')
    return lines


def _records(manifest):
    """The stored records a summary relies on. Adherence changes by itself as time passes."""
    return {(s['kind'], s['id'], s['digest']) for s in manifest['sources'] if s['kind'] != 'EXTERNAL_DOCUMENT'}


class SummaryService:
    def __init__(self, repo):
        self.repo = repo

    def overview(self):
        """The latest confirmed summary, whether newer records exist, and all versions."""
        r = self.repo
        with r.domain_transaction():
            rows = r._all('''SELECT id,version_no,confirmed_at FROM msa.patient_health_summaries
                WHERE user_id=%s ORDER BY confirmed_at DESC,version_no DESC''', (r.owner,))
            if not rows:
                return {'latest': None, 'outdated': False, 'versions': []}
            latest = r._owned('patient_health_summaries', rows[0]['id'])
            return {'latest': self._view(latest), 'outdated': _records(self._manifest()) != _records(latest['source_manifest']),
                    'versions': [{'id': row['id'], 'version': row['version_no'], 'confirmed_at': row['confirmed_at']} for row in rows]}

    def get(self, summary_id):
        with self.repo.domain_transaction():
            return self._view(self.repo._owned('patient_health_summaries', summary_id))

    def draft(self):
        r = self.repo
        content, manifest = self._build()
        with r.domain_transaction():
            previous = r._one('''SELECT * FROM msa.workflow_instances WHERE user_id=%s AND workflow_type='PATIENT_SUMMARY'
                ORDER BY created_at DESC,id DESC LIMIT 1''', (r.owner,))
        workflow = previous
        if previous is None or previous['state'] not in ('COLLECTING', 'CLARIFYING', 'AWAITING_CONFIRMATION'):
            # All summaries of a patient share one conversation instead of adding one per draft.
            conversation = previous['conversation_id'] if previous else r.create_conversation()['id']
            workflow = r.create_workflow(conversation, 'PATIENT_SUMMARY')
        row = r.prepare_summary(workflow['id'], content, manifest, GENERATION, expected_revision=workflow['revision'])
        draft = row['context']['draft']
        return {'workflow_id': row['id'], 'draft_revision': draft['draft_revision'], 'generated_at': draft['generated_at'],
                'digest': row['context']['pending_confirmation']['payload_digest'], **self._content(content)}

    def confirm(self, workflow_id, draft_revision, digest, request_key, confirm):
        if confirm is not True:
            raise DomainConflict('Explicit confirmation required')
        r = self.repo
        with r.domain_transaction():
            saved = r._one('SELECT * FROM msa.patient_health_summaries WHERE user_id=%s AND confirmation_key=%s', (r.owner, request_key))
            if saved:  # The same click sent again, for example after a lost response.
                if saved['workflow_id'] != workflow_id or saved['confirmation_digest'] != digest:
                    raise DomainConflict('Summary confirmation key reused')
                return self._view(saved)
            draft = r._owned('workflow_instances', workflow_id)['context'].get('draft')
            if not draft or _records(draft['source_manifest']) != _records(self._manifest()):
                raise DomainConflict('Health records changed after this draft; create the draft again')
            latest = r._one('''SELECT id FROM msa.patient_health_summaries WHERE user_id=%s
                ORDER BY confirmed_at DESC,version_no DESC LIMIT 1''', (r.owner,))
        sources = {s['kind']: s['id'] for s in draft['source_manifest']['sources']}
        return self._view(r.confirm_summary(workflow_id, digest, draft_revision, request_key, explicit_confirmation=True,
            supersedes=latest['id'] if latest else None, snapshot=sources.get('SNAPSHOT'), assessment=sources.get('ASSESSMENT')))

    def _manifest(self):
        try:
            return self._build()[1]
        except NoSummaryData:
            return {'sources': []}

    def _build(self, now=None):
        now = now or datetime.now(timezone.utc)
        r = self.repo
        with r.domain_transaction():
            profile = ProfileService(r).get()
            medicines = r._all('''SELECT e.id,e.item_id,e.medication_fields,e.confirmed_at,e.content_digest FROM msa.medication_entry_versions e
                WHERE e.user_id=%s AND e.confirmed_at IS NOT NULL AND NOT EXISTS(SELECT FROM msa.medication_entry_versions n
                    WHERE n.item_id=e.item_id AND n.version_no>e.version_no) ORDER BY e.confirmed_at,e.id''', (r.owner,))
            health = {key: r.manifest_source('HEALTH_SOURCE', record['version'], f'profile-{key}', scope=CATEGORIES[key])
                      for key, record in profile.items() if record['version']}
            if not medicines and not health:
                raise NoSummaryData('Declare health information or confirm a medicine first')
            waiting = r._one('''SELECT count(*) AS n FROM msa.medication_entry_versions e WHERE e.user_id=%s AND e.confirmed_at IS NULL
                AND NOT EXISTS(SELECT FROM msa.medication_entry_versions n WHERE n.item_id=e.item_id AND n.version_no>e.version_no)''',
                (r.owner,))['n']
            entries = [r.manifest_source('ENTRY_VERSION', row['id'], f'medicine-{index}') for index, row in enumerate(medicines, 1)]
            assessment = r._one(f'''SELECT a.id,a.snapshot_id,a.finished_at,a.execution_status,msa.coverage(a.check_results) AS coverage,
                (SELECT coalesce(bool_or({OUTDATED_ENTRY}),false) FROM msa.snapshot_entries se
                 JOIN msa.medication_entry_versions e ON e.id=se.entry_version_id WHERE se.snapshot_id=a.snapshot_id) AS outdated,{PROFILE_CHANGED} AS profile_changed,
                ARRAY(SELECT e.item_id FROM msa.snapshot_entries se JOIN msa.medication_entry_versions e ON e.id=se.entry_version_id
                 WHERE se.snapshot_id=a.snapshot_id) AS items
                FROM msa.safety_assessments a WHERE a.user_id=%s AND a.execution_status<>'RUNNING'
                ORDER BY a.finished_at DESC,a.id DESC LIMIT 1''', (r.owner,))
            findings, checked = [], []
            if assessment:
                findings = r._all('''SELECT f.finding_type,f.severity,ARRAY(SELECT coalesce(e.medication_fields->>'name_raw','')
                    FROM msa.finding_entries fe JOIN msa.medication_entry_versions e ON e.id=fe.entry_version_id
                    WHERE fe.finding_id=f.id ORDER BY 1) AS names FROM msa.safety_findings f WHERE f.assessment_id=%s
                    ORDER BY array_position(ARRAY['CONTRAINDICATED','MAJOR','MODERATE','MINOR','UNKNOWN'],f.severity),f.recorded_at,f.id''',
                    (assessment['id'],))
                checked = [r.manifest_source('SNAPSHOT', assessment['snapshot_id'], 'checked-medicines'),
                           r.manifest_source('ASSESSMENT', assessment['id'], 'assessment')]
            # Same rule as the adherence rate: a dose counts one hour after its time.
            doses = [dose for dose in ReminderService(r).history(ADHERENCE_DAYS, now)
                     if dose['scheduled_for'] <= now - timedelta(minutes=60)]
        record = [[str(dose['schedule_id']), dose['scheduled_for'].isoformat(), dose['status'], str(dose['record_id'] or '')] for dose in doses]
        digest = sha256(json.dumps(record).encode()).hexdigest()
        # The manifest has no kind for dose records, so the calculation is referenced by its own hash.
        adherence = {'key': 'adherence', 'kind': 'EXTERNAL_DOCUMENT', 'id': None, 'digest': digest, 'scope': f'Dose records, last {ADHERENCE_DAYS} days',
                     'locator': {'uri': 'msa://dose-records', 'artifact_sha256': digest}}
        missing = [_medicine_name(row['medication_fields']) for row in medicines if assessment and row['item_id'] not in assessment['items']]
        lines = [_medicine_line(row) for row in medicines] or ['Chưa có thuốc đã xác nhận']
        if waiting:
            lines.append(f'{waiting} thuốc đang chờ xác nhận, chưa đưa vào bản này')
        safety = _safety_lines(assessment, findings, missing)
        gaps = [f'{CATEGORIES[key]}: {STATES[profile[key]["state"]].lower()}' for key in ('allergies', 'conditions')
                if profile[key]['state'] in ('NOT_PROVIDED', 'UNKNOWN')]
        context = {key: {'state': 'UNKNOWN' if profile[key]['state'] == 'NOT_PROVIDED' else profile[key]['state'],
                         'items': profile[key]['items']} for key in ('conditions', 'allergies')}
        content = {'schema': 'patient-summary.v4', 'as_of': now.astimezone(ZONE).date().isoformat(), 'patient_context': {}, **context,
            'medications': [{**{key: row['medication_fields'].get(f'{key}_raw') for key in ('name', 'strength', 'dose', 'instructions')},
                             'source_keys': [source['key']]} for row, source in zip(medicines, entries)],
            'safety_findings': [{'type': f['finding_type'], 'severity': f['severity'], 'names': f['names'], 'source_keys': ['assessment']}
                                for f in findings],
            'limitations': gaps,
            'sections': [_section('profile', 'Thông tin sức khỏe', _profile_lines(profile), [s['key'] for s in health.values()]),
                         _section('medications', 'Thuốc đã xác nhận', lines, [s['key'] for s in entries]),
                         _section('safety', 'Kiểm tra an toàn thuốc', safety, [s['key'] for s in checked]),
                         _section('adherence', 'Tuân thủ dùng thuốc', _adherence_lines(doses), ['adherence'])]}
        return content, {'schema': 'summary-manifest.v4', 'sources': [*health.values(), *entries, *checked, adherence]}

    @staticmethod
    def _content(content):
        return {'as_of': content['as_of'], 'gaps': content['limitations'],
                'sections': [{'key': s['key'], 'title': s['title'], 'lines': s['text'].split('\n')} for s in content['sections']]}

    def _view(self, row):
        return {'id': row['id'], 'version': row['version_no'], 'confirmed_at': row['confirmed_at'], **self._content(row['summary_content'])}
