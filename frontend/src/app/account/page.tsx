"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { api, ApiError, type Consent, type User } from "@/lib/api";

const OPTIONAL_CONSENTS: { type: Consent["consent_type"]; label: string; help: string }[] = [
  {
    type: "cv_processing",
    label: "Analyse my CV",
    help: "Lets the agent read your CV to build your profile. You review every fact before it is used.",
  },
  {
    type: "gmail_access",
    label: "Read my recruitment emails",
    help: "Read-only access to emails from companies you applied to. The agent never sends email.",
  },
];

export default function AccountPage() {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [consents, setConsents] = useState<Record<string, boolean>>({});
  const [error, setError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.me(), api.consents()])
      .then(([me, list]) => {
        if (cancelled) return;
        setUser(me);
        setConsents(Object.fromEntries(list.map((c) => [c.consent_type, c.granted])));
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 401) router.replace("/login");
        else setError("Could not load your account.");
      });
    return () => {
      cancelled = true;
    };
  }, [router]);

  async function toggle(type: Consent["consent_type"], granted: boolean) {
    setError(null);
    try {
      await api.setConsent(type, granted);
      setConsents((prev) => ({ ...prev, [type]: granted }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save your choice.");
    }
  }

  async function downloadExport() {
    const data = await api.exportData();
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "my-career-agent-data.json";
    a.click();
    URL.revokeObjectURL(url);
  }

  async function onDelete(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const password = String(new FormData(e.currentTarget).get("password"));
    setDeleting(true);
    setError(null);
    try {
      await api.deleteAccount(password);
      router.replace("/");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not delete your account.");
    } finally {
      setDeleting(false);
    }
  }

  async function logout() {
    await api.logout();
    router.replace("/login");
  }

  if (!user) return <p className="muted">{error ?? "Loading..."}</p>;

  return (
    <>
      <h1>Your account</h1>
      <p className="muted">Signed in as {user.email}</p>

      <section>
        <h2>Permissions</h2>
        <p className="muted">You can change these at any time.</p>
        {OPTIONAL_CONSENTS.map((c) => (
          <label key={c.type} className="inline">
            <input
              type="checkbox"
              checked={consents[c.type] ?? false}
              onChange={(e) => void toggle(c.type, e.target.checked)}
            />
            <span>
              <strong>{c.label}</strong>
              <br />
              <span className="muted">{c.help}</span>
            </span>
          </label>
        ))}
      </section>

      <section>
        <h2>Your data</h2>
        <div className="actions">
          <button className="secondary" onClick={() => void downloadExport()}>
            Download my data
          </button>
          <button className="secondary" onClick={() => void logout()}>
            Sign out
          </button>
        </div>
      </section>

      <section>
        <h2>Delete account</h2>
        <p className="muted">
          This permanently deletes your account, your files and your history. It cannot be undone.
        </p>
        <form onSubmit={onDelete}>
          <label>
            Confirm with your password
            <input type="password" name="password" autoComplete="current-password" required />
          </label>
          <button type="submit" className="danger" disabled={deleting}>
            {deleting ? "Deleting..." : "Delete my account"}
          </button>
        </form>
      </section>

      {error && <p className="error">{error}</p>}
    </>
  );
}
