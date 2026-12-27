"""Application orchestration regressions using the existing Core/reference doubles."""
from copy import deepcopy
import hashlib
import json
from uuid import uuid4

import pytest
from pydantic import ValidationError

from module1_intake.nlp.interfaces.application import (ApplicationService, TurnRequest, WorkflowActionRequest,
    ManualInputRequest, ManualEditRequest, ConfirmationRequest)
from module1_intake.nlp.interfaces.application_cli import run_application
from module1_intake.nlp.models import Intent, Understanding, IntentCandidate, Medication
from module1_intake.nlp.qa_pipeline.composition import GroundedComposer
from module1_intake.nlp.understanding.providers import MockProvider
from module1_intake.nlp.understanding.routing import explicit_backend_action
from module1_intake.nlp.presentation import messages_vi as M
from module1_intake.nlp.integration.persistence import manual_selection
from tests.unit.test_nlp import FakeCore
from tests.unit.module2.test_core import BUILD, ReferenceRows, product, component, mapping


class IdentifyingCore(FakeCore):
    def __init__(self, *, ambiguous=False, multiple_targets=False):
        super().__init__()
        med = product(name='Alpha')
        comp = component(med)
        self.references = ReferenceRows([med, *([product(name='Alpha', strength='250mg')] if ambiguous else [])],
            [comp], [mapping(comp), *([mapping(comp, 'DDInter900002', 'Synthetic Beta')] if multiple_targets else [])])

    def _one(self, query, params=()):
        if 'SELECT dataset_build FROM msa_ref.medications WHERE id=' in query:
            return next(({'dataset_build': p['dataset_build']} for p in self.references.products if p['id'] == params[0]), None)
        if 'msa.published' in query or 'obj_description' in query:
            return self.references._one(query, params)
        return super()._one(query, params)

    def _all(self, query, params=()):
        if 'msa_ref.' in query:
            return self.references._all(query, params)
        if 'SELECT p.session_id' in query:
            item = self._owned('intake_items', params[0])
            extraction = self._owned('intake_extractions', item['extraction_id'])
            inp = self._owned('intake_inputs', extraction['input_id'])
            return [{'session_id': inp['session_id']}]
        return super()._all(query, params)

    def record_match(self, entry, outcome, **options):
        self._owned('medication_entry_versions', entry)
        return self.put('entry_matches', entry_version_id=entry, match_status=outcome, **options)


class ManualCore(IdentifyingCore):
    def _all(self, query, params=()):
        if 'source_medication_id=%s' in query:
            return deepcopy([p for p in self.references.products
                if p['dataset_build'] == params[0] and p['source_medication_id'] == params[1]])
        return super()._all(query, params)

    def record_input(self, intake, modality, original_bytes, **kw):
        assert modality in {'MANUAL', 'TEXT'}
        self._owned('intake_sessions', intake)
        return self.put('intake_inputs', session_id=intake, modality=modality,
            input_digest=hashlib.sha256(original_bytes).hexdigest(), payload_or_locator=kw.pop('payload'), **kw)


def manual_service():
    repo = ManualCore()
    second = product(name='Alpha')  # Same name, strength and form; different source ID/Core UUID.
    comp = component(second)
    repo.references.products.append(second)
    repo.references.components.append(comp)
    repo.references.mappings.append(mapping(comp))
    app = ApplicationService(repo, MockProvider(), dataset_build=BUILD)
    return repo, app, app.start(task=Intent.ADD_MEDICATION), second


