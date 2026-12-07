export type User = {
  id: string;
  email: string;
  language: string;
  created_at: string;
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
  ) {
    super(message);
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
    try {
      const body = await res.json();
      if (typeof body.detail === "string") message = body.detail;
      else if (Array.isArray(body.detail)) message = body.detail.map((d: { msg: string }) => d.msg).join(". ");
    } catch {
      // keep the default message
    }
    throw new ApiError(res.status, message);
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
};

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
