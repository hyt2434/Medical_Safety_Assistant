import type { RoleCode } from "./access";

export class ApiError extends Error {
  constructor(public status: number, message: string, public code?: string) {
    super(message);
  }
}

/** The client stopped waiting: the user cancelled, or the response took longer than timeoutMs. */
export class RequestStopped extends Error {
  constructor(public reason: "cancelled" | "timeout") { super(reason); this.name = "RequestStopped"; }
}

let authGeneration = 0;
export function invalidateRequests() { authGeneration++; }

export async function api<T>(path: string, { timeoutMs, ...init }: RequestInit & { timeoutMs?: number } = {}): Promise<T> {
  // Stopping only ends the wait in this tab: a request the server already accepted may still finish,
  // so callers reload the saved state instead of replaying anything.
  const generation = authGeneration;
  const controller = new AbortController();
  let timedOut = false;
  const onAbort = () => controller.abort();
  if (init.signal?.aborted) controller.abort();
  init.signal?.addEventListener("abort", onAbort);
  const timer = timeoutMs ? setTimeout(() => { timedOut = true; controller.abort(); }, timeoutMs) : undefined;
  let response: Response;
  let body;
  try {
    response = await fetch(path, {
      ...init,
      signal: controller.signal,
      credentials: "include",
      headers: { ...(init.body && !(init.body instanceof FormData) ? { "Content-Type": "application/json" } : {}), ...init.headers },
    });
    body = response.status === 204 ? null : await response.json().catch(() => null);
    if (controller.signal.aborted) throw new RequestStopped(timedOut ? "timeout" : "cancelled");
    if (generation !== authGeneration) throw new RequestStopped("cancelled");
  } catch (reason) {
    if (controller.signal.aborted) throw new RequestStopped(timedOut ? "timeout" : "cancelled");
    throw reason;
  } finally {
    clearTimeout(timer);
    init.signal?.removeEventListener("abort", onAbort);
  }
  if (!response.ok) {
    if (response.status === 401 && path !== "/api/auth/login" && path !== "/api/auth/me")
      window.dispatchEvent(new Event("auth:expired"));
    if (response.status === 403 && path !== "/api/auth/me") window.dispatchEvent(new Event("auth:refresh"));
    throw new ApiError(response.status, body?.error?.message || body?.detail || "Không thể thực hiện yêu cầu", body?.error?.code || body?.code);
  }
  return body as T;
}

