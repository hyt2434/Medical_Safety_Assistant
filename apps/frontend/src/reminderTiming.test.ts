import { expect, test } from "vitest";
import type { DoseOccurrence } from "./api";
import { doseKey, isWaiting } from "./doseAlerts";
import { isRecentDueDose } from "./reminderTiming";

const at = Date.parse("2026-12-27T08:00:00+07:00"), MINUTE = 60_000;
const dose = (change: Partial<DoseOccurrence> = {}) => ({ schedule_id: "s1", scheduled_for: "2026-12-27T08:00:00+07:00",
  reminder_enabled: true, due: true, status: "PENDING", ...change }) as DoseOccurrence;

test.each([[-1, false], [0, true], [60 * MINUTE, true], [60 * MINUTE + 1, false]])(
  "%i ms after the dose time the alert is recent: %s", (age, recent) => expect(isRecentDueDose(dose(), at + age)).toBe(recent));

test.each([{ reminder_enabled: false }, { due: false }, { status: "TAKEN" }, { status: "SKIPPED" }] as Partial<DoseOccurrence>[])(
  "no alert for %j", change => expect(isRecentDueDose(dose(change), at)).toBe(false));

test("the bell keeps counting an unanswered dose after the alert hour", () => {
  expect(isWaiting(dose(), at - 1)).toBe(false);
  expect(isWaiting(dose(), at + 300 * MINUTE)).toBe(true);
  expect(isWaiting(dose({ status: "TAKEN" }), at)).toBe(false);
  expect(isWaiting(dose({ reminder_enabled: false }), at)).toBe(false);
});

test("two doses of one schedule have different keys", () =>
  expect(doseKey(dose())).not.toBe(doseKey(dose({ scheduled_for: "2026-12-27T20:00:00+07:00" }))));
