"""Deterministic dialogue with immutable Core versions and exact displayed review."""
from copy import deepcopy
from functools import partial
from dataclasses import replace
import re
from uuid import UUID, uuid5

from ..integration.handoff import build_handoff
from .fsm import check_transition
from ..models import DialogueAct, Intent, Medication, Reply, Understanding
from ..integration.persistence import CoreStore, Repository, medication, input_payload, message_metadata, manual_selection
from ..understanding.providers import InferenceError, Provider, understand
from ..qa_pipeline.structured import APP_HELP, DEFERRED, SAFETY, Reference, reference_answer
from ..understanding.routing import clarification_required, complete_intents, detect, is_confirmation, requested_workflows
from ..understanding.brand_names import restore_brand_names
from ..understanding.medicine_names import class_phrase, is_class_name
from ..understanding.per_medication import is_written_again, merge_waiting, unread_names, validate_each
from ..understanding import check_talk
from ..understanding.corrections import ADVICE, SEVERAL_ENTRIES, parse_correction, parse_status
from ..understanding.validation import (EvidenceError, fold, negation_marker, slot_reply, states_current_use,
                                        validate_understanding)
from .policy import CONTRACTS, SLOT_QUESTIONS, dialogue_act, first_intake_blocker
from ..qa_pipeline.pipeline import HybridQA, question_kind
from ..presentation import messages_vi as M
from ..presentation.renderer import chips_block, render_review
from ..understanding.providers import InferenceCategory
from ..qa_pipeline.structured import CoreReferenceRetriever, RetrievalQuery


TERMINAL = {"COMPLETED", "CANCELLED", "FAILED"}
UNKNOWN_FIELDS = {"khong ro", "khong biet", "khong nho"}
# G8.6 B1: "bỏ qua" settles an unread medicine only while that is what is being asked (or its retry was not read).
# G8.8: with several waiting, only after the question that names the one to leave out.
SKIP_UNREAD = {fold(M.SKIP_UNREAD), "bo qua", "bo qua phan nay", "khong can ghi"}
# Lookup results under the name the user wrote; similar names are only suggestions.
OWN_NAME = frozenset({'EXACT', 'COMPATIBLE_FIELDS_REVIEW_ONLY', 'STRENGTH_VARIANT_REVIEW_ONLY'})
ASKING_UNREAD = {"unread_medication", "inference", "clarification", "target_entry"}


def _control(text):
    return fold(text.strip().rstrip(".! "))  # Transcripts end with a full stop ("Hủy yêu cầu.").


def _is_unknown(text):
    return _control(text) in UNKNOWN_FIELDS


class IdentityConflict(ValueError):
    """G6.4: a named medication matches a draft entry but states a different strength or form."""
    def __init__(self, question: str, conflict: Medication | None = None):
        self.conflict = conflict  # The stated medicine that disagrees with a recorded one.
        super().__init__(question)
        self.question = question


def name_key(value: str | None) -> str:
    """Spelling key for one medication name: case, accents, spaces, hyphens/dots and the English final "e"
    ("Amlodipine" / "Amlodipin") are ignored. Used only to find the SAME draft entry, never to identify a product."""
    key = re.sub(r'[\W_]+', '', fold(value or ''))
    return key[:-1] if len(key) > 4 and key.endswith('e') else key


def _numbered(value: str | None, strength: str | None = None):
    """(name without strength numbers, those numbers): "Domesim" and "DOMESIM 20 mg" share a base (G8.2)."""
    from module2_medications.text import brand_key, split_name_strength
    base, numbers = split_name_strength(brand_key(value or ''), strength)
    return name_key(base), numbers


def _same_numbered_entry(med: Medication, recorded: dict) -> bool:
    """G8.2: the entry's name differs from the stated one only by the entry's own strength number.

    A number or strength stated now must agree with the recorded one; otherwise it is another product."""
    new, numbers = _numbered(med.name_raw)
    old, own = _numbered(recorded.get('name_raw'))
    if not new or new != old or (numbers and own and numbers != own):
        return False
    return not med.strength_raw or not recorded.get('strength_raw') or \
        _same_value('strength_raw', med.strength_raw, recorded['strength_raw'])


def _same_value(key: str, new: str, old: str) -> bool:
    """The same strength (case/spacing aside: "5 mg" = "5mg", never "5mg" = "25mg"), or the same form, one
    possibly refining the other by whole words ("viên" / "viên nén")."""
    new, old = ' '.join(fold(new).split()), ' '.join(fold(old).split())
    if key == 'strength_raw':
        return new.replace(' ', '') == old.replace(' ', '')
    return bool(re.search(rf'(?<!\w){re.escape(new)}(?!\w)', old) or re.search(rf'(?<!\w){re.escape(old)}(?!\w)', new))