export type MedicationFields = {
  name_raw?: string | null; strength_raw?: string | null; dosage_form_raw?: string | null;
  dose_raw?: string | null; instructions_raw?: string | null; evidence_text?: string;
  administrations?: { timing_raw?: string | null; dose_raw?: string | null; timing_slots_raw?: string[] }[];
  [key: string]: unknown;
};
export type CatalogProduct = {
  id: string; dataset_build: string; source_medication_id: string; brand_name: string; dosage_form: string | null;
  manufacturer?: string | null; registration_token?: string | null;
  components?: { ingredient_text_raw: string; ingredient_name_raw?: string | null }[];
};
export type IntakeEntry = { entry_version_id: string; item_id?: string; confirmed: boolean; medication: MedicationFields };
/** Optional, additive UI hints from the chat service; the assistant text stays complete without them. */
export type DisplayBlock = {
  type: "warning" | "chips" | "medication_card" | "sources" | string;
  level?: "emergency" | "caution" | string; text?: string; options?: string[]; items?: string[]; [key: string]: unknown;
};
export type IntakeReview = {
  workflow_id: string; revision: number; state: string; assistant_message: string; entries: IntakeEntry[];
  route?: string | null; display_blocks?: DisplayBlock[];
  missing_blockers?: { question: string }[]; error_code?: string | null;
  assessment_id?: string | null; snapshot_id?: string | null;
  qa_results?: { text: string; status: string; coverage: string; limitations: string[]; evidence_refs: unknown[]; candidates?: unknown[] }[];
  identification_results?: { core_match_status?: string; candidates?: unknown[]; [key: string]: unknown }[];
};
export type EntrySource = { input_source: string; selected_product: {
  medication_id: string; dataset_build: string; source_medication_id: string; brand_name: string; dosage_form?: string | null; registration_token?: string | null;
} | null };
/** A stored Module 3 finding. "medicines" is display data added by the API; severity and evidence are unchanged. */
export type SafetyFinding = {
  id?: string; finding_type: string; severity: string; source_severity?: string | null; explanation: string; evidence: unknown;
  medicines?: { entry_version_id: string; name?: string | null; ingredient?: string | null; source_name?: string | null }[];
};
export type IntakeDetails = {
  pending_turn?: string | null;
  pending_message?: { text: string; revision: number } | null;
  turn?: { key: string; status: "completed" | "pending" | "unknown"; workflow_id?: string | null;
    revision?: number | null; error_code?: string | null; text?: string | null } | null;
  review: IntakeReview; conversation_id: string;
  messages: { id: string; role: string; text_content: string | null; input_source: string; display_blocks?: DisplayBlock[] }[];
  entry_sources: Record<string, EntrySource>;
  assessment: { execution_status: string; profile_changed?: boolean; check_results: Record<string, {
    execution: string; coverage: string; limitations?: string[];
    pair_results?: { entry_version_ids: string[]; status: string }[];
  }>; findings: SafetyFinding[] } | null;
};
/** A part of the transcript to check; options are registered names that sound similar and are never applied by themselves. */
export type VoiceHint = { kind: "NAME" | "COMMAND"; heard: string; in_catalog: boolean; options: string[]; other_strengths?: Record<string, string[]> };
export type VoicePreview = { workflow_id: string; revision: number; error_code: string | null; retry_allowed: boolean;
  hints?: VoiceHint[]; emergency_text?: string | null;
  draft: { draft_id: string; raw_transcript: string; text: string; confidence_score: number | null; language: string; unsure_numbers?: string[] } | null };


export type HcpProvider = { id: string; full_name: string };
export type ReviewOutcome = { id: string; decision: string; notes: string; reviewed_at: string };
export type HcpRecord = {
  id: string; case_type: string; status: string; created_at: string; schedule_id: string | null;
  latest_outcome?: ReviewOutcome | null; schedule?: MedicationSchedule | null;
  assessment?: { check_results: Record<string, unknown>; execution_status: string } | null;
  medications?: { id: string; medication_fields: MedicationFields }[];
  findings?: { id: string; finding_type: string; severity: string; explanation: string; medicines: (string | null)[] }[];
  messages?: { id: string; sender_user_id: string; content: string; sent_at: string }[];
  outcomes?: ReviewOutcome[];
};
export type MedicationSchedule = { id: string; entry_version_id: string; item_id: string; name: string; timezone: string;
  schedule_details: { times: string[]; dose_raw: string }; verification_status: string;
  reminder_enabled: boolean; review_decision?: string | null; pending_proposal?: MedicationSchedule };
export type DoseOccurrence = { schedule_id: string; name: string; time: string; dose_raw?: string | null; scheduled_for: string;
  status: 'PENDING' | 'TAKEN' | 'MISSED' | 'SKIPPED'; record_id: string | null; due: boolean; reminder_enabled: boolean };
export type Adherence = { taken: number; total_due: number; rate: number | null; days: number };
const json = (method: string, body?: unknown): RequestInit => ({ method, ...(body === undefined ? {} : {body: JSON.stringify(body)}) });
export type HealthCategory = 'conditions' | 'allergies' | 'medication_use' | 'adverse_reactions' | 'lifestyle' | 'measurements';
export type HealthItem = { text: string; source: 'SELF' | 'CLINICIAN' | 'DOCUMENT'; uncertain: boolean;
  use_status?: 'CURRENT' | 'DISCONTINUED' | 'UNKNOWN'; start_date?: string | null; end_date?: string | null };
export type HealthRecord = { state: 'KNOWN' | 'NONE_REPORTED' | 'UNKNOWN' | 'NOT_PROVIDED'; items: HealthItem[];
  version: string | null; updated_at: string | null };
