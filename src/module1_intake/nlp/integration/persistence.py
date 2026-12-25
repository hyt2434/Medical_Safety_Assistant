"""Coordinate the existing Core repository; no new storage or DB schema."""
from contextvars import ContextVar
import re
import unicodedata
from copy import deepcopy
from contextlib import contextmanager
from typing import Any, Protocol
from uuid import UUID

from shared.db.intake_adapter import medication_fields, persist_module1, entry_medication, assert_latest_entry

from ..models import Medication
from ..understanding.validation import DAYPART, fold, states_current_use


class Repository(Protocol):
    owner: UUID
    def create_conversation(self) -> dict: ...
    def create_intake(self, conversation=None, *, purpose="MEDICATION_COLLECTION") -> dict: ...
    def create_workflow(self, conversation, workflow_type, *, intake=None, origin_message=None) -> dict: ...
    def append_message(self, conversation, role, body, metadata=None) -> dict: ...
    def transition_workflow(self, workflow, state, *, expected_revision, context=None) -> dict: ...
    def _owned(self, table, identity, *, lock=False) -> dict: ...
    def _all(self, query, params=()) -> list[dict]: ...
    def _one(self, query, params=()) -> dict: ...
    def digest(self, value) -> str: ...
    def record_input(self, intake, modality, original_bytes, *, payload, content_type=None, message=None) -> dict: ...
    def record_extraction(self, input_id, extractor_name, extractor_version, result, *, status="SUCCEEDED", errors=None) -> dict: ...
    def create_item(self, extraction, ordinal, medication_fields, *, locator=None) -> dict: ...
    def correct_entry(self, entry, medication_fields, *, source_extraction=None) -> dict: ...
    def confirm_entry(self, entry, displayed_digest, request_key, *, explicit_confirmation) -> dict: ...


def fields(med: Medication) -> dict[str, Any]:
    # V4 explicitly permits extension fields and already uses dosage_form_raw in Module 2.
    return medication_fields(med.model_dump())


def medication(row: dict) -> Medication:
    return entry_medication(row)


def extraction(meds: list[Medication]) -> dict:
    return {"schema": "extraction.v4", "medications": [fields(m) for m in meds],
            "warnings": [], "document_instructions_raw": []}


# Client request key of the chat turn being processed (set by ApplicationService.send only).
_TURN_REQUEST_KEY: ContextVar[str | None] = ContextVar("turn_request_key", default=None)


@contextmanager
def turn_request_key(key):
    """Stamp the user message of this turn with the client's request key (retry deduplication)."""
    token = _TURN_REQUEST_KEY.set(str(key) if key is not None else None)
    try:
        yield
    finally:
        _TURN_REQUEST_KEY.reset(token)


def current_turn_request_key():
    return _TURN_REQUEST_KEY.get()


def message_metadata(voice=None):
    metadata = {"schema": "message.v4", "content_refs": [], "input_source": "VOICE" if voice else "TEXT"}
    if voice:
        metadata['voice'] = deepcopy(voice)
    if (key := _TURN_REQUEST_KEY.get()) is not None:
        metadata['request_key'] = key  # message.v4 allows additional keys; no schema change.
    return metadata


def input_payload(text, message):
    payload = {"schema": "input.v4", "digest_basis": "ORIGINAL_BYTES", "text": text}
    metadata = message.get('metadata') or {}
    payload['input_source'] = metadata.get('input_source', 'TEXT')
    if payload['input_source'] == 'VOICE':
        payload['voice'] = deepcopy(metadata['voice'])
    return payload


def manual_selection(repo, row):
    """Only the current version's explicit form selection can constrain identity."""
    if not row.get('source_extraction_id'):
        return None
    attempt = repo._owned('intake_extractions', row['source_extraction_id'])
    inp = repo._owned('intake_inputs', attempt['input_id'])
    payload = inp.get('payload_or_locator', inp.get('payload', {}))
    if inp['modality'] == 'MANUAL' and payload.get('input_source') == 'MANUAL':
        return deepcopy(payload.get('manual_fields', {}).get('selected_product'))
    return None


def additional_timing(recorded: list, patch: Medication) -> bool:
    """An explicit addition ("thêm", "nữa"; never unaccented "nua", which is also "nửa") of times of day that
    the entry does not have yet. Anything else supplied for administrations replaces them, as before."""
    text = unicodedata.normalize("NFC", patch.evidence_text or "").lower()
    if not recorded or not patch.administrations or not re.search(r"(?<!\w)(?:thêm|them|nữa)(?!\w)", text):
        return False
    def parts(admins):
        return [set(DAYPART.findall(fold((a.get("timing_raw") if isinstance(a, dict) else a.timing_raw) or "")))
                for a in admins]
    old, new = parts(recorded), parts(patch.administrations)
    return all(new) and all(old) and not set().union(*old) & set().union(*new)


def shortens_numbered_name(new, recorded):
    """The new name is the recorded one without its strength number ("Domesim" for "DOMESIM 20 mg")."""
    from module2_medications.text import brand_key, split_name_strength
    base, numbers = split_name_strength(brand_key(recorded or ""))
    return bool(numbers) and split_name_strength(brand_key(new)) == (base, frozenset())


