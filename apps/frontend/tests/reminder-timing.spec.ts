import { test, expect } from './coverage';
import { isRecentDueDose } from '../src/reminderTiming';
import type { DoseOccurrence } from '../src/api';
import { login } from './intake-fixture';

const now = Date.parse('2026-11-28T12:00:00Z');
function dose(minutes: number): DoseOccurrence {
  return {schedule_id:'schedule',name:'Medicine',time:'12:00',
    scheduled_for:new Date(now - minutes * 60000).toISOString(),
    status:'PENDING',record_id:null,due:minutes >= 0,reminder_enabled:true};
}

test('alert uses the exact sixty-minute window and pending enabled doses', { tag: ["@UC-08"] }, () => {
  for (const minutes of [-1, 0, 59, 60, 60.01, 120]) {
    expect(isRecentDueDose(dose(minutes), now)).toBe(minutes >= 0 && minutes <= 60);
  }
  expect(isRecentDueDose({...dose(5),status:'TAKEN'},now)).toBe(false);
  expect(isRecentDueDose({...dose(5),reminder_enabled:false},now)).toBe(false);
});

test('old due doses stay recordable without displaying the alert', { tag: ["@UC-08", "@F-08.0"] }, async ({page}) => {
  const old = {...dose(120), scheduled_for:new Date(Date.now()-2*60*60*1000).toISOString()};
  await page.route('**/api/v1/reminders/**', route => {
    const path = new URL(route.request().url()).pathname;
    return route.fulfill({json:path.endsWith('/today') ? [old] :
      path.endsWith('/adherence') ? {days:7,taken:0,total_due:1,rate:0} : []});
  });
  await page.route('**/api/v1/hcp/**', route => route.fulfill({json:
    route.request().url().endsWith('/capabilities') ? {preview:false} : []}));
  await login(page);
  await page.goto('/reminders');
  await expect(page.locator('.list-row')).toContainText(/Medicine\s*12:00, ngày/);
  await expect(page.getByRole('button',{name:'Đã uống',exact:true})).toBeEnabled();
  await expect(page.getByRole('heading',{name:'Đến giờ dùng thuốc'})).toHaveCount(0);
});

test("the dose history can show one medicine", { tag: ["@UC-09", "@F-09.0"] }, async ({ page }) => {
  await page.route("**/api/v1/reminders/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    const dose = (id: string, name: string, time: string) => ({
      schedule_id: id, name, time, dose_raw: "1 viên", scheduled_for: `2026-11-27T${time}:00+07:00`,
      status: "TAKEN", record_id: `${id}-${time}`, due: true, reminder_enabled: false,
    });
    if (path.endsWith("/history"))
      return route.fulfill({ json: [dose("a", "Thuốc A", "08:00"), dose("b", "Thuốc B", "09:00"), dose("a", "Thuốc A", "20:00")] });
    if (path.endsWith("/adherence"))
      return route.fulfill({ json: { days: 7, taken: 3, total_due: 3, rate: 1 } });
    return route.fulfill({ json: [] });
  });
  await page.route("**/api/v1/hcp/**", (route) => route.fulfill({ json: [] }));
  await login(page);
  await page.goto("/dose-history");
  const rows = page.locator(".list-row");
  await expect(rows).toHaveCount(3);
  await page.getByRole("main").getByLabel(/^Thuốc/).selectOption("Thuốc A");
  await expect(rows).toHaveCount(2);
  await expect(rows.filter({ hasText: "Thuốc B" })).toHaveCount(0);
  await page.getByRole("main").getByLabel(/^Thuốc/).selectOption("Tất cả thuốc");
  await expect(rows).toHaveCount(3);
});
