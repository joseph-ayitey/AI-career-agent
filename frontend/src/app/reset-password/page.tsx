"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { api, ApiError } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export default function ResetPasswordPage() {
  const router = useRouter();
  const { t, adoptAccountLang } = useI18n();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const password = String(form.get("password"));
    if (password !== String(form.get("repeat"))) {
      setError(t("auth.passwordsDiffer"));
      return;
    }
    // Read from the address bar at submit time, so the page needs no Suspense boundary.
    const token = new URLSearchParams(window.location.search).get("token") ?? "";
    setBusy(true);
    setError(null);
    try {
      const user = await api.resetPassword(token, password);
      adoptAccountLang(user.language);
      router.push("/profile");
    } catch (err) {
      if (err instanceof ApiError && err.code === "invalid_token") setError(t("auth.linkInvalid"));
      else if (err instanceof ApiError && err.status === 422) setError(t("auth.passwordTooShort"));
      else setError(t("common.error"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <h1>{t("auth.resetTitle")}</h1>
      <form onSubmit={onSubmit}>
        <label>
          {t("auth.newPassword")}
          <input type="password" name="password" autoComplete="new-password" minLength={12} required />
        </label>
        <label>
          {t("auth.repeatPassword")}
          <input type="password" name="repeat" autoComplete="new-password" minLength={12} required />
        </label>
        <p className="muted hint no-top">{t("auth.passwordHint")}</p>
        {error && (
          <p className="error" role="alert">
            {error} {error === t("auth.linkInvalid") && <Link href="/forgot-password">{t("auth.newLink")}</Link>}
          </p>
        )}
        <button type="submit" disabled={busy}>
          {t("auth.resetSubmit")}
        </button>
      </form>
    </>
  );
}