class CoreStore:
    def __init__(self, repo: Repository):
        self.repo = repo

    def workflow(self, identity) -> dict:
        return self.repo._owned("workflow_instances", identity)

    @contextmanager
    def turn(self, identity):
        # Session advisory lock leaves the connection IDLE between Core operations.
        # An outer transaction would violate CoreRepository's transaction contract.
        key = "nlp-v1:" + str(self.repo.owner) + ":" + str(identity)
        locked = self.repo._one("SELECT pg_try_advisory_lock(hashtextextended(%s,0)) AS locked", (key,))["locked"]
        if not locked:
            raise ValueError("Conversation turn is already in progress")
        try:
            yield
        finally:
            self.repo._one("SELECT pg_advisory_unlock(hashtextextended(%s,0)) AS unlocked", (key,))

    def entries(self, workflow: dict) -> list[dict]:
        ids = workflow["context"].get("entry_version_ids", [])
        return [self.repo._owned("medication_entry_versions", identity) for identity in ids]

    def assert_latest(self, row: dict) -> None:
        assert_latest_entry(self.repo, row)

    def save(self, workflow: dict, text: str, message: dict, meds: list[Medication],
             updates: dict[int, Medication], provider: str, decisions: list | None = None) -> list[dict]:
        old = self.entries(workflow)
        payload = input_payload(text, message)
        if not updates:
            saved = persist_module1(self.repo, workflow["intake_session_id"], text.encode("utf-8"),
                                    extraction(meds), modality="TEXT", input_payload=payload,
                                    extractor_name=provider, extractor_version="nlp-mvp-v1",
                                    content_type="text/plain; charset=utf-8", message=message["id"])
            return old + saved["entries"]
        # An update extraction contains only the CURRENT source fragment. The new entry
        # version combines old evidence with that fragment and links the new extraction.
        inp = self.repo.record_input(workflow["intake_session_id"], "TEXT", text.encode("utf-8"),
                                     payload=payload, content_type="text/plain; charset=utf-8", message=message["id"])
        attempt = self.repo.record_extraction(inp["id"], provider, "nlp-mvp-v1", extraction(meds))
        remaining = list(meds)
        for index, patch in updates.items():
            prior = old[index]
            self.assert_latest(prior)
            merged = deepcopy(prior["medication_fields"])
            changed = patch.model_dump(exclude_none=True)
            for key, value in changed.items():
                if key == "evidence_text" or value == []:
                    continue
                if key == "name_raw" and shortens_numbered_name(value, merged.get("name_raw")):
                    continue  # G8.2: "Domesim" refers to the recorded "DOMESIM 20 mg"; its number is kept.
                merged[key] = value
            if additional_timing(prior["medication_fields"].get("administrations") or [], patch):
                # G6.4: "tối uống thêm 1 viên" adds a time of day to the recorded ones instead of replacing them.
                merged["administrations"] = list(prior["medication_fields"]["administrations"]) + changed["administrations"]
            # G0.3: a value the user supplies in a later turn replaces the earlier one, and so does its
            # certainty: an earlier doubt about that field no longer applies unless the new fragment repeats it.
            # Fields the fragment does not supply keep their earlier flags; uncertainty wording
            # (uncertainty_raw) is never removed.
            supplied = {key for key, value in changed.items() if value not in ([], "") and key in Medication.model_fields}
            merged["uncertain_fields"] = list(dict.fromkeys(
                [key for key in merged.get("uncertain_fields") or [] if key not in supplied] + list(patch.uncertain_fields)))
            merged["evidence_text"] = merged["evidence_text"] + "\n" + patch.evidence_text
            # G6.4: a usage status changes only by an explicit statement, and visibly. A fragment that states
            # current use ("vẫn uống") ends an earlier negation or doubt; an explicit negation replaces the earlier
            # status (above). A fragment saying neither keeps the recorded status, and an unclear one is flagged.
            name = merged.get("name_raw")
            was_stopped = bool(prior["medication_fields"].get("negation_raw"))
            if states_current_use(patch) and (was_stopped or "negation_raw" in merged["uncertain_fields"]):
                merged["negation_raw"] = None
                merged["uncertain_fields"] = [key for key in merged["uncertain_fields"] if key != "negation_raw"]
                if was_stopped and decisions is not None:
                    decisions.append({"medication": index, "field": "negation_raw", "action": "status_changed",
                                      "reason": "resumed", "target": name})
            elif patch.negation_raw and not was_stopped and decisions is not None:
                decisions.append({"medication": index, "field": "negation_raw", "action": "status_changed",
                                  "reason": "stopped", "target": name})
            elif "negation_raw" in patch.uncertain_fields and decisions is not None:
                decisions.append({"medication": index, "field": "negation_raw", "action": "status_unclear",
                                  "reason": "recorded_entry", "target": name})
            old[index] = self.repo.correct_entry(prior["id"], merged, source_extraction=attempt["id"])
            remaining.remove(patch)
        old.extend(self.repo.create_item(attempt["id"], n, fields(m)) for n, m in enumerate(remaining, 1))
        return old
