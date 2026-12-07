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

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`/api${path}`, {
    ...init,
    headers: { "content-type": "application/json", ...init.headers },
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
};