class Chatbot:
    """Use a trusted server-owned repository/connection per request, never an LLM owner."""
    def __init__(self, repo: Repository, provider: Provider, *, reference: Reference | None = None, qa: HybridQA | None = None,
                 catalog=None, identity=None):
        self.store, self.repo, self.provider, self.reference = CoreStore(repo), repo, provider, reference
        self.qa = qa or HybridQA(medication=CoreReferenceRetriever(reference) if reference else None)
        self.catalog = catalog  # Optional read-only name index (G8.2 brand spans only; never selects a product).
        # Module 2's own lookup of one entry's raw fields (G9.4), read-only. Given only when a check can really be run;
        # without it the dialogue never announces one.
        self.identity = identity

    def _known_brand(self, text: str) -> bool:
        from ..qa_pipeline.catalog import key
        return bool(self.catalog.index.by_name.get(key(text)))

    def _is_class(self, name) -> bool:
        """A class, purpose or look instead of a name. A registered product of that name stays a name."""
        return is_class_name(name) and not (self.catalog is not None and self._known_name(name))

    def _named_only(self, value, rows):
        """(extraction, vague words): medicines given only as "thuốc huyết áp" are taken out, to be asked about (B015).

        A message without any name belongs to a recorded medicine or, with a strength, to a label being copied."""
        kept, vague = [], []
        for med in value.medications:
            if self._is_class(med.name_raw):
                vague.append(med.name_raw)
            elif not (med.name_raw or med.strength_raw or rows):
                vague.append(class_phrase(med.evidence_text) or med.evidence_text)
            else:
                kept.append(med)
        return (value.model_copy(update={'medications': kept}) if vague else value), vague

    def _ask_stopped_and_used(self, workflow, ctx, told):
        """Which medicine is over and which is taken is said back by name and never guessed."""
        stopped, used = (', '.join(n.written for n in part) for part in told)
        return self._questions(workflow, M.STOPPED_AND_USED.format(stopped=stopped, used=used), context=ctx, field_key='inference',
                               chips=[M.CHIP_USING_ONLY.format(names=' và '.join(n.written for n in told[1]))])

    def _named_in(self, text):
        """Names written in the text, comparable: those of the catalogue and those it does not know."""
        if self.catalog is None:
            return ()
        try:
            known = tuple(self.catalog.mentions(text))
            return (*(m.key for m in known), *self.catalog.unknown_names(text, known))
        except Exception:  # Catalogue unavailable: the usual question is asked.
            return ()

    def _known_name(self, text: str) -> bool:
        try:
            return self._known_brand(text)
        except (OSError, ValueError, KeyError):
            return False

    def _as_written(self, value, text, decisions):
        if self.catalog is None or not value.medications:
            return value
        try:
            return restore_brand_names(value, text, self._known_brand, decisions)
        except (OSError, ValueError, KeyError):  # Catalog snapshot unavailable: keep the extracted names.
            return value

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

    def _reply(self, workflow: dict, text: str, *, state=None, context=None, transition=True, metadata=None, chips=()) -> Reply:
        self.repo.append_message(workflow["conversation_id"], "ASSISTANT", text, metadata or self._chips_metadata(chips))
        if transition:
            ctx = deepcopy(context if context is not None else workflow['context'])
            ctx['assistant_message'] = text
            self._set_chips(ctx, chips)
            workflow = self._transition(workflow, state or workflow["state"], ctx)
        return Reply(text=text, workflow_id=UUID(str(workflow["id"])), revision=workflow["revision"], state=workflow["state"])

    @staticmethod
    def _chips_metadata(chips):
        block = chips_block(chips)
        return {'schema': 'message.v4', 'content_refs': [], 'display_blocks': [block]} if block else None

    @staticmethod
    def _set_chips(ctx, chips):
        ctx.pop('reply_chips', None)
        if chips:
            ctx['reply_chips'] = list(chips)

    def _questions(self, workflow: dict, text: str, *, context=None, field_key='clarification', target_id=None, blocker_key=None, chips=()) -> Reply:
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
        if workflow['state'] == 'AWAITING_CONFIRMATION' and not ctx.get('unread_medications') and field_key in {
                'interaction_target', 'medication_target', 'correction_target', 'usage_status'}:
            return self._display(workflow, ctx, question=text)
        return self._reply(workflow, text, state="CLARIFYING", context=ctx, chips=chips)

    def _display(self, workflow: dict, context: dict, *, question=None, notice=None) -> Reply:
        rows = [self.repo._owned("medication_entry_versions", i) for i in context["entry_version_ids"]]
        if context.get('unread_medications'):  # G8.8: no path shows a confirmable list while a medicine is missing.
            return self._intake_progress(workflow, deepcopy(context), rows)
        # Friendly review; the exact displayed entry digests below remain the confirmation basis.
        ctx = deepcopy(context)
        lead, chips, notes, footer = ctx.pop('review_lead', None), [], None, None
        if ctx.get('check_requested'):
            # G9.4: one explicit "xác nhận" covers the list on screen and the check that was asked for.
            notes = [self._match_note(row, manual_selection(self.repo, row)) for row in rows]
            active = [row for row in rows if not row['medication_fields'].get('negation_raw')]
            if len(active) >= 2:
                footer = M.CHECK_AFTER_CONFIRM.format(name=active[-1]['medication_fields'].get('name_raw') or 'tên thuốc')
                chips = [] if question else [M.CHIP_CONFIRM_CHECK]
            else:
                footer = M.CHECK_NEEDS_ANOTHER + '\n' + M.REVIEW_FOOTER
        text = render_review(rows, [manual_selection(self.repo, row) for row in rows], question, notes=notes, footer=footer)
        text = '\n'.join(filter(None, (lead, text, notice)))
        display = self.repo.append_message(workflow["conversation_id"], "ASSISTANT", text, self._chips_metadata(chips))
        revision = workflow["revision"] + 1
        entries = [{"id": str(r["id"]), "content_digest": r["content_digest"]} for r in rows]
        self._set_chips(ctx, chips)
        if not question:
            ctx["pending_questions"] = []
        ctx['next_action'] = 'ASK_CLARIFICATION' if question else 'SHOW_REVIEW'
        ctx['assistant_message'] = text
        ctx["draft"] = {"draft_revision": revision, "display_message_id": str(display["id"]), "entries": entries}
        ctx["pending_confirmation"] = {"draft_revision": revision, "display_message_id": str(display["id"]),
            "payload_digest": self.repo.digest(entries), "entry_version_ids": [r["id"] for r in entries]}
        workflow = self._transition(workflow, "AWAITING_CONFIRMATION", ctx)
        return Reply(text=text, workflow_id=UUID(str(workflow["id"])), revision=workflow["revision"], state=workflow["state"])

    def keep_review(self, workflow, context):
        """Save context while the review already on screen stays valid.

        Nothing shown changes (same entries, digest and display message), so only the revision moves and the
        conversation does not repeat the review."""
        ctx, revision = deepcopy(context), workflow['revision'] + 1
        ctx['draft']['draft_revision'] = ctx['pending_confirmation']['draft_revision'] = revision
        return self._transition(workflow, 'AWAITING_CONFIRMATION', ctx)

    def _intake_progress(self, workflow, ctx, rows):
        # G0.3: details refused by field-level validation are named once, never dropped silently.
        notice = ctx.pop('validation_notice', None)
        lead = notice + '\n' if notice else ''
        if ctx.get('awaiting_purpose') and not ctx.get('unread_medications'):  # A vague medicine is asked about first (V05).
            told = ctx.pop('review_lead', None)
            return self._questions(workflow, lead + (told + '\n' if told else '') + M.PURPOSE, context=ctx, field_key='purpose',
                                   chips=['Lưu thông tin thuốc này', 'Kiểm tra tương tác'] if rows else ())
        # G8.8: a correction by chat or form may have made a recorded medicine the one that was waiting.
        self.settle_unread(ctx, [medication(r) for r in rows], [])
        if ctx.get('unread_medications'):
            # G8.6 B1: never confirmable while a medicine of the user's message is missing; asked until settled.
            text = ctx['unread_medications'][0]
            ctx.get('question_attempts', {}).pop('unread_medication', None)
            question = (M.UNREAD_UNKNOWN if not text else M.VAGUE_MEDICATION.format(lead=M.VAGUE_LEAD.format(names=', '.join(filter(None, (medication(r).name_raw for r in rows))) or 'các thuốc có tên') if rows else '', text=text)
                        if self._is_class(text) else M.UNREAD_MEDICATION.format(text=text) if rows else
                        M.UNREAD_NOTHING.format(texts=', '.join(f'"{t}"' for t in ctx['unread_medications'] if t), text=text))
            if ctx.get('review_lead'):
                question = ctx.pop('review_lead') + '\n' + question
            return self._questions(workflow, lead + question, context=ctx, field_key='unread_medication')
        if not rows and ctx.get('check_requested'):
            told, talked = ctx.pop('review_lead', None), (ctx.get('catalog_context') or {}).get('names') or []
            return self._questions(workflow, lead + '\n'.join(filter(None, (told, M.CHECK_WHICH_MEDICINES))), context=ctx, field_key='check_medicines',
                                   chips=[M.CHIP_USING.format(names=' và '.join(talked))] if 2 <= len(talked) <= 4 else ())
        if not rows:  # Every medicine of the first message was left out by the user.
            told = ctx.pop('review_lead', None)  # "Đã bỏ X khỏi danh sách" is said even when nothing is left.
            return self._questions(workflow, lead + (told + '\n' if told else '') + M.PROVIDE_MEDICATION, context=ctx)
        blocker, options = first_intake_blocker(rows, ctx.get('unknown_slots', [])), ()
        if ctx.get('check_requested') and self.identity is not None:
            blocker, options = self._check_blocker(ctx, rows)
        if blocker:
            field, target, key, question = blocker
            if ctx.get('review_lead'):  # "Bạn còn dùng X không?" is asked at once, not only with the review.
                lead += ctx.pop('review_lead') + '\n'
            return self._questions(workflow, lead + question + M.UNKNOWN_SUFFIX, context=ctx,
                                   field_key=field, target_id=target, blocker_key=key, chips=options)
        return self._display(workflow, ctx, notice=notice)

    # -- G9.4: only what the check needs is asked -------------------------------
    def _lookup(self, row, selection=None):
        """Module 2's own reading of the entry, or ``None``. It only tells what is still open; it stores nothing."""
        if self.identity is None or not row['medication_fields'].get('name_raw'):
            return None
        try:
            return self.identity(row['medication_fields'], selection)
        except (OSError, ValueError, KeyError):
            return None

    def _check_blocker(self, ctx, rows):
        """((field, entry, key, question), options) for the first detail that decides which product it is.

        A name that Module 2 identifies on its own needs no strength or form, and one the catalogue does not know gains
        nothing from them. What was matched is shown in the review, so the explicit confirmation covers it."""
        waived = ctx.get('unknown_slots', [])
        for number, row in enumerate(rows, 1):
            fields = row['medication_fields']
            if not fields.get('name_raw'):
                blocker = first_intake_blocker([row], waived)
                if blocker:
                    return (*blocker[:3], SLOT_QUESTIONS[blocker[0]].format(number=number)), ()
                continue
            if fields.get('negation_raw'):
                continue
            found = self._lookup(row, manual_selection(self.repo, row))
            if found is None:
                blocker = first_intake_blocker([row], waived)
                if blocker:
                    return (*blocker[:3], SLOT_QUESTIONS[blocker[0]].format(number=number)), ()
                continue
            candidates = [] if found['complete_identity'] else [c for c in found['candidates'] if c['match_kind'] in OWN_NAME]
            for field, source in (('strength_raw', 'strength'), ('dosage_form_raw', 'dosage_form')):
                key = f"slot:{row['item_id']}:{field}"
                options = list(dict.fromkeys(c['product'][source] for c in candidates if c['product'].get(source)))
                open_ = not fields.get(field) and len(options) > 1 or any(field in c['compatible_qualifiers'] for c in candidates)
                if open_ and key not in waived and (not fields.get(field) or f'{key}:asked' not in waived):
                    if fields.get(field):  # Written, but not as registered: asked once, then left as the user wrote it.
                        ctx.setdefault('unknown_slots', []).append(f'{key}:asked')
                    return (field, row['id'], key, SLOT_QUESTIONS[field].format(number=f"{number} ({fields['name_raw']})")), options[:6]
        return None, ()

    def _match_note(self, row, selection):
        """What the confirmation also covers: the product this entry will be checked as, or that it cannot be checked."""
        fields = row['medication_fields']
        if fields.get('negation_raw'):
            return ''  # Not part of the check: nothing about it is missing.
        found = None if selection else self._lookup(row)
        if found is None:
            return None
        label = lambda c: ', '.join(filter(None, (c['product']['brand_name'], c['product'].get('strength'), c['product'].get('dosage_form'))))
        if found['complete_identity']:
            missing = not fields.get('strength_raw') or not fields.get('dosage_form_raw')
            return M.REVIEW_MATCHED.format(product=label(found['candidates'][0])) if missing else None
        own = [c for c in found['candidates'] if c['match_kind'] in OWN_NAME]
        if own:
            return M.REVIEW_CLOSE.format(product=label(own[0])) if len(own) == 1 else \
                M.REVIEW_SEVERAL.format(products='; '.join(label(c) for c in own[:4]))
        if not found['candidates'] and (fields.get('strength_raw') or fields.get('dosage_form_raw')):
            # The name is registered, with another strength or form: a slip in either one, so both are shown.
            other = self._lookup({'medication_fields': {**fields, 'strength_raw': None, 'dosage_form_raw': None}})
            own = [c for c in (other or found)['candidates'] if c['match_kind'] in OWN_NAME]
            if own:
                return M.REVIEW_OTHER.format(products='; '.join(label(c) for c in own[:4]))
        names = list(dict.fromkeys(c['product']['brand_name'] for c in found['candidates']))[:3]
        return M.REVIEW_SIMILAR.format(names=', '.join(names)) if names else M.REVIEW_NOT_FOUND

    def read_turn(self, text, rows):
        """The turn as the check conversation reads it: recorded names first, then names of the catalogue."""
        try:
            mentions = tuple(self.catalog.mentions(text)) if self.catalog is not None else ()
        except Exception:  # Catalogue unavailable: only the recorded names are known.
            mentions = ()
        return check_talk.read(text, [r['medication_fields'].get('name_raw') for r in rows], mentions)

    @staticmethod
    def _still_open(turn, rows):
        """Names of the medicines on the list whose use the turn leaves open and that are not recorded as stopped."""
        same = lambda named, row: fold(named.name) in fold(row['medication_fields'].get('name_raw') or '')
        found = [next((r for i, r in enumerate(rows) if i == n.entry or n.entry is None and same(n, r)), None) for n in check_talk.left_open(turn)]
        return list(dict.fromkeys(r['medication_fields'].get('name_raw') for r in found if r and not r['medication_fields'].get('negation_raw')))

    def _check_talk(self, workflow, ctx, rows, turn, message, pending):
        """G9.4: a request for the check and complete changes of the list need no model. ``None`` for anything else.

        The list is only changed as stated, and always shown again for explicit confirmation."""
        text = turn.text
        new_list = check_talk.starts_new_list(text) and bool(ctx.get('reopened_list') or ctx.get('check_requested'))
        added_words = re.search(r'\b(?:con|them|nua|ca|bo sung|kem)\b', turn.words)
        replaces = bool(ctx.get('reopened_list') and turn.others and not added_words
                        and all(c.kind == check_talk.ADD for c in check_talk.changes(turn) or []))
        if new_list or replaces:
            # An earlier list was only a proposal: naming the medicines in use replaces it.
            rows[:] = [r for i, r in enumerate(rows) if i in turn.entries]
            ctx['entry_version_ids'] = [str(r['id']) for r in rows]
            workflow['context']['entry_version_ids'] = list(ctx['entry_version_ids'])  # What a save in this turn builds on.
            turn = self.read_turn(text, rows)
            ctx['reopened_list'] = False
            if new_list:
                ctx.update(pending_confirmation=None, pending_questions=[])
                return self._intake_progress(workflow, ctx, rows)
            ctx['review_lead'] = M.LIST_REPLACED
        if self.identity is not None:
            if check_talk.only_asks_check(turn) and not turn.others:
                self._checking(ctx)
                return self._intake_progress(workflow, ctx, rows)
            if check_talk.asks_check(turn) and not turn.named and (vague := check_talk.class_names(text)):
                self._checking(ctx)
                ctx['unread_medications'] = merge_waiting([*(ctx.get('unread_medications') or []), *vague])
                return self._intake_progress(workflow, ctx, rows)
            if check_talk.asks_check(turn) or check_talk.wants_check(turn) and (check_talk.states_use(turn) or (
                    pending and pending[0]['field_key'] in {'purpose', 'check_medicines'})):
                self._checking(ctx)
            if vague := check_talk.adds_unnamed(turn) or check_talk.only_unnamed(turn):
                ctx['unread_medications'] = merge_waiting([*(ctx.get('unread_medications') or []), *vague])
                return self._intake_progress(workflow, ctx, rows)
        if rows and check_talk.only_left(turn) and turn.entries and (rest := [r['medication_fields'].get('name_raw') for i, r in enumerate(rows)
                if i not in {n.entry for n in turn.named} and not r['medication_fields'].get('negation_raw')]):
            ctx['review_lead'] = M.STILL_TAKING.format(names=', '.join(filter(None, rest)), first=rest[0])
            return self._intake_progress(workflow, ctx, rows)
        found = check_talk.changes(turn) if rows else None
        if not found and rows and turn.entries and check_talk.names_another(turn):
            # G9.5.1: "Không phải X, là Y 5mg" with a Y the catalogue does not know: the name is as clear as a known one.
            wider = check_talk.read(text, [r['medication_fields'].get('name_raw') for r in rows], [check_talk.mention(n) for n in self._named_in(text)])
            if [c.kind for c in check_talk.changes(wider) or ()] == [check_talk.REMOVE, check_talk.ADD]:
                turn, found = wider, check_talk.changes(wider)
        if not found and len(rows) == 1 and not turn.named and (strength := check_talk.strength_slip(text)):
            only = check_talk.read(rows[0]['medication_fields'].get('name_raw') or '', [rows[0]['medication_fields'].get('name_raw')])
            found = [check_talk.Change(check_talk.STRENGTH_IS, only.named[0], strength=strength, written=text)] if len(only.named) == 1 else None
        if not found and rows and (which := check_talk.removes_pointed(text, len(rows))) is not None:
            if which < 0:
                ctx['review_lead'] = M.WHICH_TO_REMOVE.format(names=', '.join(r['medication_fields'].get('name_raw') or '?' for r in rows), first=rows[0]['medication_fields'].get('name_raw') or '1')
                return self._intake_progress(workflow, ctx, rows)
            named = check_talk.read(rows[which]['medication_fields'].get('name_raw') or '', [r['medication_fields'].get('name_raw') for r in rows]).named
            found = [check_talk.Change(check_talk.REMOVE, replace(named[0], entry=which), written=text)] if named else None
        if not found:
            if self.identity is not None and rows and check_talk.only_maybe_stopped(turn) and (open_ := self._still_open(turn, rows)):
                ctx['review_lead'] = M.STILL_TAKING.format(names=', '.join(open_), first=open_[0])
                return self._intake_progress(workflow, ctx, rows)
            return None
        adds = [c for c in found if c.kind == check_talk.ADD]
        if any(c.named.entry is not None for c in adds):
            return None  # Naming a recorded medicine again may be a correction: the existing rules ask.
        removed = [c.named.entry for c in found if c.kind == check_talk.REMOVE]
        meds, updates = [], {}
        for change in found:
            if change.kind == check_talk.REMOVE:
                continue
            med = (Medication(negation_raw=negation_marker(text), evidence_text=text) if change.kind == check_talk.STOP else
                   Medication(strength_raw=change.strength, evidence_text=text) if change.kind == check_talk.STRENGTH_IS else
                   Medication(name_raw=change.named.name, strength_raw=change.named.strength, dosage_form_raw=change.named.form,
                              evidence_text=change.written))
            meds.append(med)
            if change.kind != check_talk.ADD:
                updates[change.named.entry] = med
        if adds and len(adds) < len(found) and any(c.kind == check_talk.STOP for c in found) and len(turn.named) != len(found):
            return None
        try:
            for med in meds:
                # Each clause was read on its own: "tôi ngừng A, giờ uống B" says nothing negative about B.
                validate_understanding(Understanding(medications=[med]), med.evidence_text, [])
        except EvidenceError:
            return None
        for key in ('error_code', 'exhausted_blocker', 'validation_notice'):
            ctx.pop(key, None)
        decisions, saved = [], rows
        if meds:
            saved = self.store.save(workflow, text, message, meds, updates, 'deterministic-turn', decisions=decisions)
            self._notice(ctx, decisions)
        for index in updates:
            self._name_notice(ctx, index, rows, saved)
        if removed:
            names = ', '.join(rows[i]['medication_fields'].get('name_raw') or f'thuốc số {i + 1}' for i in removed)
            note = M.LIST_REMOVED.format(names=names) + (M.LIST_REMOVED_SAVED if any(rows[i]['confirmed_at'] for i in removed) else '')
            ctx['review_lead'] = '\n'.join(filter(None, (ctx.get('review_lead'), note)))
            saved = [r for i, r in enumerate(saved) if i not in removed]
        self.settle_unread(ctx, [m for m in meds if m.name_raw], pending, text)
        ctx.update(entry_version_ids=[str(r['id']) for r in saved], pending_confirmation=None, pending_questions=[], awaiting_purpose=False,
                   reopened_list=False, active_intents=[Intent.ADD_MEDICATION.value],
                   dialogue_act=(DialogueAct.PROVIDE_INFO if len(adds) == len(found) else DialogueAct.CORRECT).value)
        return self._intake_progress(workflow, ctx, saved)

    @staticmethod
    def _recorded_so(med, row):
        """The medicine as named says nothing that the recorded entry does not say already."""
        known = row['medication_fields']
        return not known.get('negation_raw') and not known.get('uncertain_fields') and all(
            getattr(med, key) is None or fold(getattr(med, key)).split() == fold(known.get(key) or '').split() for key in ('strength_raw', 'dosage_form_raw'))

    @staticmethod
    def _checking(ctx):
        ctx.update(check_requested=True, awaiting_purpose=False, dialogue_act=DialogueAct.REQUEST_ACTION.value,
                   active_intents=[Intent.CHECK_INTERACTION.value])

    def ask_for_check(self, identity, text, *, expected_revision, lead, _voice=None):
        """A question about a result that does not (or no longer) exist: say so, and continue to the confirmation."""
        with self.store.turn(identity):
            workflow = self._check(identity, expected_revision)
            self.store.user_message(workflow, text, _voice)
            ctx, rows = deepcopy(workflow['context']), self.store.entries(workflow)
            if _voice:
                ctx.pop('voice_draft', None)
            self._checking(ctx)
            ctx['qa_results'] = []
            if lead:
                ctx['review_lead'] = lead
            pending = ctx.get('pending_questions') or []
            if pending and pending[0]['field_key'] not in {'strength_raw', 'dosage_form_raw', 'name_raw'}:
                ctx['pending_questions'] = []
            if pending and not ctx.get('unread_medications') and pending[0].get('blocker_key'):
                ctx.get('question_attempts', {}).pop(pending[0]['blocker_key'], None)  # Asked again, not refused again.
            return self._intake_progress(workflow, ctx, rows)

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

    def _unread(self, ctx, decisions, pending, text, meds, rows, added):
        """G8.6 B1: medicines of this message that could not be read join the list to settle before confirmation.

        G8.8: a medicine that was added settles only the waiting one it is (settle_unread); adding any other
        medicine, or changing a recorded one, leaves the list as it is."""
        if added:
            self.settle_unread(ctx, meds, pending, text)
        waiting = list(ctx.get('unread_medications') or [])
        waiting += [d['target'] for d in decisions if d.get('action') == 'unread']
        if self.catalog is not None:
            try:
                waiting += unread_names(text, meds, [r['medication_fields'] for r in rows], self._known_brand)
            except (OSError, ValueError, KeyError):
                pass  # Catalog snapshot unavailable: only the model's own output can be checked.
        ctx.pop('unread_medications', None)
        if waiting:
            ctx['unread_medications'] = merge_waiting(waiting)

    @staticmethod
    def settle_unread(ctx, meds, pending, text=''):
        """G8.8: take the medicines just recorded off the waiting list, and nothing else."""
        waiting = list(ctx.get('unread_medications') or [])
        asked = waiting[0] if waiting and pending and pending[0]['field_key'] in ASKING_UNREAD else None
        left = [w for w in waiting if not any(is_written_again(w, m, answering=w is asked) for m in meds)
                # "Thuốc huyết áp" is settled by the name given when it was asked for, whatever that name is,
                # but "còn một thuốc khác tên là ..." names another medicine and leaves the question open.
                and not (w is asked and is_class_name(w) and any(m.name_raw for m in meds)
                         and (fold(w) in fold(text) or not re.search(r'\b(?:them|nua|khac|con)\b', fold(text))))]
        ctx.pop('unread_medications', None)
        if left:
            ctx['unread_medications'] = left

    def _unread_beside_question(self, ctx, error, meds, rows):
        """G8.8: a question about one medicine stops the whole message, so its new medicines wait too.

        So does the medicine that conflicts with a recorded one (another strength or form), until it is recorded
        as a correction or as another medicine, or left out: answering something else must not drop it."""
        recorded = {name_key(r['medication_fields'].get('name_raw')) for r in rows}
        new = [' '.join(filter(None, (m.name_raw, m.strength_raw, m.dosage_form_raw))) for m in meds
               if m.name_raw and name_key(m.name_raw) not in recorded
               and not any(_same_numbered_entry(m, r['medication_fields']) for r in rows)]
        if len(meds) == 1:
            new = []  # A single new medicine is what the question is about.
        if getattr(error, 'conflict', None) is not None:
            new.insert(0, ' '.join(filter(None, (error.conflict.name_raw, error.conflict.strength_raw, error.conflict.dosage_form_raw))))
        if new:
            ctx['unread_medications'] = merge_waiting([*(ctx.get('unread_medications') or []), *new])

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
            if not named and med.name_raw and not re.search(r"\bthem\b", fold(text)):
                # G8.2: "Domesim" is the recorded "DOMESIM 20 mg"; two such entries are asked, never guessed.
                named = [i for i, row in enumerate(rows) if _same_numbered_entry(med, row["medication_fields"])]
                if len(named) > 1:
                    raise IdentityConflict(self._which_status(rows, named) if med.negation_raw or states_current_use(med)
                                           else M.WHICH_ENTRY_TO_EDIT)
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
                                name=med.name_raw, number=index + 1, field=M.FIELD_LABELS.get(key, key), old=old, new=new),
                                conflict=None if med.negation_raw else med)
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

    @staticmethod
    def _name_notice(ctx, index, rows, saved):
        """G8.2: after a strength change, say when the recorded name still carries the old number."""
        from module2_medications.text import strength_numbers
        old, new = (r[index]['medication_fields'] for r in (rows, saved))
        if not old.get('strength_raw') or old['strength_raw'] == new.get('strength_raw'):
            return
        numbers = _numbered(new.get('name_raw'), old['strength_raw'])[1]
        if numbers and not numbers & strength_numbers(new['strength_raw']):
            note = M.NAME_HAS_OTHER_STRENGTH.format(number=index + 1, name=new['name_raw'], strength=new['strength_raw'])
            ctx['validation_notice'] = ' '.join(filter(None, (ctx.get('validation_notice'), note)))

    @staticmethod
    def _which_status(rows, indexes=None):
        return M.WHICH_ENTRY_STATUS.format(options='; '.join(
            f'{i + 1}. {row["medication_fields"].get("name_raw") or M.REVIEW_UNKNOWN}' for i, row in enumerate(rows)
            if indexes is None or i in indexes))

    def _status_question(self, workflow, ctx, rows, decisions):
        """G8.2: a later message that leaves a RECORDED medication's status unclear is asked once, before review.

        In particular a medication recorded as stopped stays excluded from interaction checks until the user
        states the status; the review alone would still show the earlier status."""
        flagged = [d['medication'] for d in decisions if d.get('action') == 'status_unclear']
        if not flagged or ctx.get('awaiting_purpose'):
            return None
        row = rows[flagged[0]]
        notice = ctx.pop('validation_notice', None)
        question = M.STATUS_CLARIFY.format(number=flagged[0] + 1, name=row['medication_fields'].get('name_raw') or M.REVIEW_UNKNOWN)
        return self._questions(workflow, (notice + '\n' if notice else '') + question, context=ctx, field_key='usage_status',
                               target_id=row['id'], blocker_key=f"usage_status:{row['id']}")

    def _unchanged(self, workflow, ctx, rows, question):
        """G8.2: a correction or status that was not applied never blocks the intake. A complete list is shown again and can
        be confirmed as it is; otherwise the detail that was still missing is asked again."""
        if ctx.get('awaiting_purpose') or ctx.get('unread_medications') or \
                first_intake_blocker(rows, ctx.get('unknown_slots', [])):
            ctx['validation_notice'] = question
            return self._intake_progress(workflow, ctx, rows)
        ctx['entry_version_ids'] = [str(r['id']) for r in rows]
        ctx['pending_questions'] = [{'field_key': 'correction_target', 'question': question, 'attempt': 1,
                                     'blocker_key': 'correction_target'}]
        return self._display(workflow, ctx, question=question)

    def _stated_directly(self, workflow, ctx, rows, text, message, pending):
        """G8.2: a complete correction or bare usage status is applied without an inference call.

        Returns None when the message is anything else. Nothing is edited unless exactly one entry and one valid
        value (or status) are stated; the result is always shown again for explicit confirmation."""
        waiting = pending[0]['field_key'] if pending else None
        correction = parse_correction(text)
        status = None if correction or not rows or waiting in {'purpose', 'interaction_target', 'medication_target'} \
            else parse_status(text)
        if correction is None and status is None:
            return None
        index, question, field, target = None, None, 'correction_target', None
        stated = correction or status
        if correction and not rows:
            question, field = M.NOTHING_TO_EDIT, 'clarification'
        elif stated.entry is not None:
            index = len(rows) - 1 if stated.entry == -1 else stated.entry - 1
            if not 0 <= index < len(rows):
                index, question = None, M.EDIT_NO_SUCH_ENTRY.format(count=len(rows), number=stated.entry)
        elif correction and correction.name:
            wanted = Medication(name_raw=correction.name, evidence_text=correction.name)
            named = [i for i, row in enumerate(rows)
                     if name_key(correction.name) == name_key(row['medication_fields'].get('name_raw'))] or \
                    [i for i, row in enumerate(rows) if _same_numbered_entry(wanted, row['medication_fields'])]
            index, question = (named[0], None) if len(named) == 1 else (None, M.EDIT_NAME_NOT_FOUND)
        elif status and waiting == 'usage_status':
            index = next((i for i, row in enumerate(rows) if str(row['id']) == str(pending[0].get('target_id'))), None)
        elif len(rows) == 1:
            index = 0
        if index is None and question is None:
            question = M.WHICH_ENTRY_TO_EDIT if correction else self._which_status(rows)
        if correction and index is not None:
            recorded = rows[index]['medication_fields']
            name, old = recorded.get('name_raw') or M.REVIEW_UNKNOWN, recorded.get('strength_raw')
            if correction.problem == SEVERAL_ENTRIES:
                question = M.EDIT_ONE_AT_A_TIME
            elif correction.kind == ADVICE:
                value = correction.strength or correction.form
                question = M.EDIT_OR_ADVICE.format(
                    example=f'sửa thuốc {index + 1} thành {value}' if value else 'sửa thuốc 1 thành 250mg')
            elif correction.problem:
                key = 'dosage_form_raw' if re.search(r'\bdang\b', fold(text)) else 'strength_raw'
                label = M.FIELD_LABELS[key]
                question = M.EDIT_ASK_VALUE.format(problem=M.EDIT_PROBLEMS[correction.problem], number=index + 1, name=name,
                                                   field=label[0].upper() + label[1:])
                field, target = key, rows[index]['id']  # The next bare value ("10mg") goes to this entry.
            elif correction.previous and old and correction.strength and \
                    not _same_value('strength_raw', correction.previous, fold(old)):
                question = M.EDIT_PREVIOUS_DIFFERS.format(number=index + 1, name=name, old=old, given=correction.previous,
                                                          new=correction.strength)
        elif correction and correction.problem == SEVERAL_ENTRIES:
            question = M.EDIT_ONE_AT_A_TIME
        med = decisions = None
        if question is None:
            med = Medication(strength_raw=correction.strength, dosage_form_raw=correction.form, evidence_text=text) \
                if correction else Medication(negation_raw=negation_marker(text) if status.stopped else None, evidence_text=text)
            decisions = []
            try:
                value = validate_understanding(Understanding(medications=[med]), text, decisions)
            except EvidenceError:
                return None  # Not readable by the shared rules: inference and its checks decide, as before.
            if not value.medications and status:
                value = Understanding(medications=[med])  # Current use has no field of its own; save() reads it.
            [med] = value.medications or [None]
            if med is None or (correction and (med.strength_raw, med.dosage_form_raw) != (correction.strength, correction.form)):
                return None
        ctx.pop('voice_draft', None)
        for key in ('error_code', 'exhausted_blocker', 'validation_notice'):
            ctx.pop(key, None)
        ctx['dialogue_act'], ctx['active_intents'] = DialogueAct.CORRECT.value, [Intent.ADD_MEDICATION.value]
        if question is not None and rows and field == 'correction_target':
            return self._unchanged(workflow, ctx, rows, question)
        if question is not None:
            return self._questions(workflow, question, context=ctx, field_key=field, target_id=target,
                                   blocker_key=f'{field}:{target}' if target else None)
        saved = self.store.save(workflow, text, message, [med], {index: med}, 'deterministic-turn', decisions=decisions)
        self._notice(ctx, decisions)
        self._name_notice(ctx, index, rows, saved)
        ctx.get('question_attempts', {}).pop(f"usage_status:{rows[index]['id']}", None)
        ctx.update(entry_version_ids=[str(r['id']) for r in saved], pending_confirmation=None, pending_questions=[])
        return self._intake_progress(workflow, ctx, saved)

    def send(self, identity, text: str, *, expected_revision: int, _voice=None) -> Reply:
        if not text.strip() or len(text) > 12000:
            raise ValueError("Message must contain 1–12000 characters")
        if is_confirmation(text) or is_confirmation(text, pending=True) and self.waits_for_confirmation(self.store.workflow(identity), _voice=_voice):
            return self.confirm(identity, expected_revision=expected_revision,
                                request_key=uuid5(UUID(str(identity)), f"confirm:{expected_revision}"),
                                explicit_confirmation=True, _voice=_voice)
        with self.store.turn(identity):
            workflow = self._check(identity, expected_revision)
            if workflow["state"] in TERMINAL:
                raise ValueError("Terminal workflow; start a new intake or call revise()")
            if workflow['context'].get('voice_draft') and _voice is None:
                raise ValueError('Review, edit, submit or discard the pending voice draft first')
            message = self.store.user_message(workflow, text, _voice)
            if _control(text) in {"huy", "huy yeu cau"}:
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
            if _is_unknown(text) and pending and pending[0]['field_key'] in {'purpose','interaction_target','medication_target','check_medicines'}:
                if _voice:
                    ctx.pop('voice_draft', None)
                suspended = ctx.pop('suspended_intake_question', None)
                ctx['pending_questions'] = [suspended] if suspended else []
                ctx['next_action'] = 'UNAVAILABLE'
                return self._reply(workflow, M.UNKNOWN_KEPT, context=ctx)
            if ctx.get('unread_medications') and pending and pending[0]['field_key'] in ASKING_UNREAD and (
                    _control(text) in SKIP_UNREAD or _is_unknown(text)):
                if _voice:
                    ctx.pop('voice_draft', None)
                named = pending[0]['field_key'] == 'unread_medication' or len(ctx['unread_medications']) == 1
                if named and not _is_unknown(text):  # "Không rõ" is no permission to leave a medicine out: asked again.
                    ctx['unread_medications'] = ctx['unread_medications'][1:]
                return self._intake_progress(workflow, ctx, rows)
            if rows and _is_unknown(text) and pending and pending[0].get('target_id'):
                if _voice:
                    ctx.pop('voice_draft', None)
                if pending[0]['field_key'] == 'usage_status':  # Stays flagged as unclear; no other field is waived.
                    return self._intake_progress(workflow, ctx, rows)
                self._accept_unknown(ctx, rows, pending[0]['target_id'])
                return self._intake_progress(workflow, ctx, rows)
            if rows and _is_unknown(text) and pending and pending[0]['field_key'] == 'correction_target':
                if _voice:
                    ctx.pop('voice_draft', None)
                return self._intake_progress(workflow, ctx, rows)  # Nothing to correct after all: back to the review.
            stated = self._stated_directly(workflow, ctx, rows, text, message, pending)
            if stated is not None:
                return stated
            turn = self.read_turn(text, rows)
            if _voice:
                ctx.pop('voice_draft', None)
            talked = self._check_talk(workflow, ctx, rows, turn, message, pending)
            if talked is not None:
                return talked
            turn = self.read_turn(text, rows)  # The list may have been replaced: its numbers are the current ones.
            if _voice:
                ctx['voice_draft'] = workflow['context'].get('voice_draft')
            decisions = []
            # G6.4: a reply that is exactly the strength/form asked about needs no inference call (validation.slot_reply).
            fast = (slot_reply(text, pending[0]['field_key']) if rows and pending and pending[0].get('target_id')
                    and pending[0]['field_key'] in {'strength_raw', 'dosage_form_raw'} else None)
            # G9.4: a message that only lists known names, with strengths and forms, is read without the model.
            listed = check_talk.medicines(turn) if fast is None and self.catalog is not None else None
            if listed and rows and not ctx.get('unread_medications') and not re.search(r'\b(?:them|nua|moi|hai|2)\b', turn.words):
                # A recorded medicine named again without anything new stays as it is: no needless new version.
                new = [m for n, m in zip(turn.named, listed.medications) if n.entry is None or not self._recorded_so(m, rows[n.entry])]
                if not new:
                    return self._intake_progress(workflow, ctx, rows)
                listed = listed.model_copy(update={'medications': new})
            fast, extractor = fast or listed, 'deterministic-turn' if listed else self.provider.name
            # G9.5.1: "X tôi ngưng lâu rồi, giờ chỉ dùng Y": only the clause about Y is read, so the two are never mixed up. The list still waits for "Xác nhận".
            told = check_talk.stopped_and_used(text, self._named_in(text)) if fast is None and not rows else None
            clause = check_talk.still_used(text, told) if told else None
            if clause and (alone := check_talk.medicines(check_talk.read(clause, (), [check_talk.mention(n.name) for n in told[1]]))):
                fast, extractor = alone, 'deterministic-turn'
            try:
                # Basic application help remains available even when Ollama is down.
                value = complete_intents(text, fast) if fast is not None else \
                    Understanding() if detect(text, Understanding()) == [Intent.APP_HELP] else understand(
                    self.provider, clause or text, {"entries": [medication(r).model_dump() for r in rows] or ctx.get('qa_targets', []),
                                          'pending_question': pending[:1]}, report=decisions,
                    recorded=self._restatable(rows, pending),
                    each=partial(validate_each, known=self._known_name if self.catalog is not None else None))
                if any(d.get('action') == 'unread' for d in decisions) and Intent.ADD_MEDICATION not in detect(text, value):
                    # A question about medicines needs all of them: one left out would change the answer.
                    raise InferenceError(category=InferenceCategory.EVIDENCE)
            except InferenceError as error:
                inp = self.repo.record_input(workflow["intake_session_id"], "TEXT", text.encode("utf-8"),
                    payload=input_payload(text, message), message=message["id"])
                self.repo.record_extraction(inp["id"], self.provider.name, "nlp-mvp-v1",
                    {"schema": "extraction.v4", "medications": [], "warnings": ["Inference rejected"], "document_instructions_raw": []},
                    status="FAILED", errors={"schema": "error.v4", "code": "UNTRUSTED_INFERENCE",
                                             "message": "Extraction unavailable or rejected by validation", "details": {'category': error.category.value}})
                ctx['error_code'] = error.category.value
                if told and error.category == InferenceCategory.EVIDENCE:
                    return self._ask_stopped_and_used(workflow, ctx, told)
                unreachable = error.category in {InferenceCategory.CONNECTIVITY, InferenceCategory.TIMEOUT,
                                                 InferenceCategory.HTTP_STATUS, InferenceCategory.PROVIDER}
                stated = set(detect(text, Understanding()))
                if Intent.ADD_MEDICATION in stated or ('?' not in text and stated <= {Intent.UNKNOWN}):
                    # G8.8: a refused report of medicines is not forgotten once another medicine is recorded.
                    self._unread(ctx, [], pending, text, [], rows, False)
                waiting = [f'"{w}"' for w in ctx.get('unread_medications') or [] if w]
                return self._questions(workflow, (M.PROVIDER_DOWN if unreachable else M.EXTRACTION_REJECTED) + (
                                           '\n' + M.UNREAD_STILL.format(texts=', '.join(waiting)) if waiting else ''),
                                       context=ctx, field_key='inference')
            value = self._as_written(value, text, decisions)
            value = value.model_copy(update={'medications': [
                m.model_copy(update={'negation_raw': None}) if m.negation_raw and m.name_raw and check_talk.stop_of_another(turn, m.name_raw) else m
                for m in value.medications]})
            if told and clause is None:
                # The model gave the status of one medicine to the other, or left one out: asked back by name (G9.5).
                read = {fold(m.name_raw): m for m in value.medications if m.name_raw}
                clear = lambda n, over: (m := next((m for k, m in read.items() if fold(n.name) in k or k in fold(n.name)), None)) is not None \
                    and bool(m.negation_raw) == over and 'negation_raw' not in m.uncertain_fields
                if not all(clear(n, True) for n in told[0]) or not all(clear(n, False) for n in told[1]):
                    return self._ask_stopped_and_used(workflow, ctx, told)
            intents = detect(text, value)
            if clause and value.medications:
                intents = [Intent.ADD_MEDICATION, *(i for i in intents if i not in {Intent.ADD_MEDICATION, Intent.UNKNOWN})]  # Said to be in use.
            if _voice:
                ctx.pop('voice_draft', None)
            ctx.pop('error_code', None)
            ctx.pop('exhausted_blocker', None)
            ctx.pop('validation_notice', None)
            notice = M.details_not_recorded(decisions)
            if clause:
                notice = '\n'.join(filter(None, (M.STOPPED_NOT_RECORDED.format(stopped=', '.join(n.written for n in told[0])), notice)))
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
            vague = []
            if Intent.ADD_MEDICATION in intents or ctx.get('check_requested'):
                value, vague = self._named_only(value, rows)
                # The model may drop a medicine that has only a class: the check would silently miss it.
                vague = merge_waiting([*vague, *check_talk.also_unnamed(turn, [m.name_raw for m in value.medications if m.name_raw])])
            if vague and pending and pending[0]['field_key'] == 'name_raw' and not value.medications:
                ctx['validation_notice'] = M.VAGUE_NAME.format(text=vague[0])
                return self._intake_progress(workflow, ctx, rows)
            if vague:
                ctx['unread_medications'] = merge_waiting([*(ctx.get('unread_medications') or []), *vague])
                if not value.medications and '?' not in text:
                    ctx['awaiting_purpose'] = False  # The answer to this question is a medicine to record.
                    return self._intake_progress(workflow, ctx, rows)
            if ctx.get('check_requested') and (value.medications or vague or rows and Intent.CHECK_INTERACTION in intents):
                # G9.4: the medicines are recorded first; the check runs once, on the confirmed list.
                intents = [Intent.ADD_MEDICATION, *(i for i in intents if i not in {Intent.CHECK_INTERACTION, Intent.ADD_MEDICATION, Intent.UNKNOWN}
                                                    and not (i == Intent.MEDICATION_QA and not re.search(r'\b(?:hoat chat|thanh phan|tra cuu)\b', fold(text))))]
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
                        self._unread_beside_question(ctx, error, value.medications, rows)
                        return self._questions(workflow, getattr(error, 'question', M.WHICH_ENTRY_TO_EDIT),
                                               context=ctx, field_key='target_entry')
                    saved = self.store.save(workflow, text, message, value.medications, updates, self.provider.name,
                                            decisions=decisions)
                    self._notice(ctx, decisions)
                    self._unread(ctx, decisions, pending, text, value.medications, rows, len(saved) > len(rows))
                    ctx['entry_version_ids'] = [str(row['id']) for row in saved]
                    ctx['resume_intake_after_qa'] = True
                ctx['qa_targets'] = targets
                ctx['qa_question'], ctx['qa_kind'] = text, question_kind(text)
                unnamed = [n for n in check_talk.class_names(text) if is_class_name(n)]
                if unnamed:  # "Vitamin … có tương tác với Aspirin không?": which one is asked, not "which medicines" (G9.5).
                    return self._questions(workflow, M.NAMES_VAGUE.format(names=', '.join(f'"{n}"' for n in unnamed)), context=ctx, field_key='interaction_target')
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
            if not value.medications and not qa_intents and '?' not in text:
                # The model read no medicine at all: registered names with a strength in the user's words are still named.
                before = list(ctx.get('unread_medications') or [])
                self._unread(ctx, decisions, pending, text, [], rows, False)
                if ctx.get('unread_medications', []) != before:
                    return self._intake_progress(workflow, ctx, rows)
            if rows and not qa_intents and not vague and not value.medications and not any(c.record_request_raw for c in value.intents):
                # A message that was not understood ends neither the review nor the question that is open (G9.5).
                ctx['review_lead'] = M.NOT_UNDERSTOOD_LIST_KEPT
                return self._intake_progress(workflow, ctx, rows)
            if clarification_required(intents, value):
                return self._questions(workflow, M.CLARIFY_TASK, context=ctx, field_key='task_intent')
            if not value.medications:
                if vague or rows and (ctx.get('unread_medications') or any(candidate.record_request_raw for candidate in value.intents)):
                    return self._intake_progress(workflow, ctx, rows)
                return self._questions(workflow, M.PROVIDE_MEDICATION, context=ctx)
            try:
                pending_target = (pending[0].get('target_id') if pending and pending[0]['field_key'] in
                                  {'name_raw','strength_raw','dosage_form_raw'} else None)
                updates = self._targets(text, value.medications, rows, pending_target=pending_target)
            except ValueError as error:
                self._unread_beside_question(ctx, error, value.medications, rows)
                return self._questions(workflow, getattr(error, 'question', M.WHICH_ENTRY_TO_EDIT),
                                       context=ctx, field_key='target_entry')
            saved = self.store.save(workflow, text, message, value.medications, updates, extractor,
                                    decisions=decisions)
            open_ = self._still_open(turn, saved)
            if open_ and self.identity is not None:  # A stop that was not recorded is asked about, never passed over.
                ctx['review_lead'] = '\n'.join(filter(None, (ctx.get('review_lead'), M.STILL_TAKING.format(names=', '.join(open_), first=open_[0]))))
            self._notice(ctx, decisions)
            self._unread(ctx, decisions, pending, text, value.medications, rows, len(saved) > len(rows))
            ctx["entry_version_ids"] = [str(r["id"]) for r in saved]
            ctx["pending_confirmation"] = None
            for index in updates:
                self._name_notice(ctx, index, rows, saved)
            asked = self._status_question(workflow, ctx, saved, decisions)
            if asked is not None:
                return asked
            return self._intake_progress(workflow, ctx, saved)

    def waits_for_confirmation(self, workflow, *, _voice=None):
        """An unchanged list is on screen and only the user's confirmation is missing (G9.5.1)."""
        try:
            self.confirmable(workflow, _voice=_voice)
        except ValueError:
            return False
        return True

    @staticmethod
    def confirms_too_early(workflow):
        """The list is still being filled in: no review was shown, so nothing can be confirmed. send() refuses it; the chat explains it."""
        return workflow['state'] in {'COLLECTING', 'CLARIFYING'} and not workflow['context'].get('voice_draft')

    def confirm_later(self, identity, text, *, expected_revision, check=False, lead=None):
        """"Xác nhận" before any review: said so, and the open question asked again. Nothing is confirmed (G9.5.1)."""
        with self.store.turn(identity):
            workflow = self._check(identity, expected_revision)
            self.store.user_message(workflow, text, None)
            return self._not_yet(workflow, check, lead)

    def _not_yet(self, workflow, check, lead=None):
        ctx, rows = deepcopy(workflow['context']), self.store.entries(workflow)
        if check:
            self._checking(ctx)
        ctx['qa_results'] = []
        for key in ('error_code', 'exhausted_blocker', 'validation_notice'):
            ctx.pop(key, None)
        if not rows and not ctx.get('unread_medications'):
            return self._questions(workflow, M.NOTHING_TO_CONFIRM, context=ctx, field_key='clarification')
        ctx['review_lead'] = lead or M.CONFIRM_LATER
        pending = ctx.get('pending_questions') or []
        if pending and pending[0].get('blocker_key'):
            ctx.get('question_attempts', {}).pop(pending[0]['blocker_key'], None)
        return self._intake_progress(workflow, ctx, rows)

    def confirmable(self, workflow, *, _voice=None):
        """(context, entries) of the review on screen when it can be confirmed exactly as shown; raises otherwise."""
        ctx = deepcopy(workflow["context"])
        if _voice:
            ctx.pop('voice_draft', None)  # The reviewed transcript is this confirmation.
        elif ctx.get('voice_draft'):
            raise ValueError('Review, submit or discard the pending voice draft before medication confirmation')
        pending, draft = ctx.get("pending_confirmation"), ctx.get("draft")
        if workflow["state"] != "AWAITING_CONFIRMATION" or not pending or not draft:
            raise ValueError("Display a review before confirming")
        if ctx.get('unread_medications'):
            raise ValueError("A medicine of the user's message is still unread; settle it before confirming")
        rows = self.store.entries(workflow)
        actual = [{"id": str(r["id"]), "content_digest": r["content_digest"]} for r in rows]
        if (actual != draft["entries"] or self.repo.digest(actual) != pending["payload_digest"] or
                pending["draft_revision"] != workflow["revision"]):
            raise ValueError("Displayed confirmation is stale")
        for row in rows:
            self.store.assert_latest(row)
        return ctx, rows

    def confirm(self, identity, *, expected_revision: int, request_key: UUID,
                explicit_confirmation: bool, _voice=None, checking=False) -> Reply:
        if explicit_confirmation is not True:
            raise ValueError("Explicit authenticated-owner confirmation required")
        with self.store.turn(identity):
            workflow = self.store.workflow(identity)
            if workflow["state"] == "COMPLETED" and workflow["context"].get("confirmation_request_key") == str(request_key):
                return Reply(text=M.CONFIRMED_REPEAT, workflow_id=UUID(str(identity)),
                    revision=workflow["revision"], state=workflow["state"], handoff=build_handoff(self.store, workflow))
            workflow = self._check(identity, expected_revision)
            ctx, rows = self.confirmable(workflow, _voice=_voice)
            if not checking:  # Otherwise the user's own message is already stored with the check it asks for.
                self.repo.append_message(workflow["conversation_id"], "USER", "xác nhận",
                    {**(message_metadata(_voice)),
                     "confirmation_request_key": str(request_key)})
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
            active = sum(not r['medication_fields'].get('negation_raw') for r in rows)
            ctx['assistant_message'] = M.CONFIRMED_ONE if active < 2 and self.identity is not None else M.CONFIRMED
            for key in ('check_requested', 'reopened_list', 'outdated_result', 'review_lead', 'reply_chips'):
                ctx.pop(key, None)
            chips = [M.CHIP_CHECK] if active >= 2 and self.identity is not None else []
            self._set_chips(ctx, chips)
            workflow = self._transition(workflow, "COMPLETED", ctx)
            result = Reply(text=M.CONFIRMED, workflow_id=UUID(str(identity)), revision=workflow['revision'], state=workflow['state']) if checking \
                else self._reply(workflow, ctx['assistant_message'], transition=False, chips=chips)
            return result.model_copy(update={"handoff": build_handoff(self.store, workflow)})

    def revise(self, identity, *, quiet=False, **context) -> Reply:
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
            ctx.pop('reply_chips', None)
            ctx.update(context)
            if quiet:  # The change was stated in the chat already: nothing to ask first.
                workflow = self._transition(workflow, workflow['state'], ctx)
                return Reply(text='', workflow_id=UUID(str(workflow['id'])), revision=workflow['revision'], state=workflow['state'])
            return self._reply(workflow, M.REVISE, context=ctx)
