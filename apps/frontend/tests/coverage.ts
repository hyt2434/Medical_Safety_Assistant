import { test as base, expect, type BrowserContext, type Page } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";

// System-test coverage (PA5 c.3). With VITE_COVERAGE=true the dev server serves
// istanbul-instrumented code (vite.config.ts) and each loaded document keeps its
// counters in window.__coverage__. Loading another document starts new counters, so
// the counters are saved before every goto/reload/back/forward/close and when the
// test ends. (The app itself never reloads the page; only tests do.) Files go to
// .nyc_output/; `npm run coverage:system:report` merges them.
const enabled = process.env.VITE_COVERAGE === "true";
const output = join(import.meta.dirname, "..", ".nyc_output");
const NAVIGATIONS = ["goto", "reload", "goBack", "goForward", "close"] as const;

// Set after the final save: Playwright then closes the contexts itself, which must not save again.
const finished = new WeakSet<BrowserContext>();

async function snapshot(page: Page) {
  if (page.isClosed() || finished.has(page.context())) return;
  const json = await page.evaluate(() => {
    const counters = (window as unknown as { __coverage__?: object }).__coverage__;
    return counters ? JSON.stringify(counters) : null;
  }).catch(() => null);
  if (!json) return;
  mkdirSync(output, { recursive: true });
  writeFileSync(join(output, `${randomUUID()}.json`), json);
}

function track(page: Page) {
  for (const name of NAVIGATIONS) {
    const original = (page[name] as (...args: unknown[]) => Promise<unknown>).bind(page);
    (page as unknown as Record<string, unknown>)[name] = async (...args: unknown[]) => {
      await snapshot(page);
      return original(...args);
    };
  }
}

function instrument(context: BrowserContext) {
  context.pages().forEach(track);
  context.on("page", track);
  const close = context.close.bind(context);
  context.close = async (...args) => {
    for (const page of context.pages()) await snapshot(page);
    return close(...args);
  };
}

export const test = base.extend<{ systemCoverage: void }>({
  systemCoverage: [async ({ context, browser }, use) => {
    if (!enabled) { await use(); return; }
    // Contexts the test opens itself (e.g. two accounts in rbac.spec.ts) are covered too.
    const contexts = [context];
    instrument(context);
    const newContext = browser.newContext.bind(browser);
    browser.newContext = async (...args) => {
      const created = await newContext(...args);
      instrument(created); contexts.push(created);
      return created;
    };
    try { await use(); } finally {
      browser.newContext = newContext;
      for (const item of contexts) {
        for (const page of item.pages()) await snapshot(page);
        finished.add(item);
      }
    }
  }, { auto: true }],
});

export { expect };
