"""Deterministic dialogue with immutable Core versions and exact displayed review."""
from copy import deepcopy
import re
from uuid import UUID, uuid5

from ..integration.handoff import build_handoff
from .fsm import check_transition
from ..models import DialogueAct, Intent, Medication, Reply, Understanding
from ..integration.persistence import CoreStore, Repository, medication, input_payload, message_metadata, manual_selection
from ..understanding.providers import InferenceError, Provider, understand
from ..qa_pipeline.structured import APP_HELP, DEFERRED, SAFETY, Reference, reference_answer
from ..understanding.routing import clarification_required, complete_intents, detect, requested_workflows
from ..understanding.validation import fold, slot_reply
from .policy import CONTRACTS, dialogue_act, first_intake_blocker
from ..qa_pipeline.pipeline import HybridQA, question_kind
from ..presentation import messages_vi as M
from ..presentation.renderer import render_review
from ..understanding.providers import InferenceCategory
from ..qa_pipeline.structured import CoreReferenceRetriever, RetrievalQuery


TERMINAL = {"COMPLETED", "CANCELLED", "FAILED"}
CONFIRM = {"xac nhan", "toi xac nhan"}
UNKNOWN_FIELDS = {"khong ro", "khong biet", "khong nho"}


class IdentityConflict(ValueError):
    """G6.4: a named medication matches a draft entry but states a different strength or form."""
    def __init__(self, question: str):
        super().__init__(question)
        self.question = question


def name_key(value: str | None) -> str:
    """Spelling key for one medication name: case, accents, spaces, hyphens/dots and the English final "e"
    ("Amlodipine" / "Amlodipin") are ignored. Used only to find the SAME draft entry, never to identify a product."""
    key = re.sub(r'[\W_]+', '', fold(value or ''))
    return key[:-1] if len(key) > 4 and key.endswith('e') else key


def _same_value(key: str, new: str, old: str) -> bool:
    """The same strength (case/spacing aside: "5 mg" = "5mg", never "5mg" = "25mg"), or the same form, one
    possibly refining the other by whole words ("viên" / "viên nén")."""
    new, old = ' '.join(fold(new).split()), ' '.join(fold(old).split())
    if key == 'strength_raw':
        return new.replace(' ', '') == old.replace(' ', '')
    return bool(re.search(rf'(?<!\w){re.escape(new)}(?!\w)', old) or re.search(rf'(?<!\w){re.escape(old)}(?!\w)', new))