def test_manual_selection_edit_and_confirmation_pin_exact_duplicate_product():
    repo, app, initial, selected = manual_service()
    form = Medication(name_raw='Alpha', strength_raw='500 mg', dosage_form_raw='Viên nén',
        dose_raw='2 viên', evidence_text='Alpha 500 mg, Viên nén, 2 viên')
    current = app.save_manual(ManualInputRequest(workflow_id=initial.workflow_id, revision=initial.revision,
        source_medication_id=selected['source_medication_id'], medication=form))
    # D8: the pinned catalog row is persisted on the entry; the user sees the selected product name.
    assert manual_selection(repo, repo._owned('medication_entry_versions', current.entries[0].entry_version_id))['medication_id'] == str(selected['id'])
    assert 'Đã chọn trong danh mục' in current.assistant_message
    with pytest.raises(ValueError, match='confirmation'):
        action(app, current)
    old = current
    current = app.save_manual(ManualEditRequest(workflow_id=current.workflow_id, revision=current.revision,
        source_medication_id=selected['source_medication_id'], entry_version_id=current.entries[0].entry_version_id,
        medication=form.model_copy(update={'dose_raw': 'một viên', 'evidence_text': 'Alpha 500 mg, một viên'})))
    with pytest.raises(ValueError, match='Stale'):
        app.confirm(ConfirmationRequest(workflow_id=old.workflow_id, revision=old.revision,
            request_key=uuid4(), explicit_confirmation=True))
    current = app.confirm(ConfirmationRequest(workflow_id=current.workflow_id, revision=current.revision,
        request_key=uuid4(), explicit_confirmation=True))
    assert not repo.tables.get('entry_matches')
    result = action(app, current).identification_results[0]
    assert result['identified_candidate']['id'] == selected['id']
    assert result['core_match_status'] == 'SELECTED' and result['ready_for_identifier_handoff']


@pytest.mark.parametrize('change', ['unknown_id', 'wrong_name', 'foreign_entry', 'unpublished'])
def test_invalid_manual_selection_cannot_write_draft_or_match(change):
    repo, app, current, selected = manual_service()
    values = dict(workflow_id=current.workflow_id, revision=current.revision,
        source_medication_id=selected['source_medication_id'],
        medication=Medication(name_raw='Alpha', evidence_text='Alpha'))
    request_type = ManualInputRequest
    if change == 'unknown_id':
        values['source_medication_id'] = 'does-not-exist'
    elif change == 'wrong_name':
        values['medication'] = Medication(name_raw='Other', evidence_text='Other')
    elif change == 'foreign_entry':
        values['entry_version_id'], request_type = uuid4(), ManualEditRequest
    else:
        repo.references.published = False
    before = deepcopy(repo.tables)
    with pytest.raises(ValueError):
        app.save_manual(request_type(**values))
    assert repo.tables == before


def test_manual_selection_does_not_override_conflicting_strength():
    _, app, current, selected = manual_service()
    current = app.save_manual(ManualInputRequest(workflow_id=current.workflow_id, revision=current.revision,
        source_medication_id=selected['source_medication_id'], medication=Medication(name_raw='Alpha',
            strength_raw='250 mg', dosage_form_raw='Viên nén', evidence_text='Alpha 250 mg')))
    current = app.confirm(ConfirmationRequest(workflow_id=current.workflow_id, revision=current.revision,
        request_key=uuid4(), explicit_confirmation=True))
    result = action(app, current).identification_results[0]
    assert result['identified_candidate'] is None and result['core_match_status'] == 'NO_MATCH'


def turn(service, response, text):
    return service.send(TurnRequest(workflow_id=response.workflow_id, revision=response.revision, text=text))


def action(service, response, kind='IDENTIFY', **options):
    return service.execute(WorkflowActionRequest(workflow_id=response.workflow_id, revision=response.revision,
        request_key=uuid4(), action=kind, explicit_request=True, **options))


def confirmed_service(*, ambiguous=False, multiple_targets=False, provider=None, composer=None):
    repo = IdentifyingCore(ambiguous=ambiguous, multiple_targets=multiple_targets)
    service = ApplicationService(repo, provider or MockProvider(), dataset_build=BUILD, composer=composer)
    r = service.start(task=Intent.ADD_MEDICATION)
    r = turn(service, r, 'Tôi đang uống Alpha' if ambiguous else 'Tôi đang uống Alpha 0,5g, dạng viên nén')
    if ambiguous:
        r = turn(service, r, 'không rõ')
    assert r.state == 'AWAITING_CONFIRMATION'
    r = turn(service, r, 'xác nhận')
    return repo, service, r


