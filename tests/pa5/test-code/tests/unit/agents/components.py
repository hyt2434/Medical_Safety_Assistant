"""What each testing agent knows about its component: source files, existing tests and the rules to test.

Field limits and expected values are written down here from the requirements, not read from the application.
"""
from dataclasses import dataclass, field

UUID1 = "ID"


@dataclass
class Rule:
    """A function and its partitions: (label, call, expected value or exception type)."""
    target: str
    cases: list


@dataclass
class Contract:
    """A request body: a valid example and the limits of its fields."""
    target: str
    base: str
    fields: dict
    optional: tuple = ()

    def cases(self):
        rows = [('normal: valid request', 'None', True), ('error: unknown field', "v.update(unexpected='x')", False)]
        rows += [(f'error: {name} missing', f'v.pop({name!r})', False) for name in self.fields if name not in self.optional]
        for name, limits in self.fields.items():
            rows += [(label.format(name), f'v.update({name}={value})', accepted) for label, value, accepted in limits]
        return rows


def text(low, high, blank=False):
    rows = [('boundary: {} at minimum', f"'a' * {low}", True), ('boundary: {} at maximum', f"'a' * {high}", True),
            ('boundary: {} above maximum', f"'a' * {high + 1}", False), ('error: {} is null', 'None', False)]
    if low:
        rows.insert(0, ('boundary: {} below minimum', f"'a' * {low - 1}", False))
    return rows + ([('error: {} only spaces', "'   '", False)] if blank else [])


def number(low, high=None):
    rows = [('boundary: {} below minimum', str(low - 1), False), ('boundary: {} at minimum', str(low), True), ('error: {} not a number', "'x'", False)]
    return rows + ([('boundary: {} at maximum', str(high), True), ('boundary: {} above maximum', str(high + 1), False)] if high else [])


def day(low, high):
    return [('boundary: {} at first day', repr(low), True), ('boundary: {} at last day', repr(high), True), ('normal: {} left empty', 'None', True),
            ('boundary: {} before first day', "'1999-12-31'", False), ('boundary: {} after last day', "'2101-01-01'", False), ('error: {} not a calendar day', "'2026-02-30'", False)]


def choice(*values):
    return [(f'normal: {{}} = {v}', repr(v), True) for v in values] + [('error: {} unknown value', "'SOMETHING_ELSE'", False), ('error: {} is empty', "''", False)]


def agreed():
    return [('error: {} refused', 'False', False), ('error: {} is null', 'None', False)]


def flag():
    return [('normal: {} on', 'True', True), ('normal: {} off', 'False', True), ('error: {} is text', "'perhaps'", False), ('error: {} is null', 'None', False)]


def identifier():
    return [('error: {} not an identifier', "'42'", False), ('error: {} is empty', "''", False)]


@dataclass
class Component:
    id: str
    slug: str
    name: str
    sources: list
    tests: list
    targets: list
    web: bool = False
    setup: list = field(default_factory=list)


ROUTES = 'apps.backend.api.routes.'
EMAIL = [('boundary: {} shortest', "'a@b'", True), ('boundary: {} too short', "'@a'", False), ('boundary: {} at 200 characters', "'a' * 198 + '@b'", True),
         ('boundary: {} at 201 characters', "'a' * 199 + '@b'", False), ('error: {} without @', "'mai.example.com'", False), ('error: {} with a space', "'mai demo@example.com'", False)]
TIMES = [('boundary: {} first minute', "['00:00']", True), ('boundary: {} last minute', "['23:59']", True), ('boundary: {} hour 24', "['24:00']", False),
         ('boundary: {} minute 60', "['08:60']", False), ('boundary: {} none', '[]', False), ('boundary: {} 24 times', "[f'{h:02d}:00' for h in range(24)]", True),
         ('boundary: {} 25 times', "[f'{h:02d}:00' for h in range(24)] + ['23:30']", False), ('error: {} repeated', "['08:00', '08:00']", False), ('error: {} one digit hour', "['8:00']", False)]
ZONE = [('normal: {} Vietnam', "'Asia/Ho_Chi_Minh'", True), ('error: {} unknown', "'Asia/Nowhere'", False)]