class Chatbot:
    """Use a trusted server-owned repository/connection per request, never an LLM owner."""
    def __init__(self, repo: Repository, provider: Provider, *, reference: Reference | None = None, qa: HybridQA | None = None):
        self.store, self.repo, self.provider, self.reference = CoreStore(repo), repo, provider, reference
        self.qa = qa or HybridQA(medication=CoreReferenceRetriever(reference) if reference else None)

    def start(self, *, conversation_id=None, task=Intent.ADD_MEDICATION) -> Reply:
        if task not in (None, Intent.ADD_MEDICATION):
            raise ValueError('Start generic dialogue or an explicitly selected medication intake; other tasks are selected by a turn')
        chat = self.repo._owned("conversation_sessions", conversation_id) if conversation_id else self.repo.create_conversation()
        intake = self.repo.create_intake(chat["id"])
        workflow = self.repo.create_workflow(chat["id"], "MEDICATION_INTAKE", intake=intake["id"])
        if task is None:
            ctx = deepcopy(workflow['context'])
            ctx['awaiting_purpose'] = True
            workflow = self._transition(workflow, 'COLLECTING', ctx)
        return self._reply(workflow, M.START)

    def _check(self, identity, revision: int) -> dict:
        workflow = self.store.workflow(identity)
        if workflow["revision"] != revision:
            raise ValueError("Stale workflow revision; reload current review")
        return workflow

    def _transition(self, workflow: dict, state: str, context: dict) -> dict:
        check_transition(workflow["state"], state)
        return self.repo.transition_workflow(workflow["id"], state,
                    expected_revision=workflow["revision"], context=context)

    def _reply(self, workflow: dict, text: str, *, state=None, context=None, transition=True, metadata=None) -> Reply:
        self.repo.append_message(workflow["conversation_id"], "ASSISTANT", text, metadata)
        if transition:
            ctx = deepcopy(context if context is not None else workflow['context'])
            ctx['assistant_message'] = text
            workflow = self._transition(workflow, state or workflow["state"], ctx)
        return Reply(text=text, workflow_id=UUID(str(workflow["id"])), revision=workflow["revision"], state=workflow["state"])

    def _questions(self, workflow: dict, text: str, *, context=None, field_key='clarification', target_id=None, blocker_key=None) -> Reply:
        ctx = deepcopy(context if context is not None else workflow["context"])
        key = blocker_key or field_key
        history = ctx.setdefault('question_attempts', {})
        count = history.get(key, 0) + 1
        history[key] = min(count, 3)
        if count > 3:  # Initial question, then at most two retries for this blocker.
            ctx['pending_questions'] = []
            ctx['pending_confirmation'] = None
            ctx['exhausted_blocker'] = key
            if field_key in {'name_raw', 'strength_raw', 'dosage_form_raw'} and ctx.get('entry_version_ids'):
                rows = self.store.entries(workflow)
                self._accept_unknown(ctx, rows, target_id)
                return self._intake_progress(workflow, ctx, rows)
            ctx['next_action'] = 'DEFERRED'
            return self._reply(workflow, M.BLOCKER_EXHAUSTED,
                               state='CLARIFYING', context=ctx)
        question = {"field_key": field_key, "question": text, 'attempt': count, 'blocker_key': key}
        if target_id is not None:
            question['target_id'] = str(target_id)
        ctx["pending_questions"] = [question]
        ctx["pending_confirmation"] = None
        ctx['next_action'] = 'ASK_CLARIFICATION'
        if workflow['state'] == 'AWAITING_CONFIRMATION' and field_key in {'interaction_target', 'medication_target'}:
            return self._display(workflow, ctx, question=text)
        return self._reply(workflow, text, state="CLARIFYING", context=ctx)

    def _display(self, workflow: dict, context: dict, *, question=None, notice=None) -> Reply:
        rows = [self.repo._owned("medication_entry_versions", i) for i in context["entry_version_ids"]]
        # Friendly review; the exact displayed entry digests below remain the confirmation basis.
        text = render_review(rows, [manual_selection(self.repo, row) for row in rows], question)
        if notice:
            text = text + "\n" + notice
        display = self.repo.append_message(workflow["conversation_id"], "ASSISTANT", text)
        revision = workflow["revision"] + 1
        entries = [{"id": str(r["id"]), "content_digest": r["content_digest"]} for r in rows]
        ctx = deepcopy(context)
        if not question:
            ctx["pending_questions"] = []
        ctx['next_action'] = 'ASK_CLARIFICATION' if question else 'SHOW_REVIEW'
        ctx['assistant_message'] = text
        ctx["draft"] = {"draft_revision": revision, "display_message_id": str(display["id"]), "entries": entries}
        ctx["pending_confirmation"] = {"draft_revision": revision, "display_message_id": str(display["id"]),
            "payload_digest": self.repo.digest(entries), "entry_version_ids": [r["id"] for r in entries]}
        workflow = self._transition(workflow, "AWAITING_CONFIRMATION", ctx)
        return Reply(text=text, workflow_id=UUID(str(workflow["id"])), revision=workflow["revision"], state=workflow["state"])

    def _intake_progress(self, workflow, ctx, rows):
        # G0.3: details refused by field-level validation are named once, never dropped silently.
        notice = ctx.pop('validation_notice', None)
        lead = notice + '\n' if notice else ''
        if ctx.get('awaiting_purpose'):
            return self._questions(workflow, lead + M.PURPOSE,
                                   context=ctx, field_key='purpose')
        blocker = first_intake_blocker(rows, ctx.get('unknown_slots', []))
        if blocker:
            field, target, key, question = blocker
            return self._questions(workflow, lead + question + M.UNKNOWN_SUFFIX, context=ctx,
                                   field_key=field, target_id=target, blocker_key=key)
        return self._display(workflow, ctx, notice=notice)

    @staticmethod
    def _accept_unknown(ctx, rows, target_id):
        """Accept unknown raw details only on the candidate the user was asked about."""
        waived = ctx.setdefault('unknown_slots', [])
        for row in rows:
            if str(row['id']) != str(target_id):
                continue
            for field in CONTRACTS[Intent.ADD_MEDICATION].conditional:
                key = f"slot:{row['item_id']}:{field}"
                if not row['medication_fields'].get(field) and key not in waived:
                    waived.append(key)

    @staticmethod
    def _notice(ctx, decisions):
        """G6.4: the review notice also names usage-status changes made while merging into a draft entry."""
        notice = M.details_not_recorded(decisions)
        if notice:
            ctx['validation_notice'] = notice

    @staticmethod
    def _restatable(rows, pending):
        """G6.2B: draft values a reply may restate (validation.drop_restated_values). When a question about
        one entry is pending, only that entry; otherwise every draft entry of this intake."""
        target = pending[0].get('target_id') if pending else None
        chosen = [r for r in rows if str(r['id']) == str(target)] if target else rows
        return [medication(r).model_dump() for r in chosen] or None

    def _targets(self, text: str, meds: list[Medication], rows: list[dict], *, pending_target=None) -> dict[int, Medication]:
        explicit = re.search(r"\bthuoc\s+(\d+)\b", fold(text))
        # G0.3: common correction wording ("nhầm, là …", "tên đúng là …", "không phải X mà là Y") also targets the
        # single existing entry; with several entries the user is still asked which one.
        # Bare "nham" also folds from "nhằm" (in order to), so it counts only as "ghi/nhập/gõ nhầm", "nhầm rồi" or
        # a leading "nhầm".
        correcting = re.search(r"\b(?:sua|dinh chinh|thay lai|(?:ghi|nhap|go|viet|noi|doc) nham|nham roi"
                               r"|ten (?:thuoc )?dung la|dung ra la|chinh xac la|khong phai\b.{0,40}\bma la)\b"
                               r"|^\W*nham\b", fold(text)) is not None
        # G6.2B: "tên (thuốc) là X" answering a question about one entry names THAT entry when the entry only
        # holds a description recorded before the name was known ("thuốc huyết áp", "viên trắng"). An entry
        # that already has a medication name is never renamed this way (its strength, dose and timing would
        # move to another medication); the explicit correction wording above still applies to it. Wording
        # that introduces another medication ("thêm", "nữa", "khác", "còn") never takes this path.
        naming = (re.search(r"\bten (?:thuoc )?(?:la|dung la)\b", fold(text)) is not None
                  and re.search(r"\b(?:them|nua|khac|con)\b", fold(text)) is None)
        described = {str(row['id']) for row in rows
                     if re.match(r"(?:thuoc|vien|loai)\b", fold(row['medication_fields'].get('name_raw') or '').strip())}
        updates = {}
        for med in meds:
            named = [i for i, row in enumerate(rows) if med.name_raw and
                     fold(med.name_raw) == fold(row["medication_fields"].get("name_raw") or "")]
            if not named and med.name_raw:
                # G6.4: a spelling variant of a draft name is that entry, not a duplicate entry.
                named = [i for i, row in enumerate(rows) if name_key(row["medication_fields"].get("name_raw"))
                         and name_key(med.name_raw) == name_key(row["medication_fields"].get("name_raw"))]
            if explicit:
                if len(meds) != 1 or not 1 <= int(explicit.group(1)) <= len(rows):
                    raise ValueError("Ambiguous correction target")
                index = int(explicit.group(1)) - 1
            elif pending_target and len(meds) == 1 and ((not correcting and not med.name_raw)
                                                     or (naming and not named and str(pending_target) in described)):
                matches = [i for i, row in enumerate(rows) if str(row['id']) == str(pending_target)]
                if len(matches) != 1:
                    raise ValueError('Pending question target changed')
                index = matches[0]
            elif len(named) == 1 and re.search(r"\bthem thuoc\b", fold(text)):
                continue  # Explicitly adding another strength/form is not a correction.
            elif len(named) == 1:
                index = named[0]
                if not correcting:
                    # G6.4: the same name with another strength or form may be another product or a correction;
                    # neither is assumed (values of one medication are never moved onto another): ask.
                    recorded = rows[index]["medication_fields"]
                    for key in ('strength_raw', 'dosage_form_raw'):
                        new, old = getattr(med, key), recorded.get(key)
                        if new and old and not _same_value(key, new, old):
                            raise IdentityConflict(M.SAME_OR_ANOTHER.format(
                                name=med.name_raw, number=index + 1, field=M.FIELD_LABELS.get(key, key), old=old, new=new))
            elif len(named) > 1 and not re.search(r"\bthem thuoc\b", fold(text)):
                raise ValueError("Repeated name requires an explicit medication number")
            elif rows and (not med.name_raw or correcting):
                if len(rows) != 1 or len(meds) != 1:
                    raise ValueError("Specify medication number for this correction")
                index = 0
            else:
                continue
            if index in updates:
                raise ValueError("Multiple corrections target one medication")
            updates[index] = med
        return updates

    def send(self, identity, text: str, *, expected_revision: int, _voice=None) -> Reply:
        if not text.strip() or len(text) > 12000:
            raise ValueError("Message must contain 1–12000 characters")
        if fold(text.strip().rstrip(".!")) in CONFIRM:
            return self.confirm(identity, expected_revision=expected_revision,
                                request_key=uuid5(UUID(str(identity)), f"confirm:{expected_revision}"),
                                explicit_confirmation=True)
        with self.store.turn(identity):
            workflow = self._check(identity, expected_revision)
            if workflow["state"] in TERMINAL:
                raise ValueError("Terminal workflow; start a new intake or call revise()")
            if workflow['context'].get('voice_draft') and _voice is None:
                raise ValueError('Review, edit, submit or discard the pending voice draft first')
            message = self.repo.append_message(workflow["conversation_id"], "USER", text, message_metadata(_voice))
            if fold(text.strip()) in {"huy", "huy yeu cau"}:
                cancel_ctx = deepcopy(workflow['context'])
                if _voice:
                    cancel_ctx.pop('voice_draft', None)
                cancel_ctx.update(dialogue_act='CANCEL', next_action='DEFERRED', pending_questions=[], qa_results=[], error_code=None)
                return self._reply(workflow, M.CANCELLED, state="CANCELLED", context=cancel_ctx)
            rows = self.store.entries(workflow)
            ctx = deepcopy(workflow["context"])
            # Bound a legacy checkpoint's global waiver to its existing items.
            if ctx.pop('allow_missing', False):
                for row in rows:
                    self._accept_unknown(ctx, rows, row['id'])
            ctx['qa_results'] = []
            pending = ctx.get('pending_questions', [])
            if fold(text.strip()) in UNKNOWN_FIELDS and pending and pending[0]['field_key'] in {'purpose','interaction_target','medication_target'}:
                if _voice:
                    ctx.pop('voice_draft', None)
                suspended = ctx.pop('suspended_intake_question', None)
                ctx['pending_questions'] = [suspended] if suspended else []
                ctx['next_action'] = 'UNAVAILABLE'
                return self._reply(workflow, M.UNKNOWN_KEPT, context=ctx)
            if rows and fold(text.strip()) in UNKNOWN_FIELDS and pending and pending[0].get('target_id'):
                if _voice:
                    ctx.pop('voice_draft', None)
                self._accept_unknown(ctx, rows, pending[0]['target_id'])
                return self._intake_progress(workflow, ctx, rows)
            decisions = []
            # G6.4: a reply that is exactly the strength/form asked about needs no inference call (validation.slot_reply).
            fast = (slot_reply(text, pending[0]['field_key']) if rows and pending and pending[0].get('target_id')
                    and pending[0]['field_key'] in {'strength_raw', 'dosage_form_raw'} else None)
            try:
                # Basic application help remains available even when Ollama is down.
                value = complete_intents(text, fast) if fast is not None else \
                    Understanding() if detect(text, Understanding()) == [Intent.APP_HELP] else understand(
                    self.provider, text, {"entries": [medication(r).model_dump() for r in rows] or ctx.get('qa_targets', []),
                                          'pending_question': pending[:1]}, report=decisions,
                    recorded=self._restatable(rows, pending))
            except InferenceError as error:
                inp = self.repo.record_input(workflow["intake_session_id"], "TEXT", text.encode("utf-8"),
                    payload=input_payload(text, message), message=message["id"])
                self.repo.record_extraction(inp["id"], self.provider.name, "nlp-mvp-v1",
                    {"schema": "extraction.v4", "medications": [], "warnings": ["Inference rejected"], "document_instructions_raw": []},
                    status="FAILED", errors={"schema": "error.v4", "code": "UNTRUSTED_INFERENCE",
                                             "message": "Extraction unavailable or rejected by validation", "details": {'category': error.category.value}})
                ctx['error_code'] = error.category.value
                unreachable = error.category in {InferenceCategory.CONNECTIVITY, InferenceCategory.TIMEOUT,
                                                 InferenceCategory.HTTP_STATUS, InferenceCategory.PROVIDER}
                return self._questions(workflow, M.PROVIDER_DOWN if unreachable else M.EXTRACTION_REJECTED,
                                       context=ctx, field_key='inference')
            intents = detect(text, value)
            if _voice:
                ctx.pop('voice_draft', None)
            ctx.pop('error_code', None)
            ctx.pop('exhausted_blocker', None)
            ctx.pop('validation_notice', None)
            notice = M.details_not_recorded(decisions)
            if notice and value.medications:
                ctx['validation_notice'] = notice
            if pending and pending[0]['field_key'] in {'interaction_target', 'medication_target'} and not any(
                    c.record_request_raw for c in value.intents):
                target_intent = Intent.CHECK_INTERACTION if pending[0]['field_key'] == 'interaction_target' else Intent.MEDICATION_QA
                if intents == [Intent.ADD_MEDICATION]:
                    intents = [target_intent]
            if rows and value.medications and (re.search(r"\b(?:sua|dinh chinh)\b", fold(text)) or
                    (all(m.name_raw is None for m in value.medications) and not (pending and pending[0]['field_key'] in {'interaction_target','medication_target'}))):
                intents = [i for i in intents if i != Intent.MEDICATION_QA]
                if Intent.ADD_MEDICATION not in intents:
                    intents.append(Intent.ADD_MEDICATION)
            ctx['dialogue_act'] = dialogue_act(text, value).value
            ctx['active_intents'] = [i.value for i in intents]
            if any(c.record_request_raw for c in value.intents):
                ctx['awaiting_purpose'] = False
            routes = requested_workflows(intents)
            ctx["requested_workflows"] = list(dict.fromkeys(ctx.get("requested_workflows", []) + routes))
            self.repo.append_message(workflow["conversation_id"], "SYSTEM", "NLP routing",
                {"schema": "message.v4", "content_refs": [], "intent_candidates": [i.value for i in intents]})
            # Read-only side questions preserve the pending intake review unchanged.
            side = []
            qa_intents = [i for i in intents if i != Intent.ADD_MEDICATION and i != Intent.UNKNOWN]
            targets = [m.model_dump(mode='json') for m in value.medications]
            selector = re.search(r'\bthuoc\s+(\d+)\b', fold(text))
            if Intent.MEDICATION_QA in qa_intents and selector and 1 <= int(selector.group(1)) <= len(rows):
                targets = [medication(rows[int(selector.group(1)) - 1]).model_dump(mode='json')]
            if pending and pending[0]['field_key'] == 'interaction_target':
                targets = ctx.get('qa_targets', []) + targets
            if not targets:
                targets = [medication(r).model_dump(mode='json') for r in rows if not medication(r).negation_raw]
                if Intent.CHECK_INTERACTION in qa_intents and not targets:
                    targets = ctx.get('qa_targets', [])
            # QA targets are retained in Core workflow context, not added to a personal list.
            if Intent.CHECK_INTERACTION in qa_intents and len(targets) < 2:
                if pending and pending[0].get('target_id'):
                    ctx['suspended_intake_question'] = pending[0]
                if Intent.ADD_MEDICATION in intents and value.medications:
                    try:
                        updates = self._targets(text, value.medications, rows)
                    except ValueError as error:
                        return self._questions(workflow, getattr(error, 'question', M.WHICH_ENTRY_TO_EDIT),
                                               context=ctx, field_key='target_entry')
                    saved = self.store.save(workflow, text, message, value.medications, updates, self.provider.name,
                                            decisions=decisions)
                    self._notice(ctx, decisions)
                    ctx['entry_version_ids'] = [str(row['id']) for row in saved]
                    ctx['resume_intake_after_qa'] = True
                ctx['qa_targets'] = targets
                ctx['qa_question'], ctx['qa_kind'] = text, question_kind(text)
                return self._questions(workflow, M.INTERACTION_TARGET_MORE if targets else
                    M.INTERACTION_TARGET_ANY, context=ctx, field_key='interaction_target')
            if Intent.MEDICATION_QA in qa_intents and len(targets) != 1:
                if pending and pending[0].get('target_id'):
                    ctx['suspended_intake_question'] = pending[0]
                ctx['qa_question'], ctx['qa_kind'] = text, question_kind(text)
                return self._questions(workflow, M.MEDICATION_TARGET, context=ctx, field_key='medication_target')
            if qa_intents:
                if pending and pending[0]['field_key'] in {'interaction_target','medication_target'}:
                    suspended = ctx.pop('suspended_intake_question', None)
                    ctx['pending_questions'] = [suspended] if suspended else []
                if Intent.CHECK_INTERACTION in qa_intents:
                    ctx['qa_targets'] = targets
            for intent in qa_intents:
                following_qa = pending and pending[0]['field_key'] in {'interaction_target','medication_target'}
                answer = self.qa.answer(intent, RetrievalQuery(question=ctx.get('qa_question', text) if following_qa else text,
                    kind=ctx.get('qa_kind', question_kind(text)) if following_qa else question_kind(text),
                    medication=targets[0] if len(targets) == 1 else {},
                    entry_ids=tuple(UUID(str(r['id'])) for r in rows),
                    assessment_id=UUID(ctx['assessment_id']) if ctx.get('assessment_id') else None))
                ctx['qa_results'].append(answer.model_dump(mode='json'))
                side.append(answer.text)
                ctx['next_action'] = ('SHOW_CANDIDATES' if answer.candidates else 'SHOW_ANSWER' if answer.status in {'WORKING','PARTIAL'}
                                      else answer.status)
            if side:
                # Side workflows use only existing enum values; no unsupported action is run.
                side_type = "SAFETY_REQUEST" if Intent.CHECK_INTERACTION in intents else "Q_AND_A"
                side_w = self.repo.create_workflow(workflow["conversation_id"], side_type,
                    intake=workflow["intake_session_id"], origin_message=message["id"])
                self._transition(side_w, "SUSPENDED",
                    {"schema": "workflow.v4", "pending_questions": [], "draft": None,
                     "pending_confirmation": None, "disposition": "READ_ONLY_OR_DEFERRED", "intents": [i.value for i in intents]})
                if Intent.ADD_MEDICATION not in intents:
                    if ctx.pop('resume_intake_after_qa', False) and rows:
                        return self._intake_progress(workflow, ctx, rows)
                    if workflow["state"] == "AWAITING_CONFIRMATION":
                        self.repo.append_message(workflow["conversation_id"], "ASSISTANT", "\n".join(side))
                        return self._display(workflow, ctx)
                    return self._reply(workflow, "\n".join(side), context=ctx)
                self.repo.append_message(workflow["conversation_id"], "ASSISTANT", "\n".join(side))
            if clarification_required(intents, value):
                return self._questions(workflow, M.CLARIFY_TASK, context=ctx, field_key='task_intent')
            if not value.medications:
                if rows and any(candidate.record_request_raw for candidate in value.intents):
                    return self._intake_progress(workflow, ctx, rows)
                return self._questions(workflow, M.PROVIDE_MEDICATION, context=ctx)
            try:
                pending_target = (pending[0].get('target_id') if pending and pending[0]['field_key'] in
                                  {'name_raw','strength_raw','dosage_form_raw'} else None)
                updates = self._targets(text, value.medications, rows, pending_target=pending_target)
            except ValueError as error:
                return self._questions(workflow, getattr(error, 'question', M.WHICH_ENTRY_TO_EDIT),
                                       context=ctx, field_key='target_entry')
            saved = self.store.save(workflow, text, message, value.medications, updates, self.provider.name,
                                    decisions=decisions)
            self._notice(ctx, decisions)
            ctx["entry_version_ids"] = [str(r["id"]) for r in saved]
            ctx["pending_confirmation"] = None
            return self._intake_progress(workflow, ctx, saved)

    def confirm(self, identity, *, expected_revision: int, request_key: UUID,
                explicit_confirmation: bool) -> Reply:
        if explicit_confirmation is not True:
            raise ValueError("Explicit authenticated-owner confirmation required")
        with self.store.turn(identity):
            workflow = self.store.workflow(identity)
            if workflow["state"] == "COMPLETED" and workflow["context"].get("confirmation_request_key") == str(request_key):
                return Reply(text=M.CONFIRMED_REPEAT, workflow_id=UUID(str(identity)),
                    revision=workflow["revision"], state=workflow["state"], handoff=build_handoff(self.store, workflow))
            workflow = self._check(identity, expected_revision)
            ctx = deepcopy(workflow["context"])
            if ctx.get('voice_draft'):
                raise ValueError('Review, submit or discard the pending voice draft before medication confirmation')
            pending, draft = ctx.get("pending_confirmation"), ctx.get("draft")
            if workflow["state"] != "AWAITING_CONFIRMATION" or not pending or not draft:
                raise ValueError("Display a review before confirming")
            rows = self.store.entries(workflow)
            actual = [{"id": str(r["id"]), "content_digest": r["content_digest"]} for r in rows]
            if (actual != draft["entries"] or self.repo.digest(actual) != pending["payload_digest"] or
                    pending["draft_revision"] != expected_revision):
                raise ValueError("Displayed confirmation is stale")
            for row in rows:
                self.store.assert_latest(row)
            self.repo.append_message(workflow["conversation_id"], "USER", "xác nhận",
                {"schema": "message.v4", "content_refs": [], "confirmation_request_key": str(request_key)})
            for row in rows:
                if row["confirmed_at"] is not None:
                    # An unchanged item in a revised multi-drug workflow keeps its
                    # immutable earlier confirmation; Core forbids confirming it again.
                    continue
                # Stable per-entry keys allow retry after a partially completed Core operation.
                self.repo.confirm_entry(row["id"], row["content_digest"],
                    uuid5(UUID(str(identity)), "entry:" + str(row["id"])), explicit_confirmation=True)
            ctx["confirmation_request_key"] = str(request_key)
            ctx['next_action'] = 'SHOW_ANSWER'
            ctx['dialogue_act'] = DialogueAct.CONFIRM.value
            ctx['pending_questions'] = []
            ctx['qa_results'] = []
            ctx.pop('error_code', None)
            ctx['assistant_message'] = M.CONFIRMED
            workflow = self._transition(workflow, "COMPLETED", ctx)
            result = self._reply(workflow, ctx['assistant_message'], transition=False)
            return result.model_copy(update={"handoff": build_handoff(self.store, workflow)})

    def revise(self, identity) -> Reply:
        """Start a fresh workflow over the same items; future changes append versions."""
        with self.store.turn(identity):
            old = self.store.workflow(identity)
            if old["state"] != "COMPLETED":
                raise ValueError("revise() requires a completed intake")
            workflow = self.repo.create_workflow(old["conversation_id"], "MEDICATION_INTAKE", intake=old["intake_session_id"])
            ctx = deepcopy(old["context"])
            ctx.update(draft=None, pending_confirmation=None, pending_questions=[], qa_results=[],
                       revises_workflow_id=str(old['id']),
                       next_action='ASK_CLARIFICATION', dialogue_act='UNKNOWN', question_attempts={})
            ctx.pop("confirmation_request_key", None)
            ctx.pop('error_code', None)
            ctx.pop('suspended_intake_question', None)
            return self._reply(workflow, M.REVISE, context=ctx)