def test_confirmation_does_not_run_identification_or_safety():
    repo, service, r = confirmed_service()
    assert r.authorization_scope == 'TRANSCRIPTION_ONLY'
    assert not repo.tables.get('entry_matches') and not repo.tables.get('safety_assessments')
    r = action(service, r)
    assert r.identification_results[0]['identification_status'] == 'VERIFIED'
    assert r.identification_results[0]['schema_version'] == 'module2.medication_identity.v1'
    assert r.identification_results[0]['core_match_status'] == 'SELECTED'
    assert r.executed_action == 'IDENTIFY' and r.assessment_id is None
    identity = next(f for f in r.qa_results[-1].facts if f['kind'] == 'identification')
    assert identity['mapping_status'] == 'VERIFIED' and M.MAPPING_STATUS['VERIFIED'] in r.assistant_message
    assert any(ref.locator.startswith('msa_ref.medication_ingredients/') for ref in r.evidence_refs)
    assert r.evidence_refs and not repo.tables.get('safety_assessments')


def test_completed_turn_rejects_whitespace_without_new_messages():
    repo, service, r = confirmed_service()
    before = len(repo.tables['conversation_messages'])
    with pytest.raises(ValueError, match='Message'):
        turn(service, r, '  ')
    assert len(repo.tables['conversation_messages']) == before


def test_natural_explicit_identification_after_confirmation():
    repo, service, r = confirmed_service()
    r = turn(service, r, 'Nhận diện các thuốc đã xác nhận')
    assert r.executed_action == 'IDENTIFY' and r.identification_results
    restored = ApplicationService(repo, MockProvider(), dataset_build=BUILD).resume(r.workflow_id)
    assert restored == r


def test_ambiguous_result_reuses_targeted_slot_filling_and_reconfirmation():
    repo, service, r = confirmed_service(ambiguous=True)
    original = r.entries[0].entry_version_id
    r = action(service, r)
    assert r.identification_results[0]['identification_status'] == 'REVIEW_REQUIRED'
    assert len(r.identification_results[0]['candidates']) == 2
    assert r.missing_blockers[0]['field_key'] == 'strength_raw'
    old_workflow = r.workflow_id
    r = turn(service, r, '500mg, dạng viên nén')
    assert r.workflow_id != old_workflow and r.state == 'AWAITING_CONFIRMATION'
    assert not r.action_authorized and not r.entries[0].confirmed
    assert r.entries[0].medication.name_raw == 'Alpha'
    with pytest.raises(ValueError, match='confirmation'):
        action(service, r)
    r = turn(service, r, 'xác nhận')
    r = action(service, r)
    assert r.identification_results[0]['identification_status'] == 'VERIFIED'
    assert repo._owned('medication_entry_versions', original)['confirmed_at'] is not None
    with pytest.raises(ValueError, match='newer version'):
        service.resume(old_workflow)


def test_unknown_identity_and_multiple_targets_stay_explicit():
    repo, service, r = confirmed_service()
    repo.references.products.clear()
    r = action(service, r)
    assert r.identification_results[0]['identification_status'] == 'UNRESOLVED'
    assert r.next_action == 'REVISE_AND_RECONFIRM' and M.IDENTITY_STATUS['UNRESOLVED'] in r.assistant_message
    repo, service, r = confirmed_service(multiple_targets=True)
    r = action(service, r)
    identity = r.identification_results[0]
    assert identity['mapping_status'] == 'REVIEW_REQUIRED'
    assert identity['ingredients'][0]['ddinter_id'] is None
    assert len(identity['ingredients'][0]['ddinter_mappings']) == 2
    assert not r.missing_blockers
    assert any('MULTIPLE_OR_INCOMPLETE_CORE_TARGETS' in item for item in r.qa_results[-1].limitations)
    assert M.ISSUES['MULTIPLE_OR_INCOMPLETE_CORE_TARGETS'] in r.assistant_message


def test_action_retries_are_idempotent_and_dependency_changes_are_rejected():
    repo, service, r = confirmed_service()
    request = WorkflowActionRequest(workflow_id=r.workflow_id, revision=r.revision,
                                   request_key=uuid4(), action='IDENTIFY', explicit_request=True)
    first = service.execute(request)
    count = len(repo.tables['entry_matches'])
    assert service.execute(request) == first and len(repo.tables['entry_matches']) == count
    service.dataset_build = 'b' * 64
    with pytest.raises(ValueError, match='different dependencies'):
        service.execute(request)


