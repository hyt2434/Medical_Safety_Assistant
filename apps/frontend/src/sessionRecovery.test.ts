import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { watchSession } from "./sessionRecovery";

const refused = Object.assign(new Error("expired"), { status: 401 });
let browser: EventTarget & Record<string, unknown>, stop: (() => void) | undefined;
beforeEach(() => {
  vi.useFakeTimers();
  browser = Object.assign(new EventTarget(), { setTimeout, clearTimeout, setInterval, clearInterval }) as never;
  vi.stubGlobal("window", browser);
});
afterEach(() => { stop?.(); stop = undefined; vi.useRealTimers(); vi.unstubAllGlobals(); });

function session(check: () => Promise<unknown>, active = true) {
  const state = { active, revision: 1 };
  const calls = { check: vi.fn(check), ready: vi.fn(), expired: vi.fn(), offline: vi.fn() };
  stop = watchSession({ active: () => state.active, revision: () => state.revision, ...calls });
  return { state, ...calls };
}
const settle = () => vi.advanceTimersByTimeAsync(0);

test("a valid session is ready and checked again every 30 seconds", async () => {
  const s = session(async () => "me");
  await settle();
  expect(s.ready).toHaveBeenCalledWith("me");
  await vi.advanceTimersByTimeAsync(29_999);
  expect(s.check).toHaveBeenCalledTimes(1);
  await vi.advanceTimersByTimeAsync(1);
  expect(s.check).toHaveBeenCalledTimes(2);
});

test("a lost connection is retried with longer waits and does not sign out", async () => {
  let online = false;
  const s = session(async () => { if (!online) throw new TypeError("offline"); return "me"; });
  await settle();
  expect(s.offline).toHaveBeenCalledTimes(1);
  await vi.advanceTimersByTimeAsync(1000);
  expect(s.check).toHaveBeenCalledTimes(2);
  await vi.advanceTimersByTimeAsync(1999);
  expect(s.check).toHaveBeenCalledTimes(2);
  online = true;
  await vi.advanceTimersByTimeAsync(1);
  expect(s.ready).toHaveBeenCalledTimes(1);
  expect(s.expired).not.toHaveBeenCalled();
});

test("a refused session expires once and tells only a signed-in user", async () => {
  const s = session(async () => { throw refused; });
  await settle();
  expect(s.expired).toHaveBeenCalledExactlyOnceWith(true);
  s.state.active = false;
  browser.dispatchEvent(new Event("auth:expired"));
  expect(s.expired).toHaveBeenLastCalledWith(false);
  await vi.advanceTimersByTimeAsync(60_000);
  expect(s.check).toHaveBeenCalledTimes(1);
});

test("an answer from before a new login is ignored", async () => {
  let finish = (_: unknown) => {};
  const s = session(() => new Promise(resolve => { finish = resolve; }));
  s.state.revision++;
  finish("old account");
  await settle();
  expect(s.ready).not.toHaveBeenCalled();
});

test("returning to the page checks again and stopping ends every check", async () => {
  const s = session(async () => "me");
  await settle();
  browser.dispatchEvent(new Event("focus"));
  await settle();
  browser.dispatchEvent(new Event("online"));
  await settle();
  expect(s.check).toHaveBeenCalledTimes(3);
  stop!();
  browser.dispatchEvent(new Event("focus"));
  await vi.advanceTimersByTimeAsync(60_000);
  expect(s.check).toHaveBeenCalledTimes(3);
});
