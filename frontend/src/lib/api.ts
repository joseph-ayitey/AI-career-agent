export type User = {
  id: string;
  email: string;
  language: string;
  created_at: string;
  email_verified: boolean;
};

export type Consent = {
  consent_type: "terms" | "cv_processing" | "gmail_access";
  granted: boolean;
  policy_version: string;
  created_at: string;
};

export type CvStatus = "uploaded" | "processing" | "extracted" | "failed";

export type CvUpload = {
  id: string;
  file_type: "pdf" | "docx";
  status: CvStatus;
  error: string | null;
  created_at: string;
  processed_at: string | null;
};

export type FactType = "role" | "education" | "skill" | "certification" | "language" | "achievement";

export type Fact = {
  id: string;
  parent_id: string | null;
  fact_type: FactType;
  source: "cv" | "manual";
  title: string;
  organisation: string | null;
  description: string | null;
  level: string | null;
  start_date: string | null;
  end_date: string | null;
  is_current: boolean;
  verified: boolean;
};

export type FactFields = Partial<
  Pick<Fact, "title" | "organisation" | "description" | "level" | "start_date" | "end_date" | "is_current">
>;

export type Profile = {
  latest_upload: CvUpload | null;
  facts: Fact[];
  verified_count: number;
  pending_count: number;
  demo_mode: boolean;
};

export type WorkMode = "remote" | "hybrid" | "onsite";
export type ContractType = "permanent" | "temporary" | "freelance" | "internship" | "part_time";

export type Preferences = {
  target_titles: string[];
  locations: string[];
  work_modes: WorkMode[];
  contract_types: ContractType[];
  work_languages: string[];
  min_salary: number | null;
  salary_currency: string;
};

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    /** Structured error detail, when the API sends one: { code, message, ... }. */
    public detail: Record<string, unknown> | null = null,
  ) {
    super(message);
  }

  get code(): string | null {
    return typeof this.detail?.code === "string" ? this.detail.code : null;
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  // FormData sets its own multipart content type; everything else is JSON.
  const isForm = init.body instanceof FormData;
  const res = await fetch(`/api${path}`, {
    ...init,
    headers: isForm ? init.headers : { "content-type": "application/json", ...init.headers },
    credentials: "same-origin",
  });
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    let detail: Record<string, unknown> | null = null;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") message = body.detail;
      else if (Array.isArray(body.detail)) message = body.detail.map((d: { msg: string }) => d.msg).join(". ");
      else if (body.detail && typeof body.detail === "object") {
        detail = body.detail;
        if (typeof body.detail.message === "string") message = body.detail.message;
      }
    } catch {
      // keep the default message
    }
    throw new ApiError(res.status, message, detail);
  }
  return (res.status === 204 ? undefined : await res.json()) as T;
}

