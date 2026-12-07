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

/** Plain-language explanation for each extraction failure code from the API. */
export const CV_ERRORS: Record<string, string> = {
  unreadable_file: "We couldn't open this file. Try saving it again as PDF or Word, then upload it.",
  no_text_found:
    "We couldn't find any text. This usually means the CV is a scan or a photo. Please upload a version made in Word or exported as PDF.",
  encrypted_file: "This PDF is password-protected. Please upload a copy without a password.",
  cv_too_long: "This CV is too long for us to read. Please upload a shorter version (a few pages).",
  llm_invalid_output: "Something went wrong while reading your CV. Please try uploading it again.",
  llm_refused: "We couldn't process this CV. Please check it is a CV and try again.",
  llm_not_configured:
    "CV reading isn't set up on this server yet (missing API key). Please tell the person running the app.",
  llm_unavailable: "The CV reading service is busy right now. Please try again in a few minutes.",
  error: "Something went wrong while reading your CV. Please try again.",
};