export type HealthProfile = Record<HealthCategory, HealthRecord>;
export const profileApi = {
  get: () => api<HealthProfile>('/api/v1/profile'),
  save: (category: HealthCategory, body: { state: string; items: HealthItem[]; version: string | null; confirm: true }) =>
    api<HealthRecord>('/api/v1/profile/'+category,json('PUT',body)),
};
export type CabinetBody = { name: string; expires_on: string | null; use_status: 'CURRENT' | 'DISCONTINUED' | 'UNKNOWN';
  product_id: string | null };
export type CabinetItem = CabinetBody & { id: string; product_name: string | null; manufacturer: string | null;
  expiry_status: 'EXPIRED' | 'EXPIRING' | 'VALID' | 'UNKNOWN' };
export const cabinetApi = {
  list: () => api<{items: CabinetItem[]}>('/api/v1/cabinet'),
  add: (body: CabinetBody) => api<CabinetItem>('/api/v1/cabinet',json('POST',body)),
  update: (id: string, body: CabinetBody) => api<CabinetItem>('/api/v1/cabinet/'+id,json('PUT',body)),
  remove: (id: string) => api<void>('/api/v1/cabinet/'+id,{method:'DELETE'}),
};
export type HistoryItem = { kind: 'MEDICATION' | 'ASSESSMENT' | 'REVIEW'; id: string; at: string; names: string[]; status: string;
  outdated: boolean; finding_count: number | null; severity: string | null; notes: string | null; case_type: string | null; assessment_id: string | null; coverage: string | null;
  profile_changed: boolean };
export type HistoryPage = { items: HistoryItem[]; total: number; page: number; page_size: number };
export type MedicationVersions = { versions: { id: string; confirmed_at: string; outdated: boolean; name: string | null;
  strength: string | null; dose: string | null; instructions: string | null }[] };
export type AssessmentHistory = { id: string; at: string; status: string; names: string[]; outdated: boolean; profile_changed: boolean;
  checks: Record<string, { execution: string; coverage: string; limitations: string[] }>;
  findings: { id: string; finding_type: string; severity: string; source_severity: string | null; explanation: string; names: string[] }[];
  reviews: { id: string; case_type: string; status: string; created_at: string; decision: string | null; notes: string | null; reviewed_at: string | null }[] };
export const historyApi = {
  list: (filters: Record<string, string>) =>
    api<HistoryPage>('/api/v1/history?'+new URLSearchParams(Object.entries(filters).filter(([, value]) => value))),
  medication: (id: string) => api<MedicationVersions>('/api/v1/history/medications/'+id),
  assessment: (id: string) => api<AssessmentHistory>('/api/v1/history/assessments/'+id),
};
export type SummaryContent = { as_of: string; gaps: string[]; sections: { key: string; title: string; lines: string[] }[] };
export type Summary = SummaryContent & { id: string; version: number; confirmed_at: string };
export type SummaryDraft = SummaryContent & { workflow_id: string; draft_revision: number; digest: string; generated_at: string };
export type SummaryOverview = { latest: Summary | null; outdated: boolean; versions: { id: string; version: number; confirmed_at: string }[] };
export const summaryApi = {
  overview: () => api<SummaryOverview>('/api/v1/summaries'),
  get: (id: string) => api<Summary>('/api/v1/summaries/'+id),
  draft: () => api<SummaryDraft>('/api/v1/summaries/draft',{method:'POST'}),
  confirm: (body: Pick<SummaryDraft, 'workflow_id' | 'draft_revision' | 'digest'> & { request_key: string; confirm: true }) =>
    api<Summary>('/api/v1/summaries/confirm',json('POST',body)),
};
export type SummaryShare = { id: string; hcp_id: string; hcp_name: string | null; summary_id: string; version: number; sections: string[];
  granted_at: string; expires_at: string | null; revoked_at: string | null; status: 'ACTIVE' | 'EXPIRED' | 'REVOKED' };