def test_unconfirmed_stale_foreign_or_nonexplicit_actions_are_rejected():
    repo, service, r = confirmed_service()
    request = WorkflowActionRequest(workflow_id=r.workflow_id, revision=r.revision,
                                   request_key=uuid4(), action='IDENTIFY', explicit_request=True)
    with pytest.raises(ValueError, match='Explicit'):
        service.execute(request.model_copy(update={'explicit_request': False}))
    with pytest.raises(ValueError, match='revision'):
        service.execute(request.model_copy(update={'revision': r.revision - 1}))
    repo.owner = uuid4()
    with pytest.raises(PermissionError): service.execute(request)
    with pytest.raises(ValidationError):
        WorkflowActionRequest.model_validate({**request.model_dump(), 'owner': uuid4()})


def test_absent_build_or_safety_dataset_is_unavailable_without_backend_execution():
    repo, service, r = confirmed_service()
    r = action(service, r, 'ASSESS')
    assert r.next_action == 'UNAVAILABLE' and r.assessment_id is None
    assert not repo.tables.get('entry_matches') and not repo.tables.get('safety_assessments')
    service.dataset_build = None
    r = action(service, r)
    assert r.executed_action is None and r.next_action == 'UNAVAILABLE' and 'chưa sẵn sàng' in r.assistant_message


@pytest.mark.parametrize('text', ['Không kiểm tra tương tác', 'Cách kiểm tra tương tác?',
    'Nếu kiểm tra tương tác thì sao?', 'Hãy nói "kiểm tra tương tác"', 'Kiểm tra tương tác Alpha và Beta'])
def test_questions_negations_and_different_targets_do_not_authorize_assessment(text):
    assert explicit_backend_action(text) is None
    repo, service, r = confirmed_service()
    r = turn(service, r, text)
    assert r.executed_action is None and not repo.tables.get('safety_assessments')


def test_model_intent_cannot_authorize_an_unrequested_action():
    repo, service, r = confirmed_service()
    service.bot.provider = MockProvider([Understanding(intents=[IntentCandidate(
        intent=Intent.CHECK_INTERACTION, evidence_text='hello')]).model_dump_json()])
    r = turn(service, r, 'hello')
    assert r.executed_action is None and not repo.tables.get('entry_matches')


def test_followup_question_uses_retained_backend_identities_without_rerunning():
    repo, service, r = confirmed_service()
    r = action(service, r)
    count = len(repo.tables['entry_matches'])
    r = turn(service, r, 'Các thuốc đã xác nhận có thành phần gì?')
    assert r.executed_action is None and 'Source Alpha' in r.assistant_message
    assert len(repo.tables['entry_matches']) == count and r.evidence_refs


def test_grounded_selection_cannot_hide_identity_mapping_or_candidates():
    class SelectingProvider:
        def generate_structured(self, system, payload, schema):
            raise AssertionError('Every identity fact is required, so there is nothing for a model to select (G9.4)')
    repo, service, r = confirmed_service(multiple_targets=True, composer=GroundedComposer(SelectingProvider()))
    r = action(service, r)
    assert r.qa_results[0].composition == 'TEMPLATE'
    # Required identity, mapping and candidate facts stay visible whatever a model would select.
    assert M.MAPPING_STATUS['REVIEW_REQUIRED'] in r.assistant_message and 'Có thể là' in r.assistant_message
    ingredient = next(f for f in r.qa_results[0].facts if f['kind'] == 'ingredient')
    assert ingredient['mapping_status'] == 'REVIEW_REQUIRED' and ingredient['mapping_rows'] == 2 and r.evidence_refs


def test_application_cli_conversation_displays_source_backed_v1_results():
    repo = IdentifyingCore()
    service = ApplicationService(repo, MockProvider(), dataset_build=BUILD)
    inputs = iter(['Tôi đang uống Alpha 0,5g, dạng viên nén', 'xác nhận', '/identify', '/json', '/exit'])
    output = []
    run_application(service, service.start(task=Intent.ADD_MEDICATION), read=lambda _: next(inputs), write=output.append)
    transcript = '\n'.join(output)
    assert '"identification_status": "VERIFIED"' in transcript and '"mapping_status": "VERIFIED"' in transcript
    assert 'msa.entry_matches/' in transcript and 'module2.medication_identity.v1' in transcript
    assert 'Request rejected' not in transcript and not repo.tables.get('safety_assessments')
