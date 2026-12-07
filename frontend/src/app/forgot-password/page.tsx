"use client";

import Link from "next/link";
import { useState } from "react";

import { api, ApiError } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export default function ForgotPasswordPage() {
  const { t } = useI18n();
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setBusy(true);
    setError(null);
    try {
      await api.forgotPassword(String(form.get("email")));
      setSent(true);
    } catch (err) {
      setError(err instanceof ApiError && err.status === 429 ? t("auth.tooMany") : t("common.error"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <h1>{t("auth.forgotTitle")}</h1>
      {sent ? (
        <p className="notice">{t("auth.forgotSent")}</p>
      ) : (
        <form onSubmit={onSubmit}>
          <p className="muted no-top">{t("auth.forgotIntro")}</p>
          <label>
            {t("auth.email")}
            <input type="email" name="email" autoComplete="email" required />
          </label>
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          <button type="submit" disabled={busy}>
            {t("auth.forgotSubmit")}
          </button>
        </form>
      )}
      <p className="muted">
        <Link href="/login">{t("auth.backToLogin")}</Link>
      </p>
    </>
  );
}
