import { mkdirSync, writeFileSync } from "node:fs";
import { test, expect, newPerson, approvedSchedule, nextMinute, until, ok, MAJOR, ADHERENCE_FILE } from "./pa5.helpers";

// Precondition of TC09-01. A dose counts one hour after its time, so run this file at least 65 minutes before the suite.
test("prepare a patient with one taken and one skipped dose", async ({ browser }) => {
  test.setTimeout(240000);
  const p = await newPerson(browser, "patient", "Đỗ Tuân Thủ"), first = nextMinute(1), second = nextMinute(2);
  const { schedule } = await approvedSchedule(browser, p, MAJOR, [first.time, second.time], `uống lúc ${first.time} và ${second.time}`);
  await until(second.due);
  for (const [slot, status] of [[first, "TAKEN"], [second, "SKIPPED"]] as const)
    await ok(p.api.post("/api/v1/reminders/doses", { data: { schedule_id: schedule.id, scheduled_for: slot.due.toISOString(), status } }), 201);
  mkdirSync(new URL("../../../artifacts/pa5/", import.meta.url), { recursive: true });
  writeFileSync(ADHERENCE_FILE, JSON.stringify({ email: p.email, password: p.password, due: second.due.toISOString() }));
  expect(true).toBe(true);
});