COMPONENTS = [
    Component('A01', 'conversation', 'Conversation and NLP', ['src/module1_intake/nlp/*', 'src/shared/resource_cache.py'],
              ['tests/unit/test_nlp*.py', 'tests/unit/test_chat*.py', 'tests/unit/test_rag_g5.py', 'tests/unit/test_safety_gate.py', 'tests/unit/test_turn_router.py',
               'tests/unit/test_presentation.py', 'tests/unit/test_g0*.py', 'tests/unit/test_g4_performance.py', 'tests/unit/test_catalog_lookup.py', 'tests/unit/test_indication_approvals.py'], [
        Rule('module1_intake.nlp.understanding.safety_gate:assess', [
            ('normal: medicine question is no emergency', "f('Thuốc Hatacil 500 dùng để làm gì?').emergency", 'False'),
            ('normal: breathing difficulty', "f('Tôi đang khó thở dữ dội').emergency", 'True'),
            ('normal: chest pain', "f('Tôi bị đau ngực dữ dội').emergency", 'True'),
            ('normal: written without accents', "f('toi kho tho qua').emergency", 'True'),
            ('error: empty message', "f('').emergency", 'False')]),
        Rule('module1_intake.nlp.understanding.routing:is_confirmation', [
            ('normal: complete confirmation', "f('Tôi xác nhận danh sách thuốc')", 'True'), ('error: question is no confirmation', "f('Xác nhận?')", 'False'),
            ('error: confirmation with a change', "f('Xác nhận nhưng đổi liều')", 'False'), ('boundary: empty message', "f('')", 'False')]),
        Rule('module1_intake.nlp.understanding.routing:thanks', [
            ('normal: thanks', "f('Cảm ơn')", 'True'), ('error: thanks with a question', "f('Cảm ơn, thuốc này có hại không')", 'False'), ('boundary: empty message', "f('')", 'False')]),
        Rule('module1_intake.nlp.understanding.corrections:entry_number', [
            ('normal: digit', "f('thuoc 2')", '2'), ('normal: ordinal word', "f('thuoc thu hai')", '2'), ('error: two entries named', "f('thuoc 1 va thuoc 2')", 'None'), ('boundary: no entry', "f('')", 'None')]),
        Contract(ROUTES + 'intake:RevisionRequest', "{'revision': 1}", {'revision': number(1)})]),
    Component('A02', 'capture', 'OCR, manual entry and voice', ['src/module1_intake/ocr/*', 'src/module1_intake/manual_input/*', 'src/module1_intake/voice/*', 'apps/backend/api/medication_spelling.py'],
              ['tests/backend/test_*ocr*.py', 'tests/backend/test_field_evidence.py', 'tests/backend/test_headerless.py', 'tests/backend/test_image_input.py', 'tests/backend/test_medication_spelling.py',
               'tests/backend/test_numbered_layout.py', 'tests/backend/test_preprocessing.py', 'tests/backend/test_product_retry.py', 'tests/backend/test_quantity_only.py', 'tests/backend/test_receipt_*.py',
               'tests/backend/test_region_retry.py', 'tests/backend/test_row_anchored.py', 'tests/backend/test_strength_table.py', 'tests/backend/test_tesseract_session.py', 'tests/backend/test_usage_list.py',
               'tests/unit/module1_intake/test_*.py'], [
        Rule('module1_intake.manual_input.text_utils:normalize', [
            ('normal: accents and case', "f('  Đau  Đầu ')", "'dau dau'"), ('boundary: empty', "f('')", "''"), ('error: null', 'f(None)', "''")]),
        Rule('module1_intake.manual_input.text_utils:compact', [
            ('normal: punctuation', "f('T-Esom 20')", "'tesom20'"), ('boundary: only punctuation', "f('-- /')", "''")]),
        Rule('module1_intake.manual_input.suggest:_max_distance', [
            ('boundary: 3 letters', 'f(3)', '0'), ('boundary: 4 letters', 'f(4)', '1'), ('boundary: 5 letters', 'f(5)', '1'), ('boundary: 6 letters', 'f(6)', '2'), ('normal: 20 letters', 'f(20)', '2')]),
        Rule('module1_intake.voice.asr:whisper_language', [('normal: Vietnamese', "f('vi-VN')", "'vi'"), ('normal: English', "f('en-US')", "'en'"), ('boundary: no region', "f('VI')", "'vi'")]),
        Rule('module1_intake.voice.asr:_to_bytes', [
            ('normal: base64', "f('QUJD')", "b'ABC'"), ('normal: browser data address', "f('data:audio/wav;base64,QUJD')", "b'ABC'"), ('boundary: exactly 15 MB', 'len(f(bytes(15 * 1024 * 1024)))', '15 * 1024 * 1024'),
            ('boundary: one byte above 15 MB', 'f(bytes(15 * 1024 * 1024 + 1))', 'Exception'), ('error: empty recording', "f(b'')", 'Exception'), ('error: not base64', "f('***')", 'Exception'), ('error: wrong type', 'f(5)', 'Exception')]),
        Rule('module1_intake.voice.asr:differing_numbers', [
            ('normal: same strength', "f('uống 5 mg', 'uống 5 mg')", '()'), ('normal: digit and word agree', "f('5 mg', 'năm mg')", '()'), ('error: strengths differ', "f('uống 5 mg', 'uống 50 mg')", "('5', '50')")])]),
    Component('A03', 'identification', 'Medication identification', ['src/module2_medications/*'],
              ['tests/unit/module2/test_*.py', 'tests/unit/test_source_integration.py', 'tests/unit/test_g086_*.py', 'tests/unit/test_g089_quarantine_integrity.py'], [
        Rule('module2_medications.text:registration', [
            ('normal: old number', "f('VD-12345-10')", "'VD-12345-10'"), ('normal: lower case', "f('vd-12345-10')", "'VD-12345-10'"), ('boundary: 12 digits', "f('893100000123')", "'893100000123'"),
            ('boundary: 11 digits', "f('89310000012')", 'None'), ('boundary: 13 digits', "f('8931000001234')", 'None'), ('error: comment after number', "f('VD-12345-10 còn hạn')", 'None'), ('error: empty', "f('')", 'None')]),
        Rule('module2_medications.text:strength_signature', [
            ('normal: gram equals 1000 mg', "f('1 g') == f('1000 mg')", 'True'), ('normal: 5 mg is not 50 mg', "f('5 mg') == f('50 mg')", 'False'), ('normal: ratio', "f('250 mg/5 ml') == f('50 mg/ml')", 'True'),
            ('error: ambiguous thousands', "f('1,578 g')[0]", "'raw'"), ('error: empty', "f('')", "('raw', '')")]),
        Rule('module2_medications.ingredients:_split', [
            ('normal: two ingredients', "f('Amoxicillin; Acid clavulanic')", "['Amoxicillin', 'Acid clavulanic']"), ('boundary: decimal comma kept', "f('Vitamin B 2,5 mg')", "['Vitamin B 2,5 mg']"),
            ('boundary: comma in parentheses kept', "f('A (B, C)')", "['A (B, C)']"), ('error: open parenthesis', "f('A (B')", 'ValueError'), ('error: empty part', "f('A;;B')", 'ValueError')]),
        Rule('module2_medications.text:review_name_compatible', [
            ('boundary: 3 letters', "f('abc', 'abc')", 'False'), ('normal: release word differs', "f('metformin xr', 'metformin sr')", 'False'), ('boundary: 121 letters', "f('a' * 121, 'a' * 121)", 'False'),
            ('error: strength differs', "f('vascam 5', 'vascam 10')", 'False')])]),
    Component('A04', 'interactions', 'Interaction assessment (DDInter)', ['src/module3_interactions/*'], ['tests/unit/module3/test_*.py'], [
        Rule('module3_interactions.engine:valid_id', [
            ('normal: identifier', "f('DDInter1')", 'True'), ('error: no number', "f('DDInter')", 'False'), ('error: lower case', "f('ddinter1')", 'False'), ('error: text around it', "f(' DDInter1')", 'False'), ('error: null', 'f(None)', 'False')]),
        Rule('module3_interactions.engine:pair_key', [('normal: order does not matter', "f('B', 'A') == f('A', 'B')", 'True'), ('boundary: same drug twice', "f('A', 'A')", "('A', 'A')")]),
        Rule('module3_interactions.engine:prescription_ids', [
            ('normal: list', "f({'prescription_ids': ['p1', 'p2']})", "['p1', 'p2']"), ('error: blanks dropped', "f({'prescription_ids': [' ', 3, 'p1']})", "['p1']"), ('error: missing', 'f({})', '[]')]),
        Rule('module3_interactions.engine:BoundedDataset', [
            ('boundary: no rows', "f([], {'loaded_rows': 0})", 'ValueError'), ('boundary: limit 0', "f([{}], {'loaded_rows': 1}, row_limit=0)", 'ValueError'),
            ('boundary: one row above the limit', "f([{}] * 11, {'loaded_rows': 11})", 'ValueError'), ('error: unexpected columns', "f([{'x': 1}], {'loaded_rows': 1})", 'ValueError')])]),
    Component('A05', 'care', 'HCP review, support and reference review', ['src/module4_hcp/*', 'src/support/*', 'src/reference_review/*', 'apps/backend/api/routes/hcp.py', 'apps/backend/api/routes/support.py', 'apps/backend/api/routes/reference_review.py'],
              ['tests/backend/test_hcp_*.py', 'tests/backend/test_support.py', 'tests/backend/test_reference_review.py'], [
        Contract(ROUTES + 'hcp:CaseRequest', "{'kind': 'SAFETY', 'assessment_id': ID, 'hcp_id': ID, 'consent': True}",
                 {'kind': [('error: {} needs a schedule', "'SCHEDULE'", False), ('error: {} unknown', "'OTHER'", False)], 'hcp_id': identifier(), 'consent': agreed(), 'assessment_id': [('error: {} is null', 'None', False)]}),
        Contract(ROUTES + 'hcp:MessageRequest', "{'text': 'Chào bác sĩ'}", {'text': text(1, 5000, True)}),
        Contract(ROUTES + 'hcp:ReviewRequest', "{'decision': 'APPROVED', 'notes': 'Đã xem'}", {'decision': choice('APPROVED', 'CHANGES_REQUESTED', 'REJECTED'), 'notes': text(1, 5000, True)}),
        Contract(ROUTES + 'support:ReportRequest', "{'subject': 'Lỗi', 'description': 'Không mở được trang'}", {'subject': text(1, 150, True), 'description': text(1, 4000, True)}),
        Contract(ROUTES + 'support:ReplyRequest', "{'text': 'Đã nhận', 'status': 'IN_PROGRESS'}", {'text': text(1, 4000, True), 'status': choice('IN_PROGRESS', 'AWAITING_USER', 'RESOLVED')}, optional=('status',)),
        Contract(ROUTES + 'support:AssignRequest', "{'staff_id': ID}", {'staff_id': identifier()}),
        Contract(ROUTES + 'reference_review:DecisionRequest', "{'subject_type': 'MEDICATION', 'subject_id': '1', 'decision': 'ACCEPT', 'reason': 'Đúng', 'dataset_build': 'a' * 64}",
                 {'subject_id': text(1, 100), 'decision': choice('ACCEPT', 'REJECT', 'PROPOSE_CORRECTION'), 'reason': text(1, 2000, True),
                  'dataset_build': [('boundary: {} 63 characters', "'a' * 63", False), ('boundary: {} 65 characters', "'a' * 65", False)]})]),
    Component('A06', 'reminders', 'Reminders and adherence', ['src/module5_reminders/*', 'apps/backend/api/routes/reminders.py'], ['tests/unit/module5/test_*.py'], [
        Contract(ROUTES + 'reminders:ScheduleRequest', "{'entry_version_id': ID, 'times': ['08:00'], 'dose_raw': '1 viên', 'timezone': 'Asia/Ho_Chi_Minh', 'confirm': True}",
                 {'entry_version_id': identifier(), 'times': TIMES, 'dose_raw': text(1, 500, True), 'timezone': ZONE, 'confirm': agreed()}),
        Contract(ROUTES + 'reminders:ReminderRequest', "{'enabled': True}", {'enabled': flag()}),
        Contract(ROUTES + 'reminders:DoseRequest', "{'schedule_id': ID, 'scheduled_for': '2026-12-27T08:00:00+07:00', 'status': 'TAKEN'}",
                 {'schedule_id': identifier(), 'status': choice('TAKEN', 'MISSED', 'SKIPPED'), 'scheduled_for': [('error: {} without time zone', "'2026-12-27T08:00:00'", False)]}),
        Rule('module5_reminders.calculations:occurrences', [
            ('boundary: 0 days', 'f([], [], datetime.now(timezone.utc), 0)', 'ValueError'), ('boundary: 1 day', 'f([], [], datetime.now(timezone.utc), 1)', '[]'),
            ('boundary: 366 days', 'f([], [], datetime.now(timezone.utc), 366)', '[]'), ('boundary: 367 days', 'f([], [], datetime.now(timezone.utc), 367)', 'ValueError'), ('error: time without zone', 'f([], [], datetime(2026, 12, 27))', 'ValueError')]),
        Rule('module5_reminders.calculations:adherence', [
            (f'boundary: {minutes} minutes after the dose', "f([{'id': 's', 'item_id': 'i', 'verification_status': 'HCP_VERIFIED', 'timezone': 'Asia/Ho_Chi_Minh', 'schedule_details': {'times': ['08:00']}}], [], "
             f"datetime(2026, 12, 27, 1, 0, tzinfo=timezone.utc) + timedelta(minutes={minutes}), 1)['total_due']", due) for minutes, due in ((59, '0'), (60, '1'), (61, '1'))])]),
    Component('A07', 'record', 'Patient record: profile, cabinet, history, summary, sharing', ['src/patient_record/*', 'apps/backend/api/routes/profile.py', 'apps/backend/api/routes/cabinet.py', 'apps/backend/api/routes/history.py',
              'apps/backend/api/routes/summaries.py', 'apps/backend/api/routes/sharing.py'],
              ['tests/backend/test_cabinet.py', 'tests/backend/test_profile.py', 'tests/backend/test_history.py', 'tests/backend/test_summaries.py', 'tests/backend/test_sharing.py', 'tests/unit/test_summary_text.py'], [
        Contract(ROUTES + 'cabinet:CabinetItem', "{'name': 'Hatacil 500'}", {'name': text(1, 200, True), 'expires_on': day('2000-01-01', '2100-12-31'), 'use_status': choice('CURRENT', 'DISCONTINUED', 'UNKNOWN')}, optional=('expires_on', 'use_status')),
        Contract(ROUTES + 'profile:Item', "{'text': 'Penicillin'}", {'text': text(1, 300, True), 'source': choice('SELF', 'CLINICIAN', 'DOCUMENT'), 'uncertain': flag()}, optional=('source', 'uncertain')),
        Contract(ROUTES + 'profile:MedicationUse', "{'text': 'Loral', 'use_status': 'DISCONTINUED', 'start_date': '2026-05-01', 'end_date': '2026-06-01'}",
                 {'use_status': [('error: {} current with an end date', "'CURRENT'", False)], 'end_date': [('boundary: {} same day', "'2026-05-01'", True), ('boundary: {} one day before start', "'2026-04-30'", False)]}, optional=('end_date',)),
        Contract(ROUTES + 'profile:CategoryRequest', "{'state': 'KNOWN', 'items': [{'text': 'x'}], 'confirm': True}",
                 {'state': [('error: {} none reported with items', "'NONE_REPORTED'", False)], 'items': [('boundary: {} 50 items', "[{'text': 'x'}] * 50", True), ('boundary: {} 51 items', "[{'text': 'x'}] * 51", False), ('boundary: {} none while known', '[]', False)], 'confirm': agreed()}),
        Contract(ROUTES + 'summaries:ConfirmRequest', "{'workflow_id': ID, 'draft_revision': 1, 'digest': 'a' * 64, 'request_key': ID, 'confirm': True}",
                 {'draft_revision': number(1), 'digest': [('boundary: {} 63 characters', "'a' * 63", False), ('boundary: {} 65 characters', "'a' * 65", False), ('error: {} not hexadecimal', "'z' * 64", False)], 'confirm': agreed()}),
        Contract(ROUTES + 'sharing:ShareRequest', "{'summary_id': ID, 'hcp_id': ID, 'sections': ['medicines'], 'expires_in_days': 30, 'consent': True}",
                 {'expires_in_days': number(1, 365) + [('normal: {} without end', 'None', True)], 'sections': [('boundary: {} none', '[]', False), ('boundary: {} 20', "['s'] * 20", True), ('boundary: {} 21', "['s'] * 21", False)], 'consent': agreed(), 'hcp_id': identifier()}),
        Rule('patient_record.cabinet:expiry_status', [
            (f'boundary: {label}', f'f({day_text}, date(2026, 12, 27))', repr(status)) for label, day_text, status in (
                ('no date', 'None', 'UNKNOWN'), ('expired yesterday', 'date(2026, 12, 26)', 'EXPIRED'), ('expires today', 'date(2026, 12, 27)', 'EXPIRING'),
                ('30 days left', 'date(2027, 1, 26)', 'EXPIRING'), ('31 days left', 'date(2027, 1, 27)', 'VALID'))])]),
    Component('A08', 'access', 'Accounts, sessions and access control', ['src/shared/auth/*', 'apps/backend/api/routes/auth.py', 'apps/backend/api/routes/admin.py'],
              ['tests/backend/test_accounts.py', 'tests/backend/test_auth.py', 'tests/backend/test_auth_storage_v2.py', 'tests/backend/test_rbac.py', 'tests/backend/test_security_audit.py', 'tests/backend/test_unified_config.py'], [
        Contract(ROUTES + 'auth:LoginBody', "{'email': 'mai@example.com', 'password': 'x'}", {'email': EMAIL, 'password': text(1, 1024)}),
        Contract(ROUTES + 'auth:ProfileBody', "{'fullName': 'Mai'}", {'fullName': text(1, 200, True) + [('error: {} with a line break', "'Mai' + chr(10) + 'An'", False)]}),
        Contract(ROUTES + 'auth:PasswordBody', "{'currentPassword': 'a', 'newPassword': 'b'}", {'currentPassword': text(1, 1024), 'newPassword': text(1, 1024)}),
        Contract(ROUTES + 'auth:ContextBody', "{'context': 'patient'}", {'context': choice('patient', 'hcp', 'medical_reviewer', 'technical_support', 'admin')}),
        Contract(ROUTES + 'admin:RoleGrantBody', "{'userId': ID, 'roleCode': 'hcp', 'granted': True}", {'userId': text(1, 80), 'roleCode': choice('patient', 'hcp')}),
        Rule('shared.auth.accounts:password_problem', [
            ('boundary: 9 characters', "f('Abcdefgh1', 'mai@example.com') is None", 'False'), ('boundary: 10 characters', "f('Abcdefghi1', 'mai@example.com')", 'None'), ('boundary: 128 characters', "f('a1' * 64, 'mai@example.com')", 'None'),
            ('boundary: 129 characters', "f('a1' * 64 + 'b', 'mai@example.com') is None", 'False'), ('error: letters only', "f('Abcdefghijk', 'mai@example.com') is None", 'False'), ('error: digits only', "f('12345678901', 'mai@example.com') is None", 'False'),
            ('error: contains the e-mail name', "f('xxMAIxx12345', 'mai@example.com') is None", 'False')]),
        Rule('shared.auth.passwords:verify_password', [
            ('normal: right password', "f('secret', __import__('shared.auth.passwords', fromlist=['x']).hash_password('secret'))", 'True'), ('error: wrong password', "f('Secret', __import__('shared.auth.passwords', fromlist=['x']).hash_password('secret'))", 'False'),
            ('error: unknown algorithm', "f('x', 'md5$1$aa$bb')", 'False'), ('error: damaged value', "f('x', 'broken')", 'False')]),
        Rule('shared.auth.types:identity_uuid', [('normal: identifier kept', 'f(ID)', 'ID'), ('boundary: null', 'f(None)', 'None'), ('error: blank', "f(' ')", 'ValueError')])]),
    Component('A09', 'platform', 'API gateway, database access and data import', ['apps/backend/api/app.py', 'apps/backend/api/body_limit.py', 'apps/backend/api/deps.py', 'apps/backend/api/resources.py', 'src/shared/db/*', 'src/shared/dav_import/*', 'src/shared/intake*.py', 'src/shared/paths.py'],
              ['tests/backend/test_architecture.py', 'tests/backend/test_d*.py', 'tests/backend/test_erd_contract.py', 'tests/backend/test_g9_boundaries.py', 'tests/unit/test_g073_db_init.py', 'tests/unit/test_g086_ddinter_supplement.py',
               'tests/unit/test_export_readers.py', 'tests/unit/module2/test_input_contract.py', 'tests/unit/module2/test_reference.py'], [
        Rule('shared.dav_import.normalize:parse_strength', [
            ('normal: milligram', "f('500 mg')['amount']", "'500'"), ('normal: gram to milligram', "f('0,5 g')['amount']", "'500'"), ('error: ambiguous thousands', "f('1.000 mg')['status']", "'UNRESOLVED'"),
            ('error: no unit', "f('500')['status']", "'UNRESOLVED'"), ('error: empty', "f('')['status']", "'UNRESOLVED'")]),
        Contract('shared.intake_contracts:Medication', "{'name_raw': 'Loral', 'evidence_text': 'Loral'}", {'evidence_text': [('boundary: {} empty', "''", False), ('boundary: {} one character', "'L'", True), ('error: {} number', '5', False)]})]),
    Component('A10', 'web', 'Web client (React pages, state and API client)', ['apps/frontend/src/**/*.ts', 'apps/frontend/src/**/*.tsx'], ['apps/frontend/src/**/*.test.ts*'], [
        Rule('./reminderTiming:isRecentDueDose', [
            (f'{kind}: {label}', f'isRecentDueDose(dose({change}), T0 + {offset})', result) for kind, label, change, offset, result in (
                ('boundary', '1 ms before the time', '{}', '-1', 'false'), ('boundary', 'at the time', '{}', '0', 'true'), ('boundary', '60 minutes later', '{}', '3_600_000', 'true'),
                ('boundary', '60 minutes and 1 ms later', '{}', '3_600_001', 'false'), ('error', 'reminder off', '{ reminder_enabled: false }', '0', 'false'), ('error', 'already taken', '{ status: "TAKEN" }', '0', 'false'), ('error', 'not due', '{ due: false }', '0', 'false'))]),
        Rule('./doseAlerts:isWaiting', [('boundary: 1 ms before the time', 'isWaiting(dose({}), T0 - 1)', 'false'), ('boundary: at the time', 'isWaiting(dose({}), T0)', 'true'), ('normal: a day later', 'isWaiting(dose({}), T0 + 86_400_000)', 'true'),
                                       ('error: skipped', 'isWaiting(dose({ status: "SKIPPED" }), T0)', 'false')]),
        Rule('./access:grantIsOpen', [('normal: no end', 'grantIsOpen(grant({}), T0)', 'true'), ('boundary: ends 1 ms later', 'grantIsOpen(grant({ expiresAt: new Date(T0 + 1).toISOString() }), T0)', 'true'),
                                      ('boundary: ended 1 ms ago', 'grantIsOpen(grant({ expiresAt: new Date(T0 - 1).toISOString() }), T0)', 'false'), ('error: revoked', 'grantIsOpen(grant({ revokedAt: "2026-01-01T00:00:00Z" }), T0)', 'false')])],
        web=True, setup=['import type { DoseOccurrence } from "./api";', 'import type { RoleGrant } from "./access";', '', 'const T0 = Date.parse("2026-12-27T08:00:00+07:00");',
            'const dose = (change: Partial<DoseOccurrence>) => ({ schedule_id: "s", name: "Loral", time: "08:00", scheduled_for: "2026-12-27T08:00:00+07:00", status: "PENDING", due: true, reminder_enabled: true, ...change }) as DoseOccurrence;',
            'const grant = (change: Partial<RoleGrant>) => ({ userId: "u", roleCode: "patient", grantedAt: "2026-01-01T00:00:00Z", expiresAt: null, revokedAt: null, ...change }) as RoleGrant;']),
]
