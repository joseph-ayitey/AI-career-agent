"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { ChangePassword } from "@/components/change-password";
import { api, ApiError, type Consent, type User } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { MessageKey } from "@/lib/messages";

const OPTIONAL_CONSENTS: { type: Consent["consent_type"]; label: MessageKey; help: MessageKey }[] = [
  { type: "cv_processing", label: "account.cvLabel", help: "account.cvHelp" },
  { type: "gmail_access", label: "account.gmailLabel", help: "account.gmailHelp" },
];

export default function AccountPage() {
  const router = useRouter();
  const { t } = useI18n();
  const [user, setUser] = useState<User | null>(null);
  const [consents, setConsents] = useState<Record<string, boolean>>({});
  const [error, setError] = useState<string | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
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
        else setLoadFailed(true);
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
    } catch {
      setError(t("account.saveError"));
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
      setError(err instanceof ApiError && err.status === 401 ? t("account.wrongPassword") : t("common.error"));
    } finally {
      setDeleting(false);
    }
  }

  async function logout() {
    await api.logout();
    router.replace("/login");
  }

  if (!user) return <p className="muted">{loadFailed ? t("account.loadError") : t("common.loading")}</p>;

  return (
    <>
      <h1>{t("account.title")}</h1>
      <p className="muted">{t("account.signedInAs", { email: user.email })}</p>

      <section>
        <h2>{t("account.permissions")}</h2>
        <p className="muted">{t("account.permissionsHint")}</p>
        {OPTIONAL_CONSENTS.map((c) => (
          <label key={c.type} className="inline">
            <input
              type="checkbox"
              checked={consents[c.type] ?? false}
              onChange={(e) => void toggle(c.type, e.target.checked)}
            />
            <span>
              <strong>{t(c.label)}</strong>
              <br />
              <span className="muted">{t(c.help)}</span>
            </span>
          </label>
        ))}
      </section>

      <ChangePassword />

      <section>
        <h2>{t("account.data")}</h2>
        <div className="actions">
          <button className="secondary" onClick={() => void downloadExport()}>
            {t("account.download")}
          </button>
          <button className="secondary" onClick={() => void logout()}>
            {t("account.signOut")}
          </button>
        </div>
      </section>

      <section>
        <h2>{t("account.delete")}</h2>
        <p className="muted">{t("account.deleteHelp")}</p>
        <form onSubmit={onDelete}>
          <label>
            {t("account.deleteConfirm")}
            <input type="password" name="password" autoComplete="current-password" required />
          </label>
          <button type="submit" className="danger" disabled={deleting}>
            {deleting ? t("account.deleting") : t("account.deleteButton")}
          </button>
        </form>
      </section>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </>
  );
}
