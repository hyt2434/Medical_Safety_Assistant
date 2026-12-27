import { beforeEach, expect, test, vi } from "vitest";
import { acknowledge, chatDraft, clearChat, submission, track } from "./chatRecovery";

const KEY = "11111111-1111-4111-8111-111111111111";
let stored: Map<string, string>;
beforeEach(() => {
  clearChat();
  stored = new Map();
  vi.stubGlobal("sessionStorage", { getItem: (name: string) => stored.get(name) ?? null,
    setItem: (name: string, value: string) => stored.set(name, value), removeItem: (name: string) => stored.delete(name) });
});

test("only identifiers are stored, never the medical text", () => {
  const draft = chatDraft("p");
  draft.workflow = "w";
  const sent = submission(draft, "w", 3, "Tôi uống Panadol")!;
  expect(JSON.parse(stored.get("p:pending")!)).toEqual({ workflow: "w", revision: 3, key: sent.key });
  expect([...stored.values()].join()).not.toContain("Panadol");
});

test("the same text reuses its key and another text waits for the first answer", () => {
  const draft = chatDraft("p");
  const first = submission(draft, "w", 1, "a")!;
  expect(submission(draft, "w", 1, "a")).toBe(first);
  expect(submission(draft, "w", 1, "b")).toBeNull();
  first.unknown = true;
  expect(submission(draft, "w", 1, "b")!.key).not.toBe(first.key);
});

test("an acknowledged message empties the box only when it is still the same text", () => {
  const draft = chatDraft("p");
  for (const [typed, errorCode, left] of [["a ", null, ""], ["a and more", null, "a and more"], ["a", "TURN_FAILED", "a"]] as const) {
    draft.text = typed;
    const sent = submission(draft, "w", 1, "a")!;
    sent.errorCode = errorCode;
    acknowledge(draft, sent);
    expect(draft.text).toBe(left);
    expect(draft.pending).toBeNull();
    expect(stored.has("p:pending")).toBe(false);
  }
  draft.text = "a";
  acknowledge(draft, { workflow: "w", revision: 1, key: KEY, text: "a" }); // Not the pending one.
  expect(draft.text).toBe("a");
});

test("a pending message is found again after a reload, but only for its own conversation", () => {
  stored.set("p", "w").set("p:pending", JSON.stringify({ workflow: "w", revision: 2, key: KEY }));
  expect(chatDraft("p").pending).toEqual({ workflow: "w", revision: 2, key: KEY, text: "" });
  expect(chatDraft("p")).toBe(chatDraft("p"));
  for (const damaged of ['{"workflow":"other","revision":2,"key":"' + KEY + '"}', '{"workflow":"w","revision":2,"key":"x"}', "{"]) {
    clearChat();
    stored.set("p", "w").set("p:pending", damaged);
    expect(chatDraft("p").pending).toBeNull();
  }
});

test("changing account clears the previous draft", () => {
  const first = chatDraft("p");
  first.text = "a";
  submission(first, "w", 1, "a");
  chatDraft("q");
  expect(first).toMatchObject({ text: "", pending: null });
  expect(stored.has("p:pending")).toBe(false);
  track(first, { workflow: "w", revision: 1, key: KEY, text: "a" }); // An old draft can no longer write.
  expect(first.pending).toBeNull();
});

test("the chat works when the browser blocks storage", () => {
  const blocked = () => { throw new Error("blocked"); };
  vi.stubGlobal("sessionStorage", { getItem: blocked, setItem: blocked, removeItem: blocked });
  const draft = chatDraft("p"), sent = submission(draft, "w", 1, "a")!;
  expect(draft.pending).toBe(sent);
  acknowledge(draft, sent);
  expect(draft.pending).toBeNull();
});