export type SharedPatient = { id: string; full_name: string | null; granted_at: string; expires_at: string | null };
export type SharedSummary = Omit<SummaryContent, 'gaps'>;
export const sharingApi = {
  list: () => api<SummaryShare[]>('/api/v1/summary-shares'),
  share: (body: { summary_id: string; hcp_id: string; sections: string[]; expires_in_days: number | null; consent: true }) =>
    api('/api/v1/summary-shares',json('POST',body)),
  revoke: (id: string) => api('/api/v1/summary-shares/'+id+'/revoke',json('POST')),
  patients: () => api<SharedPatient[]>('/api/v1/hcp/patients'),
  patientSummary: (id: string) => api<SharedSummary>('/api/v1/hcp/patients/'+id+'/summary'),
};
export type StaffMember = { id: string; fullName: string; email: string; accountStatus: 'active' | 'locked'; roles: RoleCode[] };
export type AdminAccount = StaffMember & { permissions: string[] };
export const accountApi = {
  rename: (fullName: string) => api<unknown>('/api/auth/me',json('PATCH',{fullName})),
  changePassword: (currentPassword: string, newPassword: string) => api<unknown>('/api/auth/password',json('POST',{currentPassword,newPassword})),
  staff: () => api<StaffMember[]>('/api/admin/staff'),
  create: (body: { email: string; fullName: string; roleCode: RoleCode }) =>
    api<{ id: string; temporaryPassword: string; accounts: AdminAccount[] }>('/api/admin/accounts',json('POST',body)),
  lock: (id: string, locked: boolean) => api<{ accounts: AdminAccount[] }>('/api/admin/accounts/'+id+'/lock',json('PUT',{locked})),
  resetPassword: (id: string) => api<{ temporaryPassword: string }>('/api/admin/accounts/'+id+'/reset-password',json('POST')),
};
export type TicketStatus = 'OPEN' | 'IN_PROGRESS' | 'AWAITING_USER' | 'RESOLVED' | 'CLOSED';
export type SupportTicket = { id: string; code: string; subject: string; status: TicketStatus; created_at: string; updated_at: string;
  requester: string | null; assignee_id: string | null; assignee: string | null };
export type SupportTicketDetail = SupportTicket & { role: 'REQUESTER' | 'STAFF';
  messages: { id: string; author: string | null; mine: boolean; content: string; created_at: string }[] };
export type SupportAssignments = { tickets: SupportTicket[]; staff: { id: string; full_name: string }[] };
export const supportApi = {
  mine: () => api<SupportTicket[]>('/api/v1/support/tickets'),
  queue: () => api<SupportTicket[]>('/api/v1/support/queue'),
  assignments: () => api<SupportAssignments>('/api/v1/support/assignments'),
  report: (body: { subject: string; description: string }) => api<SupportTicket>('/api/v1/support/tickets',json('POST',body)),
  detail: (id: string) => api<SupportTicketDetail>('/api/v1/support/tickets/'+id),
  reply: (id: string, body: { text: string; status?: TicketStatus }) => api<SupportTicketDetail>('/api/v1/support/tickets/'+id+'/messages',json('POST',body)),
  close: (id: string) => api<SupportTicketDetail>('/api/v1/support/tickets/'+id+'/close',json('POST')),
  assign: (id: string, staff_id: string) => api<SupportTicket>('/api/v1/support/tickets/'+id+'/assignee',json('PUT',{staff_id})),
};
export type ReviewDecision = "ACCEPT" | "REJECT" | "PROPOSE_CORRECTION" | "NEEDS_REVIEW";
export type ReviewSubject = { type: "MEDICATION" | "COMPONENT" | "DDINTER_MAPPING"; id: string; decision: ReviewDecision | null;
  decision_id: string | null; source: { locator: string; sha256: string } };
export type ReferenceDecision = { id: string; subject_type: ReviewSubject["type"]; source_record_id: string; decision: ReviewDecision;
  reason: string; decided_at: string; reviewer: string | null; current_build: boolean;
  brand_name?: string | null; medication_id?: string | null; ingredient?: string | null };
