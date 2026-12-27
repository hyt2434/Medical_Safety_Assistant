// Shared kit of the PA5 frontend unit tests: the real component tree in jsdom with a scripted API.
// Responses in fixtures.json were recorded from the real API with synthetic accounts.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";
import { App } from "../../src/App";
import { DemoProvider } from "../../src/state";
import recorded from "./fixtures.json";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Json = any;
export type Call = { method: string; path: string; url: string; body: Json };
export type Reply = Json | ((call: Call) => Json);
export class Http { constructor(public status: number, public body: Json = {}) {} }
export const http = (status: number, message = "", code?: string) => new Http(status, message || code ? { error: { message, code } } : {});
export const fixture = (name: string): Json => {
  if (!(name in recorded)) throw new Error("No fixture " + name);
  return structuredClone((recorded as Record<string, Json>)[name]);
};
export const user = () => userEvent.setup({ applyAccept: false });
export { screen, waitFor, within };

const WORKFLOW = "/api/v1/intake/workflows/";
/** What a signed-in person with little data gets. A test overrides only what it is about. */
function defaults(role: string): Record<string, Reply> {
  const details = fixture("details:new");
  return {
    "GET /api/auth/me": role ? fixture("me:" + role) : http(401, "Chưa đăng nhập"),
    "POST /api/auth/logout": new Http(204, null),
    "GET /api/v1/intake/capabilities": { persistent_intake: true, assistant: "ready" },
    "POST /api/v1/intake/workflows": details.review,
    [`GET ${WORKFLOW}:id/details`]: details,
    [`GET ${WORKFLOW}:id/voice`]: (call: Call) => ({ ...fixture("voice:none"), workflow_id: call.path.split("/")[5] }),
    "GET /api/reference/medications": fixture("catalog"),
    "GET /api/reference/medication-spelling": fixture("spelling"),
    "GET /api/v1/hcp/capabilities": { preview: false },
    "GET /api/v1/hcp/providers": fixture("providers"),
    "GET /api/v1/hcp/cases": fixture("queue"),
    "GET /api/v1/hcp/cases/mine": fixture("cases:open"),
    "GET /api/v1/hcp/cases/:id": fixture("case:open"),
    "GET /api/v1/hcp/patients": fixture("patients"),
    "GET /api/v1/hcp/patients/:id/summary": fixture("patient:summary"),
    "GET /api/v1/reminders/entries": fixture("entries"),
    "GET /api/v1/reminders/schedules": fixture("schedules:active"),
    "GET /api/v1/reminders/today": [],
    "GET /api/v1/reminders/history": [],
    "GET /api/v1/reminders/adherence": fixture("empty:adherence"),
    "GET /api/v1/profile": fixture("profile"),
    "GET /api/v1/cabinet": fixture("cabinet"),
    "GET /api/v1/history": fixture("history"),
    "GET /api/v1/history/assessments/:id": fixture("history:assessment"),
    "GET /api/v1/history/medications/:id": fixture("history:medication"),
    "GET /api/v1/summaries": fixture("summaries"),
    "GET /api/v1/summaries/:id": fixture("summary"),
    "GET /api/v1/summary-shares": fixture("shares"),
    "GET /api/v1/support/tickets": fixture("tickets"),
    "GET /api/v1/support/tickets/:id": fixture(role === "patient" ? "ticket" : "ticket:staff"),
    "GET /api/v1/support/queue": fixture("ticket:queue"),
    "GET /api/v1/support/assignments": fixture("assignments"),
    "GET /api/v1/reference-review/summary": fixture("review:summary"),
    "GET /api/v1/reference-review/records": fixture("review:records"),
    "GET /api/v1/reference-review/records/:id": fixture("review:record"),
    "GET /api/v1/reference-review/history": fixture("review:history"),
    "GET /api/admin/accounts": fixture("admin:accounts"),
    "GET /api/admin/audit": fixture("admin:audit"),
    "GET /api/admin/staff": fixture("admin:staff"),
    "GET /api/admin/roles": fixture("admin:roles"),
  };
}

/** Scripted server: exact path first, then the longest pattern with ":id" segments. Every call is recorded. */
export function server(role: string, overrides: Record<string, Reply> = {}) {
  const routes: Record<string, Reply> = { ...defaults(role), ...overrides };
  const calls: Call[] = [];
  const find = (key: string) => key in routes ? key : Object.keys(routes).filter(route => route.includes(":id"))
    .sort((a, b) => b.length - a.length)
    .find(route => new RegExp("^" + route.replace(/:id/g, "[^/]+") + "$").test(key));
  vi.stubGlobal("fetch", vi.fn(async (input: string, init: RequestInit = {}) => {
    const url = String(input), path = url.split("?")[0], method = init.method || "GET";
    const body = typeof init.body === "string" ? JSON.parse(init.body) : init.body;
    const call = { method, path, url, body };
    calls.push(call);
    const route = find(`${method} ${path}`);
    let reply: Json = route ? routes[route] : http(404, "Không tìm thấy " + path);
    if (typeof reply === "function") reply = await reply(call);
    if (reply instanceof Error) throw reply;
    if (init.signal?.aborted) throw new DOMException("Aborted", "AbortError");
    const { status, body: data } = reply instanceof Http ? reply : new Http(200, reply);
    return { ok: status < 400, status, json: async () => structuredClone(data) } as Response;
  }));
  return { calls, set: (key: string, reply: Reply) => { routes[key] = reply; },
    sent: (method: string, path: string) => calls.filter(call => call.method === method && (call.path === path || call.path.endsWith(path))) };
}

/** jsdom lacks these browser APIs; the application only needs them to exist. */
export function browser() {
  sessionStorage.clear(); localStorage.clear();
  vi.stubGlobal("scrollTo", vi.fn());
  Element.prototype.scrollTo = vi.fn() as never;
  Element.prototype.scrollIntoView = vi.fn();
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.open = true; };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.open = false; };
  if (!("PointerEvent" in window)) vi.stubGlobal("PointerEvent", class extends MouseEvent { pointerId = 1; });
  URL.createObjectURL = vi.fn(() => "blob:test"); URL.revokeObjectURL = vi.fn();
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }));
  vi.stubGlobal("IntersectionObserver", class { observe() {} unobserve() {} disconnect() {} });
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
}

/** Renders the whole application at a path as the given role ("" = signed out). */
export async function open(path: string | { pathname: string; state?: unknown; search?: string }, role = "patient", overrides: Record<string, Reply> = {}) {
  const api = server(role, overrides);
  const view = render(<MemoryRouter initialEntries={[path as string]}><DemoProvider><App /></DemoProvider></MemoryRouter>);
  await waitFor(() => { if (screen.queryByText("Đang kiểm tra phiên")) throw new Error("session"); });
  return { api, view, user: user() };
}
/** Opens a page on a workflow that already exists on the server. */
export async function openWorkflow(path: string, details: Json, overrides: Record<string, Reply> = {}, role = "patient") {
  sessionStorage.setItem("msa-intake-workflow:" + fixture("me:" + role).account.id, details.review.workflow_id);
  return open(path, role, { [`GET ${WORKFLOW}:id/details`]: details, ...overrides });
}
export const text = () => document.body.textContent || "";
export const button = (name: string | RegExp) => screen.findByRole("button", { name });