export const api = {
  signup: (body: { email: string; password: string; language: string; accept_terms: boolean }) =>
    request<User>("/auth/signup", { method: "POST", body: JSON.stringify(body) }),
  login: (body: { email: string; password: string }) =>
    request<User>("/auth/login", { method: "POST", body: JSON.stringify(body) }),
  logout: () => request<void>("/auth/logout", { method: "POST" }),
  me: () => request<User>("/auth/me"),
  verifyEmail: (token: string) =>
    request<User>("/auth/verify-email", { method: "POST", body: JSON.stringify({ token }) }),
  resendVerification: () => request<{ queued: boolean }>("/auth/resend-verification", { method: "POST" }),
  forgotPassword: (email: string) =>
    request<{ queued: boolean }>("/auth/forgot-password", { method: "POST", body: JSON.stringify({ email }) }),
  resetPassword: (token: string, password: string) =>
    request<User>("/auth/reset-password", { method: "POST", body: JSON.stringify({ token, password }) }),
  changePassword: (current_password: string, new_password: string) =>
    request<User>("/account/password", {
      method: "PUT",
      body: JSON.stringify({ current_password, new_password }),
    }),
  consents: () => request<Consent[]>("/account/consents"),
  setConsent: (consent_type: Consent["consent_type"], granted: boolean) =>
    request<Consent>("/account/consents", {
      method: "POST",
      body: JSON.stringify({ consent_type, granted }),
    }),
  exportData: () => request<unknown>("/account/export"),
  setLanguage: (language: string) =>
    request<User>("/account/language", { method: "PUT", body: JSON.stringify({ language }) }),
  deleteAccount: (password: string) =>
    request<void>("/account/delete", { method: "POST", body: JSON.stringify({ password }) }),

  // Profile (F1)
  uploadCv: (file: File) => {
    const body = new FormData();
    body.append("file", file);
    return request<CvUpload>("/profile/cv", { method: "POST", body });
  },
  cvUpload: (id: string) => request<CvUpload>(`/profile/cv/${id}`),
  profile: () => request<Profile>("/profile"),
  addFact: (body: FactFields & { fact_type: FactType; title: string; parent_id?: string | null }) =>
    request<Fact>("/profile/facts", { method: "POST", body: JSON.stringify(body) }),
  updateFact: (id: string, body: FactFields & { verified?: boolean }) =>
    request<Fact>(`/profile/facts/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteFact: (id: string) => request<void>(`/profile/facts/${id}`, { method: "DELETE" }),
  preferences: () => request<Preferences>("/profile/preferences"),
  savePreferences: (body: Preferences) =>
    request<Preferences>("/profile/preferences", { method: "PUT", body: JSON.stringify(body) }),
  contact: () => request<Contact>("/profile/contact"),
  saveContact: (body: Contact) =>
    request<Contact>("/profile/contact", { method: "PUT", body: JSON.stringify(body) }),

  // Jobs and matches (F2, F3)
  matches: (showDismissed = false) =>
    request<MatchesResponse>(`/jobs/matches${showDismissed ? "?show_dismissed=true" : ""}`),
  refreshMatches: () => request<{ queued: boolean }>("/jobs/matches/refresh", { method: "POST" }),
  matchFeedback: (id: string, feedback: "good" | "wrong" | null, note?: string) =>
    request<{ feedback: string | null }>(`/jobs/matches/${id}/feedback`, {
      method: "POST",
      body: JSON.stringify({ feedback, note: note ?? null }),
    }),
  dismissMatch: (id: string, dismissed: boolean) =>
    request<{ dismissed: boolean }>(`/jobs/matches/${id}/dismiss?dismissed=${dismissed}`, { method: "POST" }),
  importJob: (body: { text?: string; url?: string }) =>
    request<JobImport>("/jobs/import", { method: "POST", body: JSON.stringify(body) }),
  jobImport: (id: string) => request<JobImport>(`/jobs/import/${id}`),
  job: (id: string) => request<JobDetail>(`/jobs/${id}`),
  sources: () => request<JobSourceInfo[]>("/jobs/sources"),

  // Applications, pack and documents (F4, F5, F6)
  applications: () => request<Application[]>("/applications"),
  applicationStats: () => request<PilotStats>("/applications/stats"),
  saveJob: (jobId: string) =>
    request<Application>("/applications", { method: "POST", body: JSON.stringify({ job_id: jobId }) }),
  pack: (id: string) => request<Pack>(`/applications/${id}`),
  updateApplication: (id: string, body: { status?: AppStatus; notes?: string; force?: boolean }) =>
    request<Application>(`/applications/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteApplication: (id: string) => request<void>(`/applications/${id}`, { method: "DELETE" }),
  generateDocuments: (id: string, language: string | null) =>
    request<{ cv_id: string; letter_id: string }>(`/applications/${id}/documents`, {
      method: "POST",
      body: JSON.stringify({ language }),
    }),
  document: (id: string) => request<Doc>(`/documents/${id}`),
  editBlock: (id: string, index: number, text: string) =>
    request<Doc>(`/documents/${id}/blocks/${index}`, { method: "PATCH", body: JSON.stringify({ text }) }),
  removeBlock: (id: string, index: number) =>
    request<Doc>(`/documents/${id}/blocks/${index}`, { method: "DELETE" }),
  recheck: (id: string) => request<{ queued: boolean }>(`/documents/${id}/recheck`, { method: "POST" }),
  exportDocument: (id: string) => request<Doc>(`/documents/${id}/export`, { method: "POST" }),
  newVersion: (id: string) => request<Doc>(`/documents/${id}/new-version`, { method: "POST" }),
  setEditLevel: (id: string, edit_level: EditLevel | null) =>
    request<Doc>(`/documents/${id}`, { method: "PATCH", body: JSON.stringify({ edit_level }) }),
  downloadUrl: (id: string, format: "pdf" | "docx") => `/api/documents/${id}/download?format=${format}`,
  addQuestions: (id: string, questions: string[]) =>
    request<Question[]>(`/applications/${id}/questions`, {
      method: "POST",
      body: JSON.stringify({ questions }),
    }),
  draftAnswers: (id: string) =>
    request<{ queued: boolean }>(`/applications/${id}/questions/draft`, { method: "POST" }),
  editAnswer: (qid: number, answer: string) =>
    request<Question>(`/questions/${qid}`, { method: "PATCH", body: JSON.stringify({ answer }) }),
  deleteQuestion: (qid: number) => request<void>(`/questions/${qid}`, { method: "DELETE" }),

  // Gmail (F7)
  gmailStatus: () => request<GmailStatus>("/gmail/status"),
  gmailConnect: () => request<{ url: string }>("/gmail/connect", { method: "POST" }),
  gmailConnectDemo: () => request<{ queued: boolean }>("/gmail/connect-demo", { method: "POST" }),
  gmailSync: () => request<{ queued: boolean }>("/gmail/sync", { method: "POST" }),
  gmailDisconnect: () => request<void>("/gmail", { method: "DELETE" }),
  emails: () => request<EmailItem[]>("/emails"),

  // Approve-and-send
  outbox: (applicationId?: string) =>
    request<Outgoing[]>(`/outbox${applicationId ? `?application_id=${applicationId}` : ""}`),
  startReply: (emailId: string) => request<Outgoing>(`/emails/${emailId}/reply`, { method: "POST" }),
  startApplicationEmail: (appId: string) =>
    request<Outgoing>(`/applications/${appId}/email`, { method: "POST" }),
  editOutgoing: (id: string, body: Partial<Pick<Outgoing, "to_address" | "subject" | "body">>) =>
    request<Outgoing>(`/outbox/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  sendOutgoing: (id: string, force = false) =>
    request<{ queued: boolean }>(`/outbox/${id}/send`, {
      method: "POST",
      body: JSON.stringify({ confirm: true, force }),
    }),
  deleteOutgoing: (id: string) => request<void>(`/outbox/${id}`, { method: "DELETE" }),
  emailStats: () => request<{ sorted: number; corrected: number; correction_rate: number | null }>("/emails/stats"),
  correctEmail: (id: string, category: EmailCategory) =>
    request<EmailItem>(`/emails/${id}`, { method: "PATCH", body: JSON.stringify({ category }) }),
  answerSuggestion: (id: string, accept: boolean) =>
    request<EmailItem>(`/emails/${id}/suggestion`, { method: "POST", body: JSON.stringify({ accept }) }),
};

export type Contact = {
  full_name: string | null;
  email: string | null;
  phone: string | null;
  city: string | null;
  links: string[];
};

export type JobLink = { source_id: string; url: string | null; apply_url: string | null };

export type Job = {
  id: string;
  title: string;
  company: string;
  location: string | null;
  work_mode: WorkMode | null;
  contract_type: ContractType | null;
  language: string | null;
  posted_at: string | null;
  closed: boolean;
  manual: boolean;
  links: JobLink[];
};

export type JobDetail = Job & { description: string; apply_emails: string[] };

export type Requirement = {
  requirement: string;
  essential: boolean;
  status: "met" | "partial" | "missing";
  explanation: string;
  fact_ids: string[];
};

export type Match = {
  id: string;
  job: Job;
  score: number | null;
  similarity: number;
  summary: string | null;
  requirements: Requirement[];
  deal_breakers: string[];
  essential_missing: boolean;
  feedback: "good" | "wrong" | null;
  feedback_note: string | null;
  dismissed: boolean;
  outdated: boolean;
  application_id: string | null;
  application_status: AppStatus | null;
};

export type MatchRun = {
  status: string;
  at: string;
  candidates?: number;
  dropped_by_filter?: number;
  shortlisted?: number;
  assessed?: number;
  failed?: number;
  cost_usd?: string;
};

export type MatchesResponse = { matches: Match[]; last_run: MatchRun | null; unassessed: number };

export type JobImport = { id: string; status: "pending" | "done" | "failed"; error: string | null; job_id: string | null };

export type JobSourceInfo = {
  id: string;
  kind: string;
  name: string;
  enabled: boolean;
  last_run_at: string | null;
  last_error: string | null;
  last_count: number | null;
};

export const APP_STATUSES = [
  "saved",
  "preparing",
  "applied",
  "response",
  "interview",
  "offer",
  "rejected",
  "withdrawn",
] as const;
export type AppStatus = (typeof APP_STATUSES)[number];

export type Application = {
  id: string;
  status: AppStatus;
  notes: string | null;
  applied_at: string | null;
  created_at: string;
  updated_at: string;
  job: Job;
  pending_suggestions: number;
};

export type Block = {
  kind: "name" | "heading" | "line" | "role" | "paragraph" | "bullet";
  text: string;
  checked: boolean;
  source: "writer" | "fact" | "contact" | "label";
  fact_ids: string[];
};

export type Claim = {
  block_index: number;
  sentence_index: number;
  text: string;
  fact_ids: string[];
  status: "supported" | "unsupported";
  reason: string | null;
};

export type DocStatus = "generating" | "checking" | "needs_fixes" | "ready" | "exported" | "failed";
export type EditLevel = "none" | "light" | "heavy";

export type Doc = {
  id: string;
  kind: "cv" | "cover_letter";
  version: number;
  language: string;
  status: DocStatus;
  error: string | null;
  blocks: Block[];
  claims: Claim[];
  exported_at: string | null;
  edit_level: EditLevel | null;
  created_at: string;
};

export type Question = {
  id: number;
  question: string;
  sensitive_category: string | null;
  answer: string | null;
  fact_ids: string[];
  state: "pending" | "drafted" | "no_facts" | "sensitive" | "edited" | "failed";
};

export type Pack = {
  application: Application;
  job: JobDetail;
  documents: Doc[];
  versions: { id: string; kind: string; version: number; status: DocStatus; created_at: string }[];
  questions: Question[];
  events: { from_status: string | null; to_status: AppStatus; source: string; created_at: string }[];
  emails: { id: string; subject: string; sender: string; category: EmailCategory; received_at: string | null }[];
  has_verified_facts: boolean;
};

export type PilotStats = {
  by_status: Partial<Record<AppStatus, number>>;
  applications_sent: number;
  responses: number;
  interviews: number;
  response_rate: number | null;
  interview_rate: number | null;
};

export const EMAIL_CATEGORIES = [
  "acknowledgement",
  "rejection",
  "interview_invite",
  "information_request",
  "recruiter_outreach",
  "other",
] as const;
export type EmailCategory = (typeof EMAIL_CATEGORIES)[number];

export type EmailItem = {
  id: string;
  sender: string;
  subject: string;
  snippet: string;
  received_at: string | null;
  category: EmailCategory;
  model_category: EmailCategory;
  corrected: boolean;
  application_id: string | null;
  application_label: string | null;
  application_status: AppStatus | null;
  suggested_status: AppStatus | null;
  suggestion_state: "pending" | "accepted" | "dismissed" | "outdated" | null;
  draft_reply: string | null;
};

export type GmailStatus = {
  connected: boolean;
  demo: boolean;
  google_email: string | null;
  last_sync_at: string | null;
  last_error: string | null;
  google_available: boolean;
  demo_available: boolean;
  consent: boolean;
  can_send: boolean;
  send_available: boolean;
};

export type OutgoingStatus = "draft" | "queued" | "sent" | "failed";

export type Outgoing = {
  id: string;
  kind: "reply" | "application";
  application_id: string | null;
  reply_to_email_id: string | null;
  to_address: string;
  subject: string;
  body: string;
  attachments: { id: string; kind: "cv" | "cover_letter"; version: number }[];
  status: OutgoingStatus;
  error: string | null;
  approved_at: string | null;
  sent_at: string | null;
};

/** Codes the outbox can refuse with (translated as outbox.error.<code>). */
export const OUTBOX_ERRORS = [
  "export_first",
  "no_address",
  "already_sent",
  "cannot_send",
  "bad_address",
  "placeholders",
  "daily_limit",
  "attachment_missing",
  "send_failed",
  "send_not_allowed",
] as const;
export type OutboxError = (typeof OUTBOX_ERRORS)[number];

/** Failure codes the worker can record on a CV upload (translated as cvError.<code>). */
export const CV_ERROR_CODES = [
  "unreadable_file",
  "no_text_found",
  "encrypted_file",
  "cv_too_long",
  "llm_invalid_output",
  "llm_refused",
  "llm_not_configured",
  "llm_unavailable",
  "error",
] as const;

export type CvErrorCode = (typeof CV_ERROR_CODES)[number];

export function cvErrorCode(code: string | null): CvErrorCode {
  return (CV_ERROR_CODES as readonly string[]).includes(code ?? "") ? (code as CvErrorCode) : "error";
}
