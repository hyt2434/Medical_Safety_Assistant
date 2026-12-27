import { test, expect } from "./coverage";
import type { Page } from "@playwright/test";

async function login(page: Page, email: string, password: string) {
  const response = await page.request.post("/api/auth/login", {
    data: { email: `${email}.demo@example.com`, password },
  });
  expect(response.status()).toBe(200);
  await page.goto("/dashboard");
}
test("patient can create reminders and keep caregiver invitations", { tag: ["@UC-06"] }, async ({
  page,
}) => {
  await login(page, "mai", "Mai-patient-2026");
  await page.goto("/caregivers");
  await page.getByLabel("Email / số liên hệ").fill("nguoi-than@example.com");
  await page.getByRole("button", { name: "Lưu lời mời" }).click();
  await page.reload();
  await expect(page.getByRole("main")).toContainText("nguoi-than@example.com");
  await expect(page.getByRole("main")).toContainText("Chưa gửi");
  await page.goto("/reminders/new");
  await expect(
    page.getByRole("button", { name: "Lưu lời nhắc" }),
  ).toBeDisabled();
  await page.getByLabel("Thuốc đã xác nhận").selectOption({ index: 1 });
  await page.getByLabel("Giờ nhắc").fill("09:45");
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Lưu lời nhắc" }).click();
  await expect(page).toHaveURL("/reminders");
  await expect(page.getByRole("main")).toContainText("09:45");
});

test("new Figma routes render at mobile and desktop without broken assets or overflow", { tag: ["@UI"] }, async ({
  page,
}) => {
  test.setTimeout(180000);
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const groups: [string, string, string[]][] = [
    [
      "mai",
      "Mai-patient-2026",
      [
        "/medications/s1",
        "/medication-history",
        "/dose-history",
        "/health-summary",
        "/share-summary",
        "/caregivers",
        "/reminders/new",
        "/review-tracking",
      ],
    ],
    ["an", "An-hcp-2026", ["/hcp/patients/TC01", "/hcp/patients/TC01/summary"]],
    [
      "huy",
      "Huy-review-2026",
      [
        "/reviewer",
        "/reviewer/history",
        "/reviewer/sources",
      ],
    ],
    [
      "khoa",
      "Khoa-support-2026",
      ["/staff", "/staff/tickets", "/support/new"],
    ],
    [
      "ha",
      "Ha-admin-2026",
      ["/admin/roles", "/admin/database", "/admin/operations"],
    ],
  ];
  for (const [email, password, paths] of groups) {
    await login(page, email, password);
    for (const width of [375, 1440]) {
      await page.setViewportSize({ width, height: 1000 });
      for (const path of paths) {
        await page.goto(path);
        await expect(page.locator("main h1,main h2").first()).toBeVisible();
        await page.evaluate(() => document.fonts.ready);
        expect(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          `${path} at ${width}`,
        ).toBe(true);
        expect(
          await page.evaluate(() =>
            [...document.images]
              .filter((i) => i.complete && !i.naturalWidth)
              .map((i) => i.src),
          ),
          path,
        ).toEqual([]);
      }
    }
  }
  expect(errors).toEqual([]);
});
