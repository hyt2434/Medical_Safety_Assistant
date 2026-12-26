import type { Page } from "@playwright/test";
import type { HealthCategory, HealthItem, HealthProfile, HealthRecord } from "../src/api";

export const record = (state: HealthRecord["state"], items: HealthItem[] = [], version: string | null = null): HealthRecord =>
  ({ state, items, version, updated_at: version && "2026-12-20T03:00:00Z" });

/** In-memory profile API: keeps one version per category, like the server. */
export async function profileFixture(page: Page, initial: Partial<HealthProfile> = {}) {
  const profile = Object.fromEntries(
    ["conditions", "allergies", "medication_use", "adverse_reactions", "lifestyle", "measurements"]
      .map((key) => [key, record("NOT_PROVIDED")])) as HealthProfile;
  Object.assign(profile, initial);
  const saves: { category: string; body: Record<string, unknown> }[] = [];
  await page.route(/\/api\/v1\/profile(\/.*)?$/, (route) => {
    const category = new URL(route.request().url()).pathname.split("/")[4] as HealthCategory;
    if (route.request().method() === "GET") return route.fulfill({ json: profile });
    const body = route.request().postDataJSON();
    saves.push({ category, body });
    if (body.version !== profile[category].version)
      return route.fulfill({ status: 409, json: { error: { code: "CONFLICT", message: "changed elsewhere" } } });
    profile[category] = record(body.state, body.items, `version-${saves.length}`);
    return route.fulfill({ json: profile[category] });
  });
  return { profile, saves };
}
