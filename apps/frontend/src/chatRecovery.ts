// Medical text lives in tab memory only. Session storage holds opaque identifiers.
export type Submission = {
  workflow: string; revision: number; key: string; text: string;
  unknown?: boolean; accepted?: boolean; completed?: boolean; errorCode?: string | null;
};
export type Draft = { workflow: string | null; text: string; pending: Submission | null };

let active: { pointer: string; draft: Draft } | undefined;
export function clearChat() {
  if (active) {
    const { pointer, draft } = active;
    draft.text = "";
    draft.pending = null;
    try { sessionStorage.removeItem(pointer + ":pending"); } catch { /* optional */ }
    active = undefined;
  }
}

export function chatDraft(pointer: string): Draft {
  if (active?.pointer === pointer) return active.draft;
  clearChat();
  const draft: Draft = { workflow: null, text: "", pending: null };
  try {
    draft.workflow = sessionStorage.getItem(pointer);
    const ref = JSON.parse(sessionStorage.getItem(pointer + ":pending") || "null");
    if (ref && draft.workflow && ref.workflow === draft.workflow && Number.isInteger(ref.revision)
        && typeof ref.key === "string" && /^[a-f0-9-]{36}$/i.test(ref.key)) {
      draft.pending = { workflow: ref.workflow, revision: ref.revision, key: ref.key, text: "" };
    }
  } catch { /* storage is optional */ }
  active = { pointer, draft };
  return draft;
}

export function track(draft: Draft, request: Submission | null) {
  if (active?.draft !== draft) return;
  draft.pending = request;
  try {
    const name = active.pointer + ":pending";
    if (request) {
      const { workflow, revision, key } = request;
      sessionStorage.setItem(name, JSON.stringify({ workflow, revision, key }));
    } else sessionStorage.removeItem(name);
  } catch { /* the in-memory request survives remounts */ }
}

export function submission(draft: Draft, workflow: string, revision: number, text: string): Submission | null {
  const prior = draft.pending;
  if (prior && prior.workflow === workflow && prior.text === text) return prior;
  if (prior && !prior.completed && !prior.unknown) return null;
  const next = { workflow, revision, text, key: crypto.randomUUID() };
  track(draft, next);
  return next;
}

export function acknowledge(draft: Draft, sent: Submission) {
  if (draft.pending !== sent) return;
  if (!sent.errorCode && draft.text.trim() === sent.text) draft.text = "";
  track(draft, null);
}