export type ReviewRecordDetail = { dataset_build: string; brand_name: string; dosage_form: string | null; manufacturer: string | null;
  registration: string | null; subject: ReviewSubject; history: ReferenceDecision[];
  components: { name: string; text: string; subject: ReviewSubject;
    mapping: { target_id: string | null; target_name: string | null; subject: ReviewSubject } | null }[] };
type Paged = { total: number; page: number; page_size: number };
const reviewRecord = (id: string) => '/api/v1/reference-review/records/'+encodeURIComponent(id);
export const reviewApi = {
  summary: () => api<{ total: number; unreviewed: number; accepted: number; needs_correction: number; rejected: number }>('/api/v1/reference-review/summary'),
  records: (filter: { q: string; status: string; unmapped: boolean; page: number }) =>
    api<Paged & { records: { id: string; brand_name: string; ingredients: string | null; decision: ReviewDecision | null; unmapped: boolean }[] }>(
      '/api/v1/reference-review/records?'+new URLSearchParams({ q: filter.q, unmapped: String(filter.unmapped), page: String(filter.page), ...(filter.status && { status: filter.status }) })),
  record: (id: string) => api<ReviewRecordDetail>(reviewRecord(id)),
  decide: (id: string, body: { subject_type: string; subject_id: string; decision: ReviewDecision; reason: string; dataset_build: string; seen_decision_id: string | null }) =>
    api<ReviewRecordDetail>(reviewRecord(id)+'/decisions',json('POST',body)),
  history: (page: number) => api<Paged & { decisions: ReferenceDecision[] }>('/api/v1/reference-review/history?page='+page),
};
export const hcpApi = {
  providers: () => api<HcpProvider[]>('/api/v1/hcp/providers'),
  cases: (mine=false) => api<HcpRecord[]>('/api/v1/hcp/cases'+(mine ? '/mine' : '')),
  detail: (id: string) => api<HcpRecord>('/api/v1/hcp/cases/'+id),
  create: (body: {kind: 'SAFETY' | 'SCHEDULE'; assessment_id?: string; schedule_id?: string;
    times?: string[]; dose_raw?: string; hcp_id: string; consent: true}) =>
    api<HcpRecord>('/api/v1/hcp/cases',json('POST',body)),
  withdraw: (id: string) => api<HcpRecord>('/api/v1/hcp/cases/'+id+'/withdraw',json('POST')),
  message: (id: string, text: string) => api('/api/v1/hcp/cases/'+id+'/messages',json('POST',{text})),
  review: (id: string, decision: string, notes: string) => api<ReviewOutcome>('/api/v1/hcp/cases/'+id+'/review',json('POST',{decision,notes})),
};
export const remindersApi = {
  entries: () => api<{id: string; item_id: string; name: string; medication_fields: MedicationFields}[]>('/api/v1/reminders/entries'),
  schedules: () => api<MedicationSchedule[]>('/api/v1/reminders/schedules'),
  create: (body: {entry_version_id: string; times: string[]; dose_raw: string; timezone: string; confirm: true}) =>
    api<MedicationSchedule>('/api/v1/reminders/schedules',json('POST',body)),
  reminder: (id: string, enabled: boolean) => api('/api/v1/reminders/schedules/'+id+'/reminder',json('PUT',{enabled})),
  activate: (id: string) => api('/api/v1/reminders/schedules/'+id+'/activate',json('POST')),
  today: () => api<DoseOccurrence[]>('/api/v1/reminders/today'),
  history: () => api<DoseOccurrence[]>('/api/v1/reminders/history?days=7'),
  adherence: () => api<Adherence>('/api/v1/reminders/adherence?days=7'),
  dose: (dose: DoseOccurrence, status: string) => api('/api/v1/reminders/doses',json('POST',{
    schedule_id: dose.schedule_id, scheduled_for: dose.scheduled_for, status,
    ...(dose.record_id ? {supersedes: dose.record_id} : {}),
  })),
};
