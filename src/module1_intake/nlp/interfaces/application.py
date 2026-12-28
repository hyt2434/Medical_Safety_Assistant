"""Frontend-ready services over the existing chatbot/CoreRepository, not a DB layer.

The host constructs CoreRepository with its authenticated identity. No request DTO
accepts an owner/user ID. CLI identity selection is development-only.
"""
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
import logging
import re
from typing import Literal
from uuid import UUID, uuid4, uuid5

from pydantic import Field

from ..dialogue_management.manager import Chatbot
from ..integration.handoff import (
    assessment_query, assess_confirmed_snapshot, build_handoff,
    create_safety_snapshot, identify_confirmed, identity_lookup,
)
from ..qa_pipeline import assessment_view
from ..qa_pipeline.pipeline import Answer, GroundedComposer, HybridQA, document_question
from ..qa_pipeline.rag.documents import LocalDocumentRetriever
from ..qa_pipeline.contracts import RetrievalQuery
from ..models import EntryView, DialogueAct, Intent, Medication, Reply, StrictModel, Understanding
from ..integration.persistence import medication, message_metadata, extraction, fields
from ..integration.persistence import current_turn_request_key, turn_request_key, recovery_required, TurnConflict
from ..integration.persistence import manual_selection
from ..understanding.providers import OllamaProvider
from ..understanding.providers import InferenceError, understand
from ..understanding.routing import declines_confirmation, detect, explicit_backend_action, is_confirmation
from ..qa_pipeline.structured import CoreRecords, entry_view, CoreAssessmentRetriever, CoreReferenceRetriever, EvidenceRef, RetrievalResult, VerifiedFact, identification_result
from ..understanding.corrections import EDIT, parse_correction
from ..understanding.validation import fold
from ..understanding import check_talk, turn_router as router
from ..understanding.safety_gate import (
    CLINICAL_REVIEW_STATUS, VOCABULARY_VERSION, assess as assess_safety,
)
from ..presentation import check_answers, messages_vi as M
from ..presentation.findings import with_medicines
from ..presentation.renderer import chips_block, entry_summary, render_answer, schedule, warning_block
from .conversation import PASSING_QUESTIONS, HealthConversation


# Deterministic (read-only) routes recorded under the existing intent vocabulary.
ROUTE_INTENT = {router.MED_LOOKUP: Intent.MEDICATION_QA, router.MED_USAGE: Intent.MEDICATION_QA,
                router.MED_LIMIT: Intent.MEDICATION_QA, router.CLARIFY_MED: Intent.MEDICATION_QA,
                router.INTERACTION: Intent.CHECK_INTERACTION, router.APP_HELP: Intent.APP_HELP,
                router.FAQ: Intent.APP_HELP, router.REFUSE_SCOPE: Intent.UNSUPPORTED, router.MED_CLASS: Intent.MEDICATION_QA,
                router.EMERGENCY: Intent.UNSUPPORTED, router.CLARIFY: Intent.UNKNOWN,
                router.HEALTH: Intent.MEDICATION_QA, router.SMALL_TALK: Intent.APP_HELP}
QUERY_NAME = re.compile(r'^\s*(?:cho (?:mình|tôi|em) hỏi\s+)?(?:thuốc\s+)?(.+?)\s+(?:là thuốc gì|là thuốc nào|là gì|'
                        r'có (?:hoạt chất|thành phần)|chứa|dùng để|có tác dụng|trị bệnh)', re.I)


__all__ = [
    'ApplicationService', 'ApplicationResponse', 'TurnRequest', 'ConfirmationRequest',
    'WorkflowActionRequest', 'ManualInputRequest', 'ManualEditRequest', 'EntryEditRequest',
    'VoiceRequest', 'VoiceDraftRequest', 'VoiceEditRequest', 'VoiceSubmitRequest',
    'VoiceDraft', 'VoicePreview', 'EntryView',
]




class TurnRequest(StrictModel):
    workflow_id: UUID
    revision: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=12000)
    # Optional client key for one submission. Resending it (after a cancelled or timed-out wait)
    # never processes or stores the turn twice: the already-processed turn is returned instead.
    request_key: UUID | None = None




class ConfirmationRequest(StrictModel):
    workflow_id: UUID
    revision: int = Field(ge=1)
    request_key: UUID
    explicit_confirmation: bool


class VoiceRequest(StrictModel):
    workflow_id: UUID
    revision: int = Field(ge=1)
    audio_payload: bytes | str
    language: str = 'vi-VN'


class VoiceDraftRequest(StrictModel):
    workflow_id: UUID
    revision: int = Field(ge=1)
    draft_id: UUID


class VoiceEditRequest(VoiceDraftRequest):
    text: str = Field(min_length=1, max_length=12000)


class VoiceSubmitRequest(VoiceDraftRequest):
    explicit_confirmation: bool


class ManualInputRequest(StrictModel):
    workflow_id: UUID
    revision: int = Field(ge=1)
    source_medication_id: str = Field(min_length=1, max_length=120)
    dataset_build: str | None = Field(default=None, pattern='^[0-9a-f]{64}$')
    medication: Medication


class ManualEditRequest(ManualInputRequest):
    entry_version_id: UUID


class EntryEditRequest(StrictModel):
    workflow_id: UUID
    revision: int = Field(ge=1)
    entry_version_id: UUID
    medication: Medication
    source_medication_id: str | None = Field(default=None, min_length=1, max_length=120)
    dataset_build: str | None = Field(default=None, pattern='^[0-9a-f]{64}$')


class VoiceDraft(StrictModel):
    draft_id: UUID
    audio_input_id: UUID
    raw_transcript: str
    text: str = Field(min_length=1, max_length=12000)
    confidence_score: float | None = Field(default=None, ge=0, le=1)
    language: str
    unsure_numbers: list[str] = Field(default_factory=list)  # Heard differently in two readings of the audio (G8.4).
    other_reading: str = Field(default='', max_length=12000)  # Only helps to offer names; never sent or extracted (G8.5).


class VoiceHint(StrictModel):
    """A place in the transcript the user should check. Options are offered only; nothing is replaced for the user."""
    kind: Literal['NAME', 'COMMAND']
    heard: str
    in_catalog: bool = False
    options: list[str] = Field(default_factory=list)
    # Name -> strengths (mg) it is registered with, only when the strength heard is not one of them (G8.5).
    other_strengths: dict[str, list[str]] = Field(default_factory=dict)


class VoicePreview(StrictModel):
    workflow_id: UUID
    revision: int
    draft: VoiceDraft | None
    hints: list[VoiceHint] = Field(default_factory=list)  # Additive (G8.4); recomputed, never stored.
    emergency_text: str | None = None  # Shown at once: help must not wait for the transcript to be sent.
    error_code: str | None = None
    retry_allowed: bool = True
    next_action: str = 'REVIEW_VOICE_DRAFT'


class WorkflowActionRequest(StrictModel):
    workflow_id: UUID
    revision: int = Field(ge=1)
    request_key: UUID
    action: Literal['IDENTIFY', 'ASSESS']
    explicit_request: bool


class ApplicationResponse(StrictModel):
    assistant_message: str
    workflow_id: UUID
    revision: int
    state: str
    next_action: str
    dialogue_act: DialogueAct
    active_intents: list[Intent]
    missing_blockers: list[dict] = Field(default_factory=list)
    entries: list[EntryView] = Field(default_factory=list)
    capability_status: dict[str, str]
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    qa_results: list[Answer] = Field(default_factory=list)
    action_authorized: bool = False  # Transcription confirmation only; never product/safety authority.
    authorization_scope: Literal['NONE', 'TRANSCRIPTION_ONLY'] = 'NONE'
    error_code: str | None = None
    identification_results: list[dict] = Field(default_factory=list)
    assessment_id: UUID | None = None
    snapshot_id: UUID | None = None
    executed_action: Literal['IDENTIFY', 'ASSESS'] | None = None
    route: str | None = None  # Additive: deterministic turn route (G1); None for non-chat actions.
    display_blocks: list[dict] = Field(default_factory=list)  # Additive optional UI blocks (D7).


def _stored_blocks(metadata):
    return metadata.get('display_blocks') or (metadata.get('application_response') or {}).get('display_blocks') or []


def _action_text(answers, matches, assessment_id, view=None):
    """What the patient reads after an action: an assessment comes before the identity check (G9.2), in the words and the
    order of the results page (G9.4).

    Identity lines are left out only when every medicine is fully identified without any issue; anything
    incomplete stays visible. qa_results always keeps every answer and its evidence.
    """
    if not assessment_id:
        return '\n\n'.join(a.text for a in answers)
    identity, *results = answers
    if view is not None:
        text = render_answer(check_answers.summary(view), [], results[0].evidence_refs)
        results = [Answer(text=text, status='WORKING', coverage='ASSESSMENT_SCOPED')]
    clear = all(result['ready_for_identifier_handoff'] and not result.get('issues')
                and not result.get('ingredient_extraction', {}).get('issues')
                and not any(i.get('unresolved_reason') for i in result['ingredients']) for _, result in matches)
    return '\n\n'.join(a.text for a in (results if clear else [*results, identity]))


def _help_ref(template):
    """Provenance of fixed application-help text (same source as the Layer 1 APP_HELP fact)."""
    return EvidenceRef(source_id='module1-help-v2', locator='module1_intake.nlp.presentation.messages_vi.' + template,
                       scope='Implemented application behavior, not clinical guidance')


# The list on screen is refused or put off: nothing is stored, and it stays on screen.
_NOT_YET = re.compile(r'(?:(?:u|da|a|o|vang|nhung|ma|,|\.) )*(?:(?:chua|khong) (?:dung|phai)(?: (?:dau|lam|roi|the))?|sai(?: roi| mat)?|khoan(?: da)?|doi (?:chut|ti|xiu|da)|tu tu(?: da)?|chua(?: dau)?)(?: (?:a|nhe|da|ban|\.|!))*')


class ApplicationService(HealthConversation):
    def __init__(self, repo, provider, *, reference=None, medication_retriever=None, composer=None,
                 dataset_build=None, dataset=None, data_context='PATIENT', documents=None, catalog=None):
        self.repo = repo
        self.catalog = catalog  # Read-only CatalogLookup over the verified published snapshot (G3).
        self.dataset_build = dataset_build or getattr(reference, 'build', None)
        self.dataset = dataset
        if data_context not in {'PATIENT', 'SYNTHETIC_TEST'}:
            raise ValueError('Unsupported snapshot data context')
        self.data_context = data_context
        self.records = CoreRecords(repo)
        composer = composer or GroundedComposer(provider if isinstance(provider, OllamaProvider) else None)
        self.qa = HybridQA(medication=medication_retriever or (CoreReferenceRetriever(reference) if reference else None),
            safety=CoreAssessmentRetriever(repo), records=self.records,
            composer=composer, documents=documents if documents is not None else LocalDocumentRetriever(provider=composer.provider))
        # G9.4: the dialogue announces a check only when one can be run (a published build and the Module 3 dataset).
        self.bot = Chatbot(repo, provider, reference=reference, qa=self.qa, catalog=catalog,
                           identity=identity_lookup(repo, self.dataset_build) if self.dataset_build and dataset is not None else None)

    def capabilities(self):
        return {'extraction': 'WORKING', 'dialogue': 'WORKING', 'application_help': 'WORKING',
                'medication_identification': 'PARTIAL' if self.dataset_build else 'UNAVAILABLE',
                'medication_reference': 'PARTIAL' if self.qa.medication or self.catalog else 'UNAVAILABLE',
                'safety': 'PARTIAL', 'owner_records': 'WORKING', 'reminders': 'UNAVAILABLE', 'document_rag': 'PARTIAL'}

    @staticmethod
    def _blockers(ctx):
        """The question being asked, then every other medicine still waiting (G8.8): a reload shows them all."""
        pending = ctx.get('pending_questions', [])
        waiting = ctx.get('unread_medications') or []
        asked = waiting[:1] if pending and pending[0]['field_key'] == 'unread_medication' else []
        return pending + [{'field_key': 'unread_medication', 'question': M.UNREAD_BLOCKER.format(text=text)}
                          for text in waiting[len(asked):] if text]

    def _response(self, reply):
        workflow = self.bot.store.workflow(reply.workflow_id)
        ctx = workflow['context']
        rows = self.bot.store.entries(workflow)
        answers = [Answer.model_validate(a) for a in ctx.get('qa_results', [])]
        chips = chips_block(ctx.get('reply_chips') or [])
        return ApplicationResponse(assistant_message=reply.text, workflow_id=reply.workflow_id,
            revision=reply.revision, state=reply.state,
            next_action=ctx.get('next_action', 'SHOW_REVIEW' if reply.state == 'AWAITING_CONFIRMATION' else 'ASK_CLARIFICATION'),
            dialogue_act=DialogueAct(ctx.get('dialogue_act', 'UNKNOWN')),
            active_intents=[Intent(i) for i in ctx.get('active_intents', [])],
            missing_blockers=self._blockers(ctx), entries=[entry_view(row) for row in rows],
            capability_status=self.capabilities(), qa_results=answers,
            evidence_refs=[ref for answer in answers for ref in answer.evidence_refs],
            action_authorized=reply.state == 'COMPLETED' and bool(rows) and all(r['confirmed_at'] is not None for r in rows),
            authorization_scope='TRANSCRIPTION_ONLY' if reply.state == 'COMPLETED' and rows and all(r['confirmed_at'] is not None for r in rows) else 'NONE',
            error_code=ctx.get('error_code'),
            display_blocks=[*{json.dumps(b, sort_keys=True): b for a in answers for b in a.display_blocks}.values(), *([chips] if chips else [])])

    def start(self, *, conversation_id=None, task=None):
        return self._response(self.bot.start(conversation_id=conversation_id, task=task))

    def send(self, request: TurnRequest, *, _voice=None, emergency_only=False):
        store = self.bot.store
        with store.turn(request.workflow_id, inspect_pending=True):
            workflow = store.workflow(request.workflow_id)
            key = request.request_key
            rows = store.turn_records(workflow, key) if key else []
            digest = hashlib.sha256(request.text.encode('utf-8')).hexdigest()
            for row in rows:
                meta = row['metadata']
                if not meta.get('turn_workflow'):
                    raise recovery_required()  # pre-protocol history has no proof of completion
                if meta.get('turn_done'):
                    if meta['turn_digest'] != digest:
                        raise TurnConflict('TURN_KEY_CONFLICT', 'Message key reused for different text')
                    saved = ApplicationResponse.model_validate_json(json.dumps(meta['turn_result']))
                    target = store.workflow(saved.workflow_id)
                    if target['revision'] != saved.revision:
                        raise TurnConflict('TURN_SUPERSEDED', 'Message completed. Reload current review.')
                    if saved.state == 'COMPLETED':
                        self.handoff(saved.workflow_id)
                        action = next((r['metadata'] for r in rows if r['metadata'].get('action_kind')), None)
                        if action and action.get('action_configuration') != self._action_configuration(action['action_kind']):
                            raise TurnConflict('TURN_SUPERSEDED', 'Action dependencies changed. Reload current review.')
                    return saved

            if emergency_only and not assess_safety(request.text).emergency:
                raise recovery_required()
            pending = store.pending(workflow)
            if pending:
                meta = pending['metadata']
                if not key or meta.get('request_key') != str(key) or not meta.get('turn_pending'):
                    # Never withhold emergency advice or move the pending review's revision.
                    safety = self._assess_spoken(request.text) if _voice else assess_safety(request.text)
                    if not safety.emergency:
                        raise recovery_required()
                    # A second, emergency-only turn must not replace the pending input.
                    with turn_request_key(key, workflow['id']):
                        result = self._emergency_while_pending(request, workflow, safety)
                        return self._finish_turn(workflow, key, digest, result)
                if pending['text_content'] != request.text:
                    raise TurnConflict('TURN_KEY_CONFLICT', 'Message key reused for different text')
                confirmed = (workflow['state'] == 'COMPLETED' and meta.get('confirmation_request_key') and request.revision == meta['turn_revision']
                             and workflow['context'].get('confirmation_request_key') == meta['confirmation_request_key'])
                if not confirmed and (request.revision != meta['turn_revision'] or workflow['revision'] != request.revision):
                    raise recovery_required()
            elif rows:
                raise recovery_required()
            else:
                confirmed = False
            with turn_request_key(key, workflow['id']):
                store.origin, store.received = workflow['id'], pending
                try:
                    # The confirmation of this very turn was stored and only its check is missing: finish that.
                    result = (self._check_confirmed(workflow, request.revision, request.text, self._check_decision(assess_safety(request.text)))
                              if confirmed else self._send(request, _voice=_voice))
                    return self._finish_turn(workflow, key, digest, result)
                finally:
                    store.origin = store.received = None

    def _finish_turn(self, workflow, key, digest, result):
        if key:
            # Same commit as the workflow, medication versions and assistant response.
            self.repo.append_message(workflow['conversation_id'], 'SYSTEM', 'Turn completed',
                {'schema': 'message.v4', 'content_refs': [], 'turn_done': str(key),
                 'turn_workflow': str(workflow['id']), 'turn_digest': digest,
                 'turn_result': result.model_dump(mode='json')})
        return result

    def _emergency_while_pending(self, request, workflow, safety):
        decision = self._route(request.text, workflow, safety)
        answer = self._deterministic_answer(decision, request.text, workflow)
        response = self._response(Reply(text=answer.text, workflow_id=workflow['id'],
                                        revision=workflow['revision'], state=workflow['state']))
        response.next_action = 'SEEK_EMERGENCY_CARE'
        response.qa_results = [answer]
        result = self._decorate(response, decision, answer=answer)
        self.repo.append_message(workflow['conversation_id'], 'USER', request.text, message_metadata())
        metadata = self._message_metadata(result.display_blocks) or {'schema': 'message.v4', 'content_refs': []}
        metadata['pending_emergency'] = True
        self.repo.append_message(workflow['conversation_id'], 'ASSISTANT', result.assistant_message, metadata)
        return result

    def _send(self, request: TurnRequest, *, _voice=None):
        if not request.text.strip():
            raise ValueError('Message must contain 1–12000 characters')
        workflow = self.bot._check(request.workflow_id, request.revision)
        # G1: safety gate first, then a pure route decision; read-only routes never extract or save.
        safety = self._assess_draft(_voice) if _voice else assess_safety(request.text)
        # An unsent transcript never holds back emergency guidance; the transcript itself stays for review.
        if workflow['context'].get('voice_draft') and _voice is None and not safety.emergency:
            raise ValueError('Review, edit, submit or discard the pending voice draft first')
        decision = self._route(request.text, workflow, safety)
        looked = self._second_look(request.text, workflow, safety, decision)
        if looked is not safety:
            decision = self._route(request.text, workflow, looked)
        check = check_talk.confirms_and_checks(request.text, pending=True)
        if decision.route != router.EMERGENCY and _voice is None and (check or is_confirmation(request.text, pending=True)) and self.bot.confirms_too_early(workflow):
            return self._response(self.bot.confirm_later(request.workflow_id, request.text, expected_revision=request.revision, check=check))
        if decision.route != router.EMERGENCY and _voice is None and declines_confirmation(request.text) and workflow['state'] in {'COLLECTING', 'CLARIFYING', 'AWAITING_CONFIRMATION'}:
            return self._response(self.bot.confirm_later(request.workflow_id, request.text, expected_revision=request.revision, lead=M.NOT_SAVED))
        if decision.route != router.EMERGENCY:
            # G9.5: symptoms and general conversation first, so they are not taken for a list of medicines.
            talked = self._health_talk(request, workflow, decision, _voice)
            answered = self._watched(request, talked if talked is not None else self._also_said(request, self._medication_turn(request, workflow, decision, _voice)))
            return self._after_self_harm(answered, workflow)
        return self._medication_turn(request, workflow, decision, _voice)

    def _medication_turn(self, request, workflow, decision, _voice):
        if self.bot.identity is not None and decision.route != router.EMERGENCY:
            talked = (self._completed_talk if workflow['state'] == 'COMPLETED' else self._draft_talk)(request, workflow, decision, _voice)
            if talked is not None:
                return talked
        if decision.route != router.EMERGENCY:
            earlier = self._earlier_medicine(request, workflow, decision, _voice)
            if earlier is not None:
                return earlier
        if self.bot.store.received and workflow['state'] != 'COMPLETED':
            # Do not silently reroute a durable intake input into a second USER.
            if decision.read_only or decision.route == router.DOC_RAG:
                raise recovery_required()
            return self._intake_turn(request, decision, _voice)
        if decision.read_only and not (decision.route == router.INTERACTION and workflow['state'] == 'COMPLETED'):
            return self._deterministic_turn(request, decision, _voice=_voice)
        if decision.route == router.DOC_RAG or (decision.route == router.LEGACY and decision.reason != 'workflow_control'
                                                and document_question(request.text)):
            completed = workflow['state'] == 'COMPLETED'
            response = self._document_turn(request, _voice=_voice, decision=decision)
            return response if completed else self._persist_caution(response, decision)
        if workflow['state'] == 'COMPLETED' and not is_confirmation(request.text):
            workflow = self.bot._check(request.workflow_id, request.revision)
            return self._completed_turn(request, workflow, decision=decision)  # Retained text already holds the notice.
        return self._intake_turn(request, decision, _voice)

    def _intake_turn(self, request, decision, _voice):
        response = self._decorate(self._response(self.bot.send(request.workflow_id, request.text,
                                                               expected_revision=request.revision, _voice=_voice)), decision)
        return self._persist_caution(response, decision)

    # -- G9.4: the safety check inside the conversation ---------------------------
    @staticmethod
    def _check_decision(safety, route=router.LEGACY, **values):
        return router.RouteDecision(route, **{'reason': 'check_request', 'safety': safety, **values})

    def _refuse_stopping(self, request, decision, _voice):
        return self._deterministic_turn(request, self._check_decision(decision.safety, router.REFUSE_SCOPE, reason='stop_medication',
                                                                      refusal='stop_medication', mentions=decision.mentions, unknown=decision.unknown), _voice=_voice)

    def _draft_talk(self, request, workflow, decision, _voice):
        """A turn about the check while the list is not confirmed yet. ``None``: the existing routes answer."""
        text, ctx, state = request.text, workflow['context'], workflow['state']
        if state in {'CANCELLED', 'FAILED'}:
            return None
        rows = self.bot.store.entries(workflow)
        active = [r for r in rows if not r['medication_fields'].get('negation_raw')]
        turn, wanted = self.bot.read_turn(text, rows), bool(ctx.get('check_requested'))
        legacy = self._check_decision(decision.safety)
        both = self._confirms_and_checks(text, workflow, _voice)
        if state == 'AWAITING_CONFIRMATION' and len(active) >= 2 and (both or wanted and self._confirms(text, workflow, _voice)):
            return self._confirm_and_check(request, workflow, legacy, _voice)
        if check_talk.asks_to_stop(turn):
            return None if self.bot.store.received else self._refuse_stopping(request, decision, _voice)
        ask = lambda lead=None: self._persist_caution(self._decorate(self._response(self.bot.ask_for_check(
            request.workflow_id, text, expected_revision=request.revision, lead=lead, _voice=_voice)), legacy), legacy)
        if both:
            return ask()
        if wanted and state == 'AWAITING_CONFIRMATION' and _NOT_YET.fullmatch(turn.words):
            return ask(M.NOT_SAVED)
        only = check_talk.only_asks_check(turn) and not turn.others
        if only and not rows and not ctx.get('unread_medications') and not self.bot.store.received:
            reopened = self._reopen(request, workflow, legacy, _voice)
            if reopened is not None:
                return reopened
        named = bool(turn.named or decision.unknown or check_talk.class_names(text))
        reported = check_talk.wants_check(turn) and check_talk.states_use(turn) and named
        asked = check_talk.asks_check(turn) and (named or rows) and (reported or not check_talk.other_subject(turn))
        if only or asked or reported or rows and check_talk.changes(turn) or check_talk.states_use(turn) and check_talk.left_open(turn) or (wanted or ctx.get('reopened_list')) and check_talk.starts_new_list(text):
            return self._intake_turn(request, legacy, _voice)
        kind = check_talk.question(turn)
        if kind is None or turn.others or decision.unknown:
            return None
        if not turn.named and kind in {check_talk.NEXT, check_talk.EXPLAIN} and self._last_emergency(workflow):
            return None  # "Tôi phải làm gì bây giờ?" right after an emergency answer repeats that answer.
        several = check_talk.points_to(turn) not in {None, 1} or len(turn.entries) > 1
        about_pair = kind in {check_talk.DANGER, check_talk.WHY, check_talk.WHICH, check_talk.WORST, check_talk.SPACING}
        about_result = not rows and kind != check_talk.EXPLAIN and re.search(r'\bket qua\b', turn.words)
        if about_result or about_pair and (several or len(active) >= 2 and len(turn.words.split()) > 3) or wanted and rows:
            return ask(M.CHECK_OUTDATED if ctx.get('outdated_result') else M.CHECK_LIST_FIRST)
        return None

    def _confirm_and_check(self, request, workflow, decision, _voice):
        """One explicit confirmation of the list on screen, then the check that this turn asks for.

        The two are stored one after the other. If the check fails, the list stays confirmed and the same message can be
        sent again: it finishes the check and confirms nothing twice."""
        store = self.bot.store
        with store.turn(workflow['id']):
            self.bot.confirmable(workflow, _voice=_voice)  # Refused before anything is written.
            key = uuid5(request.workflow_id, f'confirm:{request.revision}')
            if not store.received:
                metadata = message_metadata(_voice)
                metadata.update(action_request_key=str(self._check_key(workflow, request.revision)), action_kind='ASSESS',
                                action_configuration=self._action_configuration('ASSESS'), workflow_id=str(workflow['id']),
                                confirmation_request_key=str(key))
                if current_turn_request_key():
                    metadata.update(turn_pending=str(workflow['id']), turn_revision=workflow['revision'])
                self.repo.receive_turn(workflow['conversation_id'], request.text, metadata)
            self.bot.confirm(request.workflow_id, expected_revision=request.revision, request_key=key,
                             explicit_confirmation=True, _voice=_voice, checking=True)
            self.repo.intake_checkpoint()
            return self._check_confirmed(store.workflow(workflow['id']), request.revision, request.text, decision)

    @staticmethod
    def _check_key(workflow, revision):
        return uuid5(UUID(str(workflow['id'])), f'confirm-check:{revision}')

    def _check_confirmed(self, workflow, revision, text, decision):
        return self.execute(WorkflowActionRequest(workflow_id=workflow['id'], revision=workflow['revision'], action='ASSESS',
            request_key=self._check_key(workflow, revision), explicit_request=True), _decision=decision, _chat_text=text, _lead=M.CHECK_SAVED)

    def _reopen(self, request, workflow, decision, _voice):
        """"Kiểm tra tương tác giúp tôi" in a new conversation: the list confirmed last is shown again, for confirmation.

        The same entries are used, nothing is copied. ``None`` when there is no such list that is still current."""
        from datetime import timedelta, timezone
        for old in self.repo._all("""SELECT * FROM msa.workflow_instances WHERE user_id=%s AND workflow_type='MEDICATION_INTAKE'
                AND state='COMPLETED' ORDER BY updated_at DESC LIMIT 5""", (self.repo.owner,)):
            try:
                entries = build_handoff(self.bot.store, old).entries
            except ValueError:
                continue  # Edited since: a newer list exists, or its change is not confirmed yet.
            if sum(not e.medication.negation_raw for e in entries) < 2:
                continue
            with self.bot.store.turn(request.workflow_id):
                if _voice:
                    self._save_voice_draft(workflow, None)
                day = max(r['confirmed_at'] for r in self.bot.store.entries(old)).astimezone(timezone(timedelta(hours=7)))
                child = self.bot.revise(old['id'], quiet=True, reopened_list=True)
                reply = self.bot.ask_for_check(child.workflow_id, request.text, expected_revision=child.revision,
                                               lead=M.LIST_REOPENED.format(day=f'{day:%d/%m/%Y}'))
                return self._persist_caution(self._decorate(self._response(reply), decision), decision)
        return None

    def _changed_context(self, workflow):
        """What a changed copy of a confirmed list must know: a result of the old list no longer applies."""
        return dict(check_requested=True, outdated_result=True, review_lead=M.CHECK_OUTDATED) if self._last_check(workflow) else {}

    def _completed_talk(self, request, workflow, decision, _voice):
        """A turn about the confirmed list: run the check, answer about its result, or continue with a changed copy."""
        text, rows = request.text, self.bot.store.entries(workflow)
        turn, legacy = self.bot.read_turn(text, rows), self._check_decision(decision.safety)
        if check_talk.asks_to_stop(turn):
            return self._refuse_stopping(request, decision, _voice)
        if check_talk.only_asks_check(turn) and not turn.others or check_talk.confirms_and_checks(text):
            return self._run_check(request, workflow, rows, legacy)
        new = bool(turn.others or decision.unknown)
        reported = check_talk.states_use(turn) and new or check_talk.mentions_new(turn)
        asked = check_talk.asks_check(turn) and new and not check_talk.other_subject(turn)
        if check_talk.changes(turn) or check_talk.only_maybe_stopped(turn) or reported or asked or check_talk.starts_change(turn) and (turn.named or new or check_talk.class_names(text)):
            context = self._changed_context(workflow)
            if asked or reported and check_talk.wants_check(turn):
                context['check_requested'] = True
            child = self.bot.revise(workflow['id'], quiet=True, **context)
            response = self._decorate(self._response(self.bot.send(child.workflow_id, text, expected_revision=child.revision)), legacy)
            return self._persist_caution(response, legacy)
        kind = check_talk.question(turn)
        if kind is None or decision.unknown:
            return None
        if len(turn.named) == 1 and turn.others and decision.route in {router.MED_LOOKUP, router.MED_USAGE, router.MED_LIMIT}:
            return None  # A question about one other medicine, not about the list.
        if not turn.named and kind in {check_talk.NEXT, check_talk.EXPLAIN} and self._last_emergency(workflow):
            return None
        answer, talk = self._check_answer(workflow, kind, turn)
        return self._deterministic_turn(request, self._check_decision(decision.safety, router.INTERACTION, kind=kind, reason='check_question'),
                                        answer=answer, talk=talk)

    def _run_check(self, request, workflow, rows, decision):
        if sum(not r['medication_fields'].get('negation_raw') for r in rows) < 2:
            child = self.bot.revise(workflow['id'], quiet=True)
            return self._decorate(self._response(self.bot.ask_for_check(child.workflow_id, request.text, expected_revision=child.revision,
                                                                        lead=None)), decision)
        try:
            self.handoff(workflow['id'])
        except ValueError:
            return self._deterministic_turn(request, self._check_decision(decision.safety, router.INTERACTION), answer=self._not_answered(
                M.CHECK_EDITED_ELSEWHERE, 'LIST_EDITED_ELSEWHERE'), talk={})
        key = uuid5(request.workflow_id, f'chat:{request.request_key}:ASSESS') if request.request_key else uuid4()
        return self.execute(WorkflowActionRequest(workflow_id=request.workflow_id, revision=request.revision, request_key=key,
                                                  action='ASSESS', explicit_request=True), _decision=decision, _chat_text=request.text)

    @staticmethod
    def _not_answered(text, reason, chips=()):
        return Answer(text=text, status='PARTIAL', coverage='CLARIFICATION' if reason == 'WHICH_MEDICINES' else 'ASSESSMENT_NOT_APPLICABLE',
                      facts=[{'kind': 'check_question', 'answered': False, 'reason': reason}],
                      display_blocks=[b for b in [chips_block(chips)] if b])

    def _last_check(self, workflow):
        """The retained message of the last assessment of exactly this confirmed list, or ``None``."""
        rows = self.repo._all("""SELECT metadata FROM msa.conversation_messages
            WHERE conversation_id=%s AND user_id=%s AND role='ASSISTANT' AND metadata->>'workflow_id'=%s
            AND metadata->>'action_kind'='ASSESS' AND metadata ? 'application_response'
            AND metadata->'application_response'->>'assessment_id' IS NOT NULL
            ORDER BY sequence_no DESC LIMIT 1""", (workflow['conversation_id'], self.repo.owner, str(workflow['id'])))
        found = rows[0]['metadata'] if rows else None
        return found if found and found['application_response'].get('assessment_id') else None

    def _check_answer(self, workflow, kind, turn=None):
        """(answer, what was talked about) from the stored Module 3 result of this list. No model, no new assessment."""
        rows = self.bot.store.entries(workflow)
        numbered = {index: str(row['id']) for index, row in enumerate(rows)}
        name = lambda index: rows[index]['medication_fields'].get('name_raw') or f'thuốc số {index + 1}'
        others = [n.name for n in turn.others] if turn else []
        if others:
            return self._not_answered(M.NOT_IN_LIST.format(names=', '.join(others), first=others[0]), 'NOT_IN_LIST',
                                      [f'Thêm {n} vào danh sách' for n in others]), {}
        stopped = [i for i in (turn.entries if turn else ()) if rows[i]['medication_fields'].get('negation_raw')]
        if stopped:
            return self._not_answered(M.CHECK_STOPPED.format(names=', '.join(map(name, stopped))), 'RECORDED_AS_STOPPED'), {}
        if sum(not r['medication_fields'].get('negation_raw') for r in rows) < 2:
            return self._not_answered(M.CHECK_NEEDS_ANOTHER, 'ONE_MEDICINE'), {}
        saved = self._last_check(workflow)
        if saved is None:
            return self._not_answered(M.CHECK_FIRST, 'NOT_CHECKED', [M.CHIP_CHECK]), {}
        try:
            view = assessment_view.load(self.repo, self.handoff(workflow['id']), saved['application_response']['assessment_id'])
        except ValueError:
            view = None
        if view is None:
            return self._not_answered(M.CHECK_EDITED_ELSEWHERE, 'LIST_EDITED_ELSEWHERE'), {}
        ids = [numbered[i] for i in turn.entries] if turn else []
        talked = [i for i in self._catalog_context(workflow).get('entries') or [] if i in view.names]
        points, everything, choices = check_talk.points_to(turn) if turn else None, list(view.names), None
        if ids and points == 1 and len(talked) == 1 and talked != ids and len(ids) == 1:
            ids = [*talked, *ids]  # "Còn thuốc này với X?"
        elif not ids and points == 1:
            ids = talked if len(talked) == 1 else []
            if not ids:
                return self._not_answered(M.WHICH_ONE.format(names=', '.join(view.names.values())), 'WHICH_MEDICINES',
                                          [f'{n} có cảnh báo gì không?' for n in view.names.values()]), {
                                              'entries': everything, 'names': list(view.names.values()), 'source_medication_ids': []}
        elif not ids and points == 2 and len(everything) > 2:
            warned = list({frozenset(view.ids(f)) for f in view.warnings})
            if len(talked) == 2:
                ids = talked
            elif kind == check_talk.WHY and len(warned) == 1:
                ids = [i for i in everything if i in warned[0]]
            else:
                choices = view.pairs_of(everything)
        elif not ids and (points is None or points == 0 and len(talked) > 1 and not re.search(r'\b(?:tat ca|toan bo)\b', turn.words if turn else '')):
            ids = talked  # "Các thuốc này" right after an answer about two of them.
        ids = [i for i in everything if i in ids] or everything
        if kind in {check_talk.NEXT, check_talk.COMPLETE, check_talk.EXPLAIN}:
            ids = everything  # Always about the whole list.
        elif kind == check_talk.WORST and view.warnings:  # A following "Tại sao?" means the pair just named.
            top = {i for f in check_answers.top(view) for i in view.ids(f)}
            ids = [i for i in everything if i in top]
        names = [view.names[i] for i in ids]
        findings = view.about(ids)
        if choices is not None:
            lines = check_answers.choose(view, choices)
            ask = 'Tại sao {} và {} tương tác?' if kind == check_talk.WHY else '{} và {} có sao không?'
            first = [frozenset(view.ids(f)) for f in view.warnings if len(view.ids(f)) == 2]
            chips = [ask.format(*(view.names[i] for i in everything if i in pair)) for pair in dict.fromkeys([*first, *choices])]
        else:
            lines = {check_talk.DANGER: lambda: check_answers.danger(view, ids), check_talk.WHY: lambda: check_answers.why(view, ids),
                     check_talk.WHICH: lambda: check_answers.which(view, findings), check_talk.WORST: lambda: check_answers.worst(view),
                     check_talk.NEXT: lambda: check_answers.next_steps(view), check_talk.SPACING: lambda: check_answers.spacing(view, ids),
                     check_talk.COMPLETE: lambda: check_answers.complete(view)}.get(kind, lambda: check_answers.summary(view))()
            chips = [c for c, asked in ((M.CHIP_WHY if view.warnings else None, check_talk.WHY), (M.CHIP_NEXT, check_talk.NEXT)) if asked != kind]
        if saved.get('action_configuration') != self._action_configuration('ASSESS'):
            lines, chips = [M.CHECK_OLD_DATA, *lines], [M.CHIP_CHECK]
        from patient_record.profile import PROFILE_CHANGED
        if self.repo._one(f'SELECT {PROFILE_CHANGED} AS changed FROM msa.safety_assessments a WHERE a.id=%s', (view.assessment['id'],))['changed']:
            lines = [*lines, M.CHECK_PROFILE_CHANGED]
        shown = findings if choices is None and kind in {check_talk.DANGER, check_talk.WHY, check_talk.WHICH, check_talk.SPACING} else view.warnings
        refs = [EvidenceRef(source_id=str(f['id']), locator='msa.safety_findings/' + str(f['id']),
                            scope='Source-backed finding for the retained snapshot only') for f in shown]
        refs.append(EvidenceRef(source_id=str(view.assessment['id']), locator='msa.safety_assessments/' + str(view.assessment['id']),
                                sha256=view.assessment.get('result_digest'),
                                scope='Exact retained assessment and snapshot; never a general statement of safety'))
        complete = not view.gaps and not view.interrupted
        return Answer(text=render_answer(lines, [], refs), status='WORKING' if complete and choices is None else 'PARTIAL',
                      coverage='CLARIFICATION' if choices is not None else 'ASSESSMENT_SCOPED', evidence_refs=refs,
                      facts=[{'kind': 'check_question', 'question': kind, 'answered': choices is None, 'medicines': names,
                              'assessment_id': str(view.assessment['id']), 'finding_ids': [str(f['id']) for f in shown]}],
                      display_blocks=[b for b in [chips_block(chips)] if b]), {
                          'entries': ids if choices is None else [], 'names': names, 'source_medication_ids': []}

    @staticmethod
    def _message_metadata(blocks):
        """Assistant message metadata keeping display blocks (chips, warnings) across page reloads."""
        blocks = [block for block in blocks or [] if block]
        return {'schema': 'message.v4', 'content_refs': [], 'display_blocks': blocks} if blocks else None

    def _persist_caution(self, response, decision):
        """Tier 2: the extraction/legacy reply is stored by the dialogue manager without the notice, so the
        notice is stored as its own assistant message right after it (history and reload keep the warning)."""
        warnings = [b for b in response.display_blocks if b.get('type') == 'warning' and b.get('level') == 'caution']
        if decision.safety.level != 'CAUTION' or decision.route == router.EMERGENCY or not warnings:
            return response
        workflow = self.bot.store.workflow(response.workflow_id)
        self.repo.append_message(workflow['conversation_id'], 'ASSISTANT', warnings[0]['text'],
                                 self._message_metadata(warnings[:1]))
        return response

    # -- G1 routing / G3 deterministic answers ----------------------------------
    def _confirms(self, text, workflow, _voice=None):
        """"Xác nhận", or in more natural words ("Rồi, xác nhận") while an unchanged list waits for exactly this answer (G9.5.1)."""
        return is_confirmation(text) or is_confirmation(text, pending=True) and self.bot.waits_for_confirmation(workflow, _voice=_voice)

    def _confirms_and_checks(self, text, workflow, _voice=None):
        return check_talk.confirms_and_checks(text) or check_talk.confirms_and_checks(text, pending=True) and self.bot.waits_for_confirmation(workflow, _voice=_voice)

    def _route(self, text, workflow, safety):
        ctx = workflow['context']
        if not safety.emergency and self._confirms(text, workflow, ctx.get('voice_draft')):
            return router.RouteDecision(router.LEGACY, reason='workflow_control', safety=safety)
        mentions, suggestions, unknown, failed = (), (), (), False
        if self.catalog is not None and not safety.emergency:
            try:
                mentions = tuple(self.catalog.mentions(text))
                suggestions = () if mentions else tuple(self.catalog.suggestions(text))
                unknown = tuple(self.catalog.unknown_names(text, mentions))
            except Exception:  # Catalog unavailable: answer deterministically, never fall back to generation.
                mentions, suggestions, unknown, failed = (), (), (), True
        pending = (ctx.get('pending_questions') or [{}])[0].get('field_key')
        decision = router.route(text, safety=safety, mentions=mentions, state=workflow['state'], pending_field=pending,
                                has_entries=bool(ctx.get('entry_version_ids')), has_context=bool(self._catalog_context(workflow).get('source_medication_ids')),
                                catalog_available=self.catalog is not None and not failed, catalog_failed=failed,
                                document_question=document_question(text), suggestions=suggestions, unknown=unknown)
        if decision.route in {router.INTERACTION, router.MED_LIMIT} and (mentions or unknown):  # "Panadol với vitamin …": both are answered.
            beside = [n for n in check_talk.beside_names(text, [m.surface for m in mentions]) if not any(fold(u) in fold(n) or fold(n) in fold(u) for u in unknown)]
            if decision.route == router.INTERACTION and len(mentions) + len(unknown) == 1 and not beside:
                beside = check_talk.class_names(text)  # "Tôi uống vitamin mỗi ngày, có tương tác với Aspirin không?"
            whole = [next((n for n in check_talk.class_names(text) if fold(u) in fold(n)), u) for u in unknown]
            decision = replace(decision, unknown=tuple(dict.fromkeys([*whole, *beside])))
        return decision

    def _catalog_context(self, workflow):
        """The medicine that "nó" / "thuốc này" can mean: the one the last answer was about (B026).

        While a review is shown, and after confirmation, the workflow context is frozen, so the last answer itself keeps it."""
        if workflow['state'] not in {'AWAITING_CONFIRMATION', 'COMPLETED'}:
            return workflow['context'].get('catalog_context') or {}
        last = next((m for m in reversed(self._messages(workflow)) if m['role'] == 'ASSISTANT'), None)
        return ((last or {}).get('metadata') or {}).get('catalog_context') or {}

    def _new_catalog_context(self, decision, text, answer):
        """What a later "nó" refers to. Several medicines, or a name nobody knows, make it unclear: then it is asked."""
        products = [f for f in answer.facts if f.get('kind') == 'catalog_product' and f.get('accepted_product')]
        asked = list(self.catalog.asked(decision.mentions, text)) if self.catalog is not None and decision.mentions else []
        if len(asked) + len(decision.unknown) + decision.follow_up > 1:
            names = [m.surface for m in asked] or [f['brand_name'] for f in products]
            return {'source_medication_ids': [], 'names': names}
        if len(products) == 1:
            return {'source_medication_ids': [products[0]['source_medication_id']],
                    'surface': products[0]['brand_name'], 'key': products[0]['brand_name'].lower()}
        if asked:
            return {'source_medication_ids': list(asked[0].product_ids), 'surface': asked[0].surface, 'key': asked[0].key}
        return {}

    def _context_mentions(self, workflow):
        from ..qa_pipeline.catalog import Mention
        saved = self._catalog_context(workflow)
        if not saved.get('source_medication_ids'):
            return ()
        return (Mention(kind='product', key=saved.get('key', ''), surface=saved.get('surface', ''),
                        product_ids=tuple(saved['source_medication_ids'])),)

    def _names_in_talk(self, workflow):
        """Names to choose from when a question does not say which medicine: those just discussed, then the list."""
        return list(dict.fromkeys([*(self._catalog_context(workflow).get('names') or []),
                                   *(f['name_raw'] for f in self._entry_fields(workflow) if f.get('name_raw'))]))

    def _entry_fields(self, workflow):
        ids = workflow['context'].get('entry_version_ids') or []
        return [self.repo._owned('medication_entry_versions', i)['medication_fields'] for i in ids]

    @staticmethod
    def _assess_spoken(text):
        """A misheard sign ("co dật" for "co giật") still counts; the ordinary reading is never lowered."""
        safety = assess_safety(text)
        if safety.emergency:
            return safety
        from ...voice.name_hints import emergency_spelling
        spoken = assess_safety(emergency_spelling(text))
        return spoken if spoken.emergency else safety

    @classmethod
    def _assess_draft(cls, draft):
        """The transcript to send and, until the user edits it, the second reading: a sign in either one counts."""
        safety = cls._assess_spoken(draft['text'])
        other = cls._other_reading(draft)
        if safety.emergency or not other:
            return safety
        second = cls._assess_spoken(other)
        return second if second.emergency else safety

    @staticmethod
    def _other_reading(draft):
        """The second reading of the recording. Once the user edits the transcript it says nothing about it any more."""
        from ...voice.name_hints import separate_repeated_number
        return draft.get('other_reading', '') if draft['text'] == separate_repeated_number(draft['raw_transcript']) else ''

    @staticmethod
    def _emergency_message(safety):
        return M.emergency_message(safety.categories)

    def _last_emergency(self, workflow):
        """The emergency answer given just before, so "Tôi phải làm gì bây giờ?" repeats it (G9.2)."""
        last = next((m for m in reversed(self._messages(workflow)) if m['role'] == 'ASSISTANT'), None)
        block = next((b for b in _stored_blocks((last or {}).get('metadata') or {})
                      if b.get('type') == 'warning' and b.get('level') == 'emergency'), None)
        return block and Answer(text=block['text'], status='WORKING', coverage='SAFETY_ESCALATION', display_blocks=[block],
                                facts=[{'kind': 'safety_escalation', 'level': 'EMERGENCY', 'repeated': True,
                                        'categories': block.get('categories', [])}])

    def _deterministic_answer(self, decision, text, workflow):
        route = decision.route
        if decision.reason in {'no_topic', 'no_topic_after_check'}:
            repeated = self._last_emergency(workflow)
            if repeated:
                return repeated
        if route == router.EMERGENCY:
            message = self._emergency_message(decision.safety)
            return Answer(text=message, status='WORKING', coverage='SAFETY_ESCALATION',
                          facts=[{'kind': 'safety_escalation', 'level': 'EMERGENCY',
                                  'categories': list(decision.safety.categories),
                                  'vocabulary_version': VOCABULARY_VERSION,
                                  'clinical_review_status': CLINICAL_REVIEW_STATUS}],
                          display_blocks=[warning_block('emergency', message, categories=decision.safety.categories)])
        if route == router.REFUSE_SCOPE:
            about = [m.surface for m in decision.mentions] + list(decision.unknown)
            return Answer(text='\n'.join([M.REFUSE[decision.refusal], *([M.USAGE_ASKED.format(name=', '.join(about))] if about else [])]), status='WORKING', coverage='OUT_OF_SCOPE',
                          facts=[{'kind': 'scope_refusal', 'reason': decision.refusal}])
        if route == router.APP_HELP and decision.kind == 'thanks':
            return Answer(text=M.THANKS, status='WORKING', coverage='APPLICATION_FUNCTIONALITY',
                          facts=[{'kind': 'application_help', 'topic': 'thanks'}])
        if route == router.APP_HELP:
            return Answer(text=M.APP_HELP_HOW_TO if decision.kind == 'how_to' else M.APP_HELP, status='WORKING',
                          coverage='APPLICATION_FUNCTIONALITY', facts=[{'kind': 'application_help', 'topic': decision.kind}],
                          evidence_refs=[_help_ref('APP_HELP_HOW_TO' if decision.kind == 'how_to' else 'APP_HELP')],
                          display_blocks=[chips_block(['Tôi đang uống Panadol 500mg mỗi sáng',
                                                       'Panadol Extra có hoạt chất gì?', 'Cách nhập toa thuốc?'])])
        if route == router.FAQ:
            if decision.kind == 'explain_result':
                if workflow['state'] == 'COMPLETED' and self._last_check(workflow):
                    return self._check_answer(workflow, check_talk.EXPLAIN)[0]
                return Answer(text=M.FAQ_EXPLAIN_NO_RESULT, status='PARTIAL', coverage='APPLICATION_FUNCTIONALITY',
                              facts=[{'kind': 'no_assessment_result'}])
            return Answer(text=M.FAQ_SOURCES, status='WORKING', coverage='APPLICATION_FUNCTIONALITY',
                          facts=[{'kind': 'data_sources_faq'}], evidence_refs=[_help_ref('FAQ_SOURCES')])
        if route == router.MED_CLASS:
            match = re.search(r'(?:thuốc |nhóm (?:thuốc )?)?(\S+(?: \S+){0,2}?)\s+(?:là gì|là thuốc gì|dùng|có tác dụng|có công dụng|gồm|có những|trị|chữa)',
                              text, re.I)
            name = (match.group(1) if match else decision.kind).strip(' "\'?')
            return Answer(text=M.MED_CLASS.format(name=name), status='PARTIAL', coverage='MEDICATION_CLASS_NOT_COVERED',
                          facts=[{'kind': 'medication_class_question', 'class_term': decision.kind, 'answered': False}],
                          display_blocks=[chips_block(['Panadol Extra dùng để làm gì?', 'Cách nhập toa thuốc?'])])
        if route in {router.CLARIFY, router.CLARIFY_MED}:
            names = self._names_in_talk(workflow)
            message = ((M.CLARIFY_AMONG.format(names=', '.join(names)) if names else M.CLARIFY_WHICH_MEDICATION) if route == router.CLARIFY_MED else
                       M.CLARIFY_TOPIC if decision.kind == 'topic' else M.CLARIFY)
            options = [f'{n} dùng để làm gì?' for n in names] if route == router.CLARIFY_MED else [] if decision.kind == 'topic' else [
                'Tôi đang uống Panadol 500mg mỗi sáng', 'Panadol Extra có hoạt chất gì?', 'Cách nhập toa thuốc?']
            return Answer(text=message, status='PARTIAL', coverage='CLARIFICATION',
                          facts=[{'kind': 'clarification', 'reason': decision.reason}],
                          display_blocks=[b for b in [chips_block(options)] if b])
        # Catalog-backed medication routes (G3): verified snapshot only, never generated.
        mentions = decision.mentions or (self._context_mentions(workflow) if decision.follow_up else ())
        if route == router.MED_LIMIT and not mentions:
            entries = self._entry_fields(workflow) if decision.follow_up else []
            notice = self.catalog.unknown_notice(decision.unknown)[0] if decision.unknown else None
            line = (M.USAGE_ENTRY.format(name=entries[0].get('name_raw') or 'thuốc này', schedule=schedule(entries[0]) or
                    entry_summary(entries[0])) if len(entries) == 1 else None)
            lines = [*filter(None, [notice, line]), M.USAGE_LIMIT]
            return Answer(text='\n'.join(lines), status='PARTIAL', coverage='USAGE_ADVICE_NOT_PROVIDED',
                          limitations=[M.USAGE_ADVICE_LIMITATION], facts=[{'kind': 'usage_advice_not_provided'}])
        if self.catalog is None or decision.reason == 'catalog_unavailable':
            return Answer(text=M.LOOKUP_UNAVAILABLE, status='UNAVAILABLE', coverage='CATALOG_UNAVAILABLE')
        try:
            if route == router.INTERACTION:
                return self.catalog.interaction(mentions, decision.unknown)
            if route == router.MED_LIMIT:
                return self.catalog.limit(mentions, text, decision.unknown)
            if not mentions:
                suggestions = () if decision.follow_up else self.catalog.suggestions(text)
                if suggestions:  # Offer, never auto-select, a spelling correction.
                    match = QUERY_NAME.search(text)
                    return self.catalog.not_found(match.group(1).strip(' "\'') if match else None, suggestions)
                if decision.unknown:
                    return self.catalog.not_found(', '.join(decision.unknown))
                if decision.follow_up or route == router.MED_USAGE:
                    names = self._names_in_talk(workflow)
                    return Answer(text=M.CLARIFY_AMONG.format(names=', '.join(names)) if names else M.CLARIFY_WHICH_MEDICATION,
                                  status='PARTIAL', coverage='CLARIFICATION',
                                  facts=[{'kind': 'clarification', 'reason': 'no_medication_named'}],
                                  display_blocks=[b for b in [chips_block([f'{n} dùng để làm gì?' for n in names])] if b])
                match = QUERY_NAME.search(text)
                return self.catalog.not_found(match.group(1).strip(' "\'') if match else None)
            if route == router.MED_USAGE:
                return self.catalog.usage(mentions, text, decision.unknown)
            return self.catalog.lookup(mentions, decision.kind, text, decision.unknown)
        except Exception:
            return self.catalog.unavailable() if hasattr(self.catalog, 'unavailable') else Answer(
                text=M.LOOKUP_UNAVAILABLE, status='UNAVAILABLE', coverage='CATALOG_UNAVAILABLE')

    @staticmethod
    def _with_caution(answer, safety, route):
        if route == router.EMERGENCY:
            return answer
        notices = []
        # Safety-gate v2.4: an exempted emergency signal (knowledge question, remote past) keeps the 115 reminder.
        if getattr(safety, 'reminder', ()):
            notices.append((M.EMERGENCY_REMINDER, ('emergency_reminder', *safety.reminder)))
        if safety.level == 'CAUTION' and safety.caution_categories:
            groups = ', '.join(dict.fromkeys(M.CAUTION[c] for c in safety.caution_categories if c in M.CAUTION))
            notices.append((M.CAUTION_TEMPLATE.format(groups=groups), safety.caution_categories))
        if not notices:
            return answer
        return answer.model_copy(update={'text': '\n'.join([*(text for text, _ in notices), answer.text]), 'display_blocks': [
            *(warning_block('caution', text, categories=categories) for text, categories in notices), *answer.display_blocks]})

    def _decorate(self, response, decision, *, answer=None):
        """Attach route/display blocks; legacy routes get the caution notice in the response only."""
        if decision is None:
            return response
        response.route = decision.route
        if (answer is None and (decision.safety.level == 'CAUTION' or getattr(decision.safety, 'reminder', ()))
                and decision.route != router.EMERGENCY):
            notice = self._with_caution(Answer(text='', status='WORKING', coverage='NONE'), decision.safety, decision.route)
            if notice.display_blocks:
                response.assistant_message = notice.text + response.assistant_message
                response.display_blocks = list(notice.display_blocks)
        blocks = [block for result in response.qa_results for block in result.display_blocks]
        response.display_blocks = [*response.display_blocks, *[b for b in blocks if b not in response.display_blocks]]
        return response

    def _deterministic_turn(self, request, decision, *, _voice=None, answer=None, talk=None):
        """Read-only answer: no extraction, no entry writes, no confirmation or revision change of a review."""
        with self.bot.store.turn(request.workflow_id):
            workflow = self.bot._check(request.workflow_id, request.revision)
            if workflow['state'] in {'CANCELLED', 'FAILED'}:
                raise ValueError('Terminal workflow; start a new dialogue')
            answer = self._with_caution(answer or self._deterministic_answer(decision, request.text, workflow),
                                        decision.safety, decision.route)
            intent = ROUTE_INTENT[decision.route]
            next_action = ('SEEK_EMERGENCY_CARE' if answer.coverage == 'SAFETY_ESCALATION' else 'ASK_CLARIFICATION'
                           if answer.coverage == 'CLARIFICATION' else 'SHOW_ANSWER')
            if _voice and workflow['state'] == 'AWAITING_CONFIRMATION':
                self._save_voice_draft(workflow, None)  # Sent: a transcript left behind would lock the conversation.
                workflow = self.bot.store.workflow(request.workflow_id)
            # Help, thanks and refusals leave the subject as it is; anything else sets it anew.
            talk = (talk if talk is not None else self._catalog_context(workflow) if decision.route in {router.APP_HELP, router.FAQ, router.REFUSE_SCOPE, router.EMERGENCY}
                    else self._new_catalog_context(decision, request.text, answer))
            if heard := self._catalog_context(workflow).get('heard'):
                talk = {'heard': heard, **talk}  # Complaints read by the model stay known for this conversation.
            self.repo.append_message(workflow['conversation_id'], 'USER', request.text, message_metadata(_voice))
            if workflow['state'] == 'COMPLETED':
                saved = self._saved_action(workflow)
                response = (ApplicationResponse.model_validate_json(json.dumps(saved['application_response'])) if saved else
                            self._response(Reply(text='', workflow_id=workflow['id'], revision=workflow['revision'], state=workflow['state'])))
                response.assistant_message, response.qa_results = answer.text, [answer]
                response.evidence_refs, response.executed_action = answer.evidence_refs, None
                response.dialogue_act, response.active_intents = DialogueAct.ASK_QUESTION, [intent]
                response.next_action, response.display_blocks = next_action, []
                return self._retain_response(workflow, self._decorate(response, decision, answer=answer), catalog_context=talk)
            ctx = deepcopy(workflow['context'])
            asked = (ctx.get('pending_questions') or [{}])[0]
            pending, text = asked.get('question'), answer.text
            if decision.route in {router.HEALTH, router.SMALL_TALK} and asked.get('field_key') in PASSING_QUESTIONS:
                pending = None
            if answer.coverage != 'SAFETY_ESCALATION':
                if workflow['state'] == 'AWAITING_CONFIRMATION':
                    text += '\n\n' + M.REVIEW_PENDING
                elif pending:
                    text += '\n\n' + M.PENDING_REMINDER.format(question=pending)
            if workflow['state'] == 'AWAITING_CONFIRMATION':
                # The displayed review and its digest stay exactly as confirmed-able, and so do its quick replies.
                chips = chips_block(workflow['context'].get('reply_chips') or [])
                if chips and answer.coverage != 'SAFETY_ESCALATION' and not any(b.get('type') == 'chips' for b in answer.display_blocks):
                    answer = answer.model_copy(update={'display_blocks': [*answer.display_blocks, chips]})
                self.repo.append_message(workflow['conversation_id'], 'ASSISTANT', text,
                                         {**(self._message_metadata(answer.display_blocks) or {'schema': 'message.v4', 'content_refs': []}),
                                          'catalog_context': talk})
                response = self._response(Reply(text=text, workflow_id=workflow['id'], revision=workflow['revision'],
                                                state=workflow['state']))
                response.qa_results, response.evidence_refs = [answer], answer.evidence_refs
                response.dialogue_act, response.active_intents = DialogueAct.ASK_QUESTION, [intent]
                response.next_action, response.display_blocks = next_action, []
                return self._decorate(response, decision, answer=answer)
            if _voice:
                ctx.pop('voice_draft', None)
            ctx['catalog_context'] = talk
            ctx.update(qa_results=[answer.model_dump(mode='json')], dialogue_act='ASK_QUESTION',
                       active_intents=[intent.value], next_action=next_action)
            ctx.pop('error_code', None)
            reply = self.bot._reply(workflow, text, context=ctx, metadata=self._message_metadata(answer.display_blocks))
            return self._decorate(self._response(reply), decision, answer=answer)

    def resume_voice(self, workflow_id):
        workflow = self.bot.store.workflow(workflow_id)
        raw = workflow['context'].get('voice_draft')
        safety = self._assess_draft(raw) if raw else None
        return VoicePreview(workflow_id=workflow['id'], revision=workflow['revision'],
            draft=VoiceDraft.model_validate_json(json.dumps(raw)) if raw else None,
            hints=self._voice_hints(raw, workflow['context']) if raw and not safety.emergency else [],
            emergency_text=self._emergency_message(safety) if raw and safety.emergency else None,
            retry_allowed=workflow['state'] not in {'COMPLETED', 'CANCELLED', 'FAILED'},
            next_action='REVIEW_VOICE_DRAFT' if raw else 'TYPE_OR_RECORD')

    def _voice_hints(self, draft, ctx):
        """Registered names that sound like the ones heard. Help only: any failure leaves the transcript as it is."""
        try:
            from ...voice.name_hints import catalog_names, name_hints, separate_repeated_number, spoken_command
            text = draft['text']
            other = self._other_reading(draft)
            asked = (ctx.get('pending_questions') or [{}])[0].get('field_key')
            command = spoken_command(text)
            if command:
                return [VoiceHint(kind='COMMAND', heard=text, options=[command])]
            if self.catalog is None:
                return []
            return [VoiceHint(kind='NAME', heard=h.heard, in_catalog=h.in_catalog, options=list(h.options),
                              other_strengths={name: list(values) for name, values in h.other_strengths})
                    for h in name_hints(text, catalog_names(self.catalog.index), separate_repeated_number(other),
                                         naming=asked in {'name_raw', 'unread_medication'})]
        except Exception as error:
            logging.getLogger(__name__).warning('Voice name hints unavailable: %s', type(error).__name__)
            return []

    def _save_voice_draft(self, workflow, draft):
        ctx = deepcopy(workflow['context'])
        if draft is None:
            ctx.pop('voice_draft', None)
        else:
            ctx['voice_draft'] = draft.model_dump(mode='json')
        if workflow['state'] == 'AWAITING_CONFIRMATION':
            self.bot.keep_review(workflow, ctx)  # The medication review on screen stays valid at the new revision.
        else:
            self.bot._transition(workflow, workflow['state'], ctx)
        return self.resume_voice(workflow['id'])

    def preview_voice(self, request: VoiceRequest):
        from ... import api as intake_api
        from ...voice.asr import VoiceInputError, _to_bytes
        from ...voice.name_hints import separate_repeated_number

        with self.bot.store.turn(request.workflow_id):
            workflow = self.bot._check(request.workflow_id, request.revision)
            if workflow['state'] in {'COMPLETED', 'CANCELLED', 'FAILED'}:
                raise ValueError('Start or revise an active workflow before voice input')
            try:
                audio = _to_bytes(request.audio_payload)
                result = intake_api.transcribe_voice(audio, request.language)
                if len(result['raw_transcript']) > 12000:
                    raise VoiceInputError('INVALID_AUDIO', 'Transcript exceeds the message limit')
            except VoiceInputError as error:
                return self.resume_voice(request.workflow_id).model_copy(update={'error_code': error.code})
            # The current adapter does not retain audio objects. Core AUDIO requires
            # a real retained object; record the ASR text as TEXT instead of inventing
            # a locator. Keep the source-byte digest as separate provenance.
            inp = self.repo.record_input(workflow['intake_session_id'], 'TEXT',
                result['raw_transcript'].encode('utf-8'), content_type='text/plain; charset=utf-8',
                payload={'schema': 'input.v4', 'digest_basis': 'ORIGINAL_BYTES',
                         'text': result['raw_transcript'], 'input_source': 'VOICE',
                         'audio_retained': False, 'audio_sha256': hashlib.sha256(audio).hexdigest(),
                         'language': request.language, 'confidence_score': result['confidence_score']})
            draft = VoiceDraft(draft_id=uuid4(), audio_input_id=inp['id'],
                raw_transcript=result['raw_transcript'], text=separate_repeated_number(result['raw_transcript']),
                confidence_score=result['confidence_score'], language=request.language,
                unsure_numbers=result.get('unsure_numbers', []), other_reading=result.get('other_reading', ''))
            return self._save_voice_draft(workflow, draft)

    def _voice_draft(self, request):
        workflow = self.bot._check(request.workflow_id, request.revision)
        draft = workflow['context'].get('voice_draft')
        if not draft or draft['draft_id'] != str(request.draft_id):
            raise ValueError('Voice draft changed; reload and review it')
        return workflow, VoiceDraft.model_validate_json(json.dumps(draft))

    def edit_voice(self, request: VoiceEditRequest):
        with self.bot.store.turn(request.workflow_id):
            workflow, draft = self._voice_draft(request)
            if not request.text.strip():
                raise ValueError('Voice draft must contain text')
            return self._save_voice_draft(workflow, draft.model_copy(update={'text': request.text}))

    def discard_voice(self, request: VoiceDraftRequest):
        with self.bot.store.turn(request.workflow_id):
            workflow, _ = self._voice_draft(request)
            return self._save_voice_draft(workflow, None)

    def submit_voice(self, request: VoiceSubmitRequest):
        if request.explicit_confirmation is not True:
            raise ValueError('Explicit review of the voice transcript is required')
        with self.bot.store.turn(request.workflow_id):
            _, draft = self._voice_draft(request)
            # The exact reviewed text enters the same turn routing/extraction as typing.
            # NLP failure retains the editable draft; success consumes it.
            return self.send(TurnRequest(workflow_id=request.workflow_id, revision=request.revision,
                text=draft.text), _voice=draft.model_dump(mode='json'))

    def _document_turn(self, request, *, _voice=None, decision=None):
        """Knowledge questions need no single drug target or medication extraction."""
        with self.bot.store.turn(request.workflow_id):
            workflow = self.bot._check(request.workflow_id, request.revision)
            if workflow['state'] in {'CANCELLED', 'FAILED'}:
                raise ValueError('Terminal workflow; start a new dialogue')
            answer = self.qa.answer(Intent.MEDICATION_QA, RetrievalQuery(request.text, 'document'))
            self.repo.append_message(workflow['conversation_id'], 'USER', request.text, message_metadata(_voice))
            if workflow['state'] == 'COMPLETED':
                saved = self._saved_action(workflow)
                response = (ApplicationResponse.model_validate_json(json.dumps(saved['application_response'])) if saved else
                            self._response(Reply(text='', workflow_id=workflow['id'], revision=workflow['revision'], state=workflow['state'])))
                response.assistant_message, response.qa_results = answer.text, [answer]
                response.evidence_refs, response.executed_action = answer.evidence_refs, None
                response.dialogue_act, response.active_intents = DialogueAct.ASK_QUESTION, [Intent.MEDICATION_QA]
                response.next_action = 'SHOW_ANSWER' if answer.evidence_refs else 'UNAVAILABLE'
                response.display_blocks = []
                return self._retain_response(workflow, self._decorate(response, decision))
            ctx = deepcopy(workflow['context'])
            heard = (ctx.pop('catalog_context', None) or {}).get('heard')  # The talk has moved on: a later "nó" is not the medicine from before.
            if heard:
                ctx['catalog_context'] = {'heard': heard}
            if _voice:
                ctx.pop('voice_draft', None)
            ctx.update(qa_results=[answer.model_dump(mode='json')], dialogue_act='ASK_QUESTION',
                       active_intents=[Intent.MEDICATION_QA.value], next_action='SHOW_ANSWER' if answer.evidence_refs else 'UNAVAILABLE')
            ctx.pop('error_code', None)
            if workflow['state'] == 'AWAITING_CONFIRMATION':
                # Use the existing review renderer so a side question cannot make
                # the displayed draft/revision or confirmation digest stale.
                self.repo.append_message(workflow['conversation_id'], 'ASSISTANT', answer.text)
                reply = self.bot._display(workflow, ctx)
            else:
                reply = self.bot._reply(workflow, answer.text, context=ctx)
            return self._decorate(self._response(reply), decision)

    def resume(self, workflow_id):
        workflow = self.bot.store.workflow(workflow_id)
        ctx = workflow['context']
        if workflow['state'] == 'COMPLETED':
            saved = self._saved_action(workflow)
            if saved:
                self.handoff(workflow_id)  # Recheck current target versions before returning retained results.
                response = ApplicationResponse.model_validate_json(json.dumps(saved['application_response']))
                response.capability_status = self.capabilities()
                return response
        text = ctx.get('assistant_message', M.RESUMED)
        if workflow['state'] == 'AWAITING_CONFIRMATION':
            draft = ctx.get('draft') or {}
            if draft.get('display_message_id'):
                text = self.repo._owned('conversation_messages', draft['display_message_id'])['text_content']
        return self._response(Reply(text=text, workflow_id=workflow['id'], revision=workflow['revision'], state=workflow['state']))

    def confirm(self, request: ConfirmationRequest):
        return self._response(self.bot.confirm(request.workflow_id, expected_revision=request.revision,
            request_key=request.request_key, explicit_confirmation=request.explicit_confirmation))

    def save_manual(self, request: ManualInputRequest, *, _allow_confirmed=False):
        """Persist an explicit catalog selection/form for review, never identify it."""
        with self.bot.store.turn(request.workflow_id):
            workflow = self.bot._check(request.workflow_id, request.revision)
            if workflow['state'] in {'COMPLETED', 'CANCELLED', 'FAILED'}:
                raise ValueError('Start or revise an active workflow before manual input')
            if workflow['context'].get('voice_draft'):
                raise ValueError('Submit or discard the pending voice draft first')
            if not self.dataset_build or not self.repo._one(
                    'SELECT msa.published(%s) AS ok', (self.dataset_build,))['ok']:
                raise ValueError('Manual selection requires a published Core catalog build')
            if request.dataset_build is not None and request.dataset_build != self.dataset_build:
                raise ValueError('Catalog version changed; search and review the product again')
            products = self.repo._all('''SELECT * FROM msa_ref.medications
                WHERE dataset_build=%s AND source_medication_id=%s''',
                (self.dataset_build, request.source_medication_id))
            if len(products) != 1:
                raise ValueError('Selected catalog ID must resolve to exactly one Core product')
            product = products[0]
            selection = {'dataset_build': self.dataset_build, 'medication_id': str(product['id']),
                'source_medication_id': product['source_medication_id'], 'brand_name': product['brand_name'],
                'dosage_form': product['dosage_form'],
                'registration_token': product['product_details'].get('registration_token')}
            rows = self.bot.store.entries(workflow)
            index = None
            if isinstance(request, ManualEditRequest):
                indexes = [n for n, row in enumerate(rows) if str(row['id']) == str(request.entry_version_id)]
                if len(indexes) != 1:
                    raise ValueError('Manual edit target is not in the current workflow review')
                index = indexes[0]
                self.bot.store.assert_latest(rows[index])
                if rows[index]['confirmed_at'] is not None and not _allow_confirmed:
                    raise ValueError('Revise confirmed medication through the existing correction flow')
            med = request.medication
            if not med.name_raw or fold(med.name_raw) != fold(product['brand_name']):
                raise ValueError('Form name differs from the explicitly selected catalog product')
            form = med.model_dump(mode='json')
            payload = {'schema': 'input.v4', 'digest_basis': 'ORIGINAL_BYTES', 'input_source': 'MANUAL',
                'manual_fields': {'selected_product': selection, 'medication': form}}
            text = json.dumps(payload['manual_fields'], ensure_ascii=False, sort_keys=True)
            message = self.repo.append_message(workflow['conversation_id'], 'USER', text,
                {'schema': 'message.v4', 'content_refs': [], 'input_source': 'MANUAL', 'selected_product': selection})
            inp = self.repo.record_input(workflow['intake_session_id'], 'MANUAL', text.encode('utf-8'),
                payload=payload, content_type='application/json; charset=utf-8', message=message['id'])
            attempt = self.repo.record_extraction(inp['id'], 'manual-form', 'manual-form-v1', extraction([med]))
            ctx = deepcopy(workflow['context'])
            if index is None:
                rows.append(self.repo.create_item(attempt['id'], 1, fields(med)))
                # G8.8: a medicine added by hand settles only the unread one it is, never another.
                self.bot.settle_unread(ctx, [med], ctx.get('pending_questions') or [])
            else:
                rows[index] = self.repo.correct_entry(rows[index]['id'], fields(med), source_extraction=attempt['id'])
            ctx.update(entry_version_ids=[str(row['id']) for row in rows], pending_confirmation=None,
                awaiting_purpose=False, active_intents=[Intent.ADD_MEDICATION.value],
                dialogue_act='CORRECT' if index is not None else 'PROVIDE_INFO', qa_results=[])
            ctx.pop('error_code', None)
            return self._response(self.bot._intake_progress(workflow, ctx, rows))

    def revise(self, workflow_id, *, expected_revision=None):
        with self.bot.store.turn(workflow_id):
            if expected_revision is not None:
                self.bot._check(workflow_id, expected_revision)
            return self._response(self.bot.revise(workflow_id))

    def edit_entry(self, request: EntryEditRequest):
        """Explicit form correction; retain the real source and catalog choice."""
        with self.bot.store.turn(request.workflow_id):
            workflow = self.bot._check(request.workflow_id, request.revision)
            if workflow['state'] in {'COMPLETED', 'CANCELLED', 'FAILED'} or workflow['context'].get('voice_draft'):
                raise ValueError('Start an explicit revision or finish transcript review before editing')
            rows = self.bot.store.entries(workflow)
            indexes = [i for i, row in enumerate(rows) if str(row['id']) == str(request.entry_version_id)]
            if len(indexes) != 1:
                raise PermissionError('Entry is outside the current owned review')
            index = indexes[0]
            prior = rows[index]
            self.bot.store.assert_latest(prior)
            if prior['confirmed_at'] is not None:
                previous = workflow['context'].get('revises_workflow_id')
                old = self.bot.store.workflow(previous) if previous else None
                if not old or old['state'] != 'COMPLETED' or str(prior['id']) not in old['context'].get('entry_version_ids', []):
                    raise ValueError('Confirmed entries require an explicit correction workflow')
            selected = manual_selection(self.repo, prior)
            source_id = request.source_medication_id or (selected or {}).get('source_medication_id')
            if source_id:
                return self.save_manual(ManualEditRequest(workflow_id=request.workflow_id, revision=request.revision,
                    entry_version_id=request.entry_version_id, source_medication_id=source_id, medication=request.medication,
                    dataset_build=request.dataset_build or (selected or {}).get('dataset_build')),
                    _allow_confirmed=True)
            attempt = self.repo._owned('intake_extractions', prior['source_extraction_id'])
            inp = self.repo._owned('intake_inputs', attempt['input_id'])
            source = inp['payload_or_locator'].get('input_source', 'TEXT')
            result = extraction([request.medication])
            result.update(original_extraction_id=str(attempt['id']), user_reviewed_fields=request.medication.model_dump(mode='json'))
            correction = self.repo.record_extraction(inp['id'], 'user-form-review', 'intake-ui-v1', result)
            rows[index] = self.repo.correct_entry(prior['id'], fields(request.medication), source_extraction=correction['id'])
            self.repo.append_message(workflow['conversation_id'], 'USER', request.medication.model_dump_json(),
                {'schema': 'message.v4', 'content_refs': [], 'input_source': source + '_REVIEW'})
            ctx = deepcopy(workflow['context'])
            ctx.update(entry_version_ids=[str(row['id']) for row in rows], pending_confirmation=None,
                       active_intents=['ADD_MEDICATION'], dialogue_act='CORRECT', qa_results=[])
            return self._response(self.bot._intake_progress(workflow, ctx, rows))

    def details(self, workflow_id, request_key=None):
        """Owner-only UI projection, never a client-supplied identity or selection."""
        with self.repo.intake_snapshot():
            turn = None
            if request_key:
                # A revision child may already have superseded the parent's handoff.
                source = self.bot.store.workflow(workflow_id)
                records = self.bot.store.turn_records(source, request_key)
                done = next((r['metadata']['turn_result'] for r in records if r['metadata'].get('turn_done')), None)
                turn = {'key': str(request_key), 'status': 'completed' if done else 'pending' if records else 'unknown',
                        'workflow_id': done['workflow_id'] if done else None,
                        'revision': done['revision'] if done else None,
                        'error_code': done.get('error_code') if done else None}
                if done:
                    workflow_id = UUID(done['workflow_id'])
            return self._details(workflow_id, turn)

    def _messages(self, workflow):
        return self.repo._all('''SELECT id,role,text_content,metadata,created_at FROM (
            SELECT id,role,text_content,metadata,created_at,sequence_no FROM msa.conversation_messages
            WHERE conversation_id=%s AND user_id=%s AND NOT metadata ? 'turn_done'
            AND NOT metadata ? 'snapshot_action' ORDER BY sequence_no DESC LIMIT 100
            ) m ORDER BY sequence_no''', (workflow['conversation_id'], self.repo.owner))

    def _details(self, workflow_id, turn):
        review = self.resume(workflow_id)
        workflow = self.bot.store.workflow(workflow_id)
        sources = {}
        for row in self.bot.store.entries(workflow):
            attempt = self.repo._owned('intake_extractions', row['source_extraction_id'])
            inp = self.repo._owned('intake_inputs', attempt['input_id'])
            sources[str(row['id'])] = {'input_source': inp['payload_or_locator'].get('input_source', 'TEXT'),
                                       'selected_product': manual_selection(self.repo, row)}
        messages = self._messages(workflow)
        for message in messages:
            source = (message['metadata'] or {}).get('input_source', 'TEXT')
            if source == 'MANUAL' or source.endswith('_REVIEW'):
                message['text_content'] = 'Đã lưu thông tin người dùng xem/sửa. Xem bản nháp hiện tại bên dưới.'
            message['input_source'] = source
            metadata = message.pop('metadata') or {}
            message['display_blocks'] = _stored_blocks(metadata)
        assessment = None
        if review.assessment_id:
            row = self.repo._owned('safety_assessments', review.assessment_id)
            findings = self.repo._all('SELECT id,finding_type,severity,source_severity,explanation,evidence FROM msa.safety_findings WHERE assessment_id=%s AND user_id=%s ORDER BY recorded_at,id',
                                     (row['id'], self.repo.owner))
            from patient_record.profile import PROFILE_CHANGED
            changed = self.repo._one(f'SELECT {PROFILE_CHANGED} AS changed FROM msa.safety_assessments a WHERE a.id=%s', (row['id'],))
            assessment = {'execution_status': row['execution_status'], 'check_results': row['check_results'],
                          'profile_changed': changed['changed'],
                          'findings': with_medicines(self.repo, findings)}
        pending = self.bot.store.pending(workflow)
        return {'review': review.model_dump(mode='json'), 'conversation_id': workflow['conversation_id'],
                'pending_turn': pending['metadata'].get('request_key') if pending else None, 'turn': turn,
                'pending_message': ({'text': pending['text_content'], 'revision': pending['metadata']['turn_revision']}
                                    if pending and pending['metadata'].get('turn_pending') else None),
                'messages': messages, 'entry_sources': sources, 'assessment': assessment}

    def handoff(self, workflow_id):
        return build_handoff(self.bot.store, self.bot.store.workflow(workflow_id))

    def identify(self, workflow_id, *, dataset_build):
        return identify_confirmed(self.repo, self.handoff(workflow_id), dataset_build=dataset_build)

    def prepare_safety_snapshot(self, workflow_id, *, dataset_build):
        """Explicit server call; never triggered by an LLM intent or candidate IDs."""
        matches = self.identify(workflow_id, dataset_build=dataset_build)
        return create_safety_snapshot(self.repo, matches, data_context=self.data_context)

    def assess_snapshot(self, workflow_id, snapshot_id, dataset, *, request_key):
        handoff = self.handoff(workflow_id)  # Owner/latest/version/confirmation guards.
        return assess_confirmed_snapshot(self.repo, handoff, snapshot_id, dataset, request_key=request_key)

    def answer_assessment(self, workflow_id, assessment_id, question):
        handoff = self.handoff(workflow_id)
        return self.qa.answer(Intent.CHECK_INTERACTION,
            assessment_query(self.repo, handoff, assessment_id, question))

    def _saved_action(self, workflow, request_key=None):
        query = """SELECT metadata FROM msa.conversation_messages
            WHERE conversation_id=%s AND user_id=%s AND role='ASSISTANT'
            AND metadata->>'workflow_id'=%s AND metadata ? 'application_response'"""
        params = (workflow['conversation_id'], self.repo.owner, str(workflow['id']))
        if request_key is not None:
            query += " AND metadata->>'action_request_key'=%s"
            params += (str(request_key),)
        rows = self.repo._all(query + ' ORDER BY sequence_no DESC LIMIT 1', params)
        return rows[0]['metadata'] if rows else None

    def _retain_response(self, workflow, response, **metadata):
        # Completed Core workflows are immutable. Retain results on the existing
        # conversation, rather than changing their terminal state or revision.
        response = ApplicationResponse.model_validate_json(response.model_dump_json())
        self.repo.append_message(workflow['conversation_id'], 'ASSISTANT', response.assistant_message,
            {'schema': 'message.v4', 'content_refs': [], 'workflow_id': str(workflow['id']),
             'application_response': response.model_dump(mode='json'), **metadata})
        return response

    def _identification_blockers(self, matches):
        blockers = []
        for match, result in matches:
            if result['identification_status'] == 'VERIFIED':
                continue  # Mapping applicability requires review, not a guessed transcription correction.
            raw = result['original_medication']
            candidates = result['candidates']
            field = 'name_raw'
            for source, target in [('strength', 'strength_raw'), ('dosage_form', 'dosage_form_raw')]:
                variants = {str(c.get('product', {}).get(source)) for c in candidates}
                if len(variants) > 1 and not raw.get(target):
                    field = target
                    break
            blockers.append({'field_key': field, 'target_id': str(match['entry_version_id']),
                'question': M.IDENTIFY_BLOCKER,
                'attempt': 1, 'blocker_key': f"identity:{match['entry_version_id']}:{field}"})
        return blockers

    def _action_configuration(self, action):
        return {'build': self.dataset_build, 'data_context': self.data_context,
                'coverage': deepcopy(self.dataset.coverage) if action == 'ASSESS' and self.dataset else None}

    def execute(self, request: WorkflowActionRequest, *, _decision=None, _chat_text=None, _lead=None):
        """Explicit owner request only; models cannot call this through tool output."""
        if request.explicit_request is not True:
            raise ValueError('Explicit medication identification or assessment request required')
        with self.bot.store.turn(request.workflow_id):
            workflow = self.bot._check(request.workflow_id, request.revision)
            handoff = self.handoff(request.workflow_id)
            configuration = self._action_configuration(request.action)
            retained = self._saved_action(workflow, request.request_key)
            if retained:
                if retained.get('action_kind') != request.action or retained.get('action_configuration') != configuration:
                    raise ValueError('Action request key reused for different dependencies')
                return ApplicationResponse.model_validate_json(json.dumps(retained['application_response']))
            # The action can commit independent warnings before its answer. Reuse
            # its durable input even if the process died before _retain_response.
            existing = self.repo._all("""SELECT metadata FROM msa.conversation_messages
                WHERE conversation_id=%s AND user_id=%s AND role='USER'
                AND metadata->>'action_request_key'=%s LIMIT 1""",
                (workflow['conversation_id'], self.repo.owner, str(request.request_key)))
            if existing:
                source = existing[0]['metadata']
                if (source.get('action_kind') != request.action or source.get('action_configuration') != configuration
                        or source.get('workflow_id') != str(workflow['id'])):
                    raise recovery_required()
            else:
                metadata = message_metadata()
                metadata.update(action_request_key=str(request.request_key), action_kind=request.action,
                                action_configuration=configuration, workflow_id=str(workflow['id']))
                if current_turn_request_key():
                    metadata.update(turn_pending=str(workflow['id']), turn_revision=workflow['revision'])
                self.repo.receive_turn(workflow['conversation_id'], _chat_text or request.action, metadata)
            response = self._response(Reply(text='', workflow_id=request.workflow_id,
                                           revision=workflow['revision'], state=workflow['state']))
            response.display_blocks = []
            matches, answers, snapshot_id, assessment_id, view = [], [], None, None, None
            if not self.dataset_build or (request.action == 'ASSESS' and self.dataset is None):
                answers.append(self.qa.composer.compose(request.action, RetrievalResult(
                    limitations=['UNAVAILABLE: a published Core build and, for assessment, an existing Module 3 dataset are required.'])))
            else:
                matches = self.identify(request.workflow_id, dataset_build=self.dataset_build)
                answers.append(self.qa.composer.compose('Nhận diện thuốc đã xác nhận', identification_result(matches)))
                if request.action == 'ASSESS':
                    if len(matches) < 2:
                        answers.append(self.qa.composer.compose('Đánh giá tương tác', RetrievalResult(
                            limitations=['At least two non-negated confirmed medications are required; no assessment was run.'])))
                    else:
                        previous = self.repo._one('SELECT * FROM msa.safety_assessments WHERE user_id=%s AND request_key=%s',
                                                 (self.repo.owner, request.request_key))
                        snapshot_id = previous['snapshot_id'] if previous else create_safety_snapshot(
                            self.repo, matches, data_context=self.data_context,
                            action=(workflow['id'], request.request_key))['id']
                        assessment, _ = assess_confirmed_snapshot(self.repo, handoff, snapshot_id, self.dataset,
                                                                 request_key=request.request_key)
                        assessment_id = assessment['id']
                        answers.append(self.answer_assessment(request.workflow_id, assessment_id, 'Kết quả đánh giá tương tác có nguồn là gì?'))
                        view = assessment_view.load(self.repo, handoff, assessment_id)
            response.identification_results = [{**result, 'core_match_id': str(match['id']),
                                                'core_match_status': match['match_status']} for match, result in matches]
            response.missing_blockers = self._identification_blockers(matches)
            response.qa_results = answers
            response.evidence_refs = [ref for answer in answers for ref in answer.evidence_refs]
            if _lead and (view is None or not view.warnings and check_answers.nothing_checked(view)):
                _lead = M.CHECK_SAVED_ONLY
            response.assistant_message = '\n'.join(filter(None, (_lead, _action_text(answers, matches, assessment_id, view))))
            if view is not None:
                chips = chips_block([M.CHIP_WHY if view.warnings else None, M.CHIP_NEXT])
                response.display_blocks = [chips] if self.bot.identity is not None else []
            response.assessment_id, response.snapshot_id = assessment_id, snapshot_id
            response.executed_action = 'ASSESS' if assessment_id else 'IDENTIFY' if matches else None
            response.dialogue_act = DialogueAct.REQUEST_ACTION
            response.next_action = ('REVISE_AND_RECONFIRM' if response.missing_blockers else 'SHOW_ASSESSMENT'
                                    if assessment_id else 'SHOW_IDENTIFICATION' if matches else 'UNAVAILABLE')
            if response.missing_blockers:
                response.assistant_message += '\n' + response.missing_blockers[0]['question']
            return self._retain_response(workflow, self._decorate(response, _decision), action_request_key=str(request.request_key),
                                         action_kind=request.action, action_configuration=configuration,
                                         **({'catalog_context': {'entries': list(view.names), 'names': list(view.names.values()),
                                                                 'source_medication_ids': []}} if view is not None else {}))

    def _names_another(self, workflow, medicines):
        known = {fold(r['medication_fields'].get('name_raw') or '') for r in self.bot.store.entries(workflow)}
        return any(m.name_raw and fold(m.name_raw) not in known for m in medicines)

    def _completed_turn(self, request, workflow, decision=None):
        normalized = fold(request.text.strip())
        action = explicit_backend_action(request.text)
        if action and request.request_key:
            action_key = uuid5(request.workflow_id, f'chat:{request.request_key}:{action}')
            if self.bot.store.received:
                return self.execute(WorkflowActionRequest(workflow_id=request.workflow_id, revision=request.revision,
                    request_key=action_key, action=action, explicit_request=True), _decision=decision, _chat_text=request.text)
        else:
            action_key = uuid4()
        retained = self._saved_action(workflow)
        previous = ApplicationResponse.model_validate_json(json.dumps(retained['application_response'])) if retained else None
        blockers = previous.missing_blockers if previous else []
        correction = re.match(r'(?:(?:vui long|toi muon|hay)\s+)?(?:sua|dinh chinh|thay lai)\b', normalized)
        direct = parse_correction(request.text)  # G8.2: "đổi hàm lượng thuốc 2 thành …" is a correction too.
        correction = correction or (direct is not None and direct.kind == EDIT)
        read_intents = detect(request.text, Understanding())
        if correction or (blockers and not action and read_intents == [Intent.UNKNOWN]):
            reply = self.bot.revise(workflow['id'], quiet=bool(correction), **self._changed_context(workflow))
            if blockers:
                revised = self.bot.store.workflow(reply.workflow_id)
                ctx = deepcopy(revised['context'])
                ctx['pending_questions'] = blockers[:1]
                revised = self.bot._transition(revised, 'CLARIFYING', ctx)
                reply = Reply(text=reply.text, workflow_id=reply.workflow_id, revision=revised['revision'], state=revised['state'])
            return self._decorate(self._response(self.bot.send(reply.workflow_id, request.text,
                                                               expected_revision=reply.revision)), decision)
        try:
            value = understand(self.bot.provider, request.text,
                               {'entries': [e.medication.model_dump() for e in self.handoff(workflow['id']).entries]})
        except InferenceError:
            value = None
        if action and value is not None and not value.ambiguous and not value.medications:
            intents = detect(request.text, value)
            expected = Intent.MEDICATION_QA if action == 'IDENTIFY' else Intent.CHECK_INTERACTION
            if expected in intents:
                return self.execute(WorkflowActionRequest(workflow_id=request.workflow_id, revision=request.revision,
                    request_key=action_key, action=action, explicit_request=True), _decision=decision, _chat_text=request.text)
        if value is not None and not action and '?' not in request.text and self.bot.identity is not None \
                and Intent.ADD_MEDICATION in detect(request.text, value) and self._names_another(workflow, value.medications):
            # A medicine that is not on the confirmed list was reported: never answered from the old list (G9.4).
            child = self.bot.revise(workflow['id'], quiet=True, **self._changed_context(workflow))
            return self._decorate(self._response(self.bot.send(child.workflow_id, request.text, expected_revision=child.revision)), decision)
        response = previous or self._response(Reply(text='', workflow_id=request.workflow_id,
                                                    revision=request.revision, state=workflow['state']))
        self.handoff(workflow['id'])
        self.repo.append_message(workflow['conversation_id'], 'USER', request.text,
                                 message_metadata() if current_turn_request_key() else None)
        if value is None or action:
            answer = self.qa.composer.compose(request.text, RetrievalResult(limitations=[
                'Request unclear or inference unavailable; use /identify or /assess for the exact confirmed list, or revise and reconfirm medication details.']))
        else:
            intents = detect(request.text, value)
            if Intent.CHECK_INTERACTION in intents and response.assessment_id:
                if value.medications:
                    answer = self.qa.composer.compose(request.text, RetrievalResult(limitations=[
                        'Use the exact confirmed list for retained safety results; different targets require revision and fresh confirmation.']))
                else:
                    answer = self.answer_assessment(workflow['id'], response.assessment_id, request.text)
            elif Intent.MEDICATION_QA in intents and response.identification_results and not value.medications:
                matches = [({'id': r['core_match_id'], 'match_status': r['core_match_status']}, r)
                           for r in response.identification_results]
                answer = self.qa.composer.compose(request.text, identification_result(matches))
            else:
                intent = next((i for i in intents if i in {Intent.APP_HELP, Intent.VIEW_MEDICATIONS}), Intent.MEDICATION_QA)
                answer = self.qa.answer(intent, RetrievalQuery(request.text, 'general'))
        response.assistant_message, response.qa_results = answer.text, [answer]
        response.evidence_refs, response.executed_action = answer.evidence_refs, None
        response.next_action, response.display_blocks = 'SHOW_ANSWER', []
        return self._retain_response(workflow, self._decorate(response, decision))
