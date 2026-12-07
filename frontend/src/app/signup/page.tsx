"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { api, ApiError } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { LANGUAGES } from "@/lib/messages";

export default function SignupPage() {
  const router = useRouter();
  const { t, lang, setLang } = useI18n();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setBusy(true);
    setError(null);
    try {
      await api.signup({
        email: String(form.get("email")),
        password: String(form.get("password")),
        language: lang,
        accept_terms: form.get("accept_terms") === "on",
      });
      router.push("/profile/cv");
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) setError(t("signup.exists"));
      else if (err instanceof ApiError && err.status === 422) setError(t("common.invalid"));
      else if (err instanceof ApiError && err.status === 429) setError(t("auth.tooMany"));
      else setError(t("common.error"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <h1>{t("signup.title")}</h1>
      <form onSubmit={onSubmit}>
        <label>
          {t("auth.email")}
          <input type="email" name="email" autoComplete="email" required />
        </label>
        <label>
          {t("signup.password")}
          <input type="password" name="password" autoComplete="new-password" minLength={12} required />
        </label>
        <label>
          {t("signup.language")}
          {/* Choosing here also switches the page, so people see the app in their language at once. */}
          <select name="language" value={lang} onChange={(e) => setLang(e.target.value as typeof lang)}>
            {LANGUAGES.map((l) => (
              <option key={l.code} value={l.code}>
                {l.label}
              </option>
            ))}
          </select>
        </label>
        <label className="inline">
          <input type="checkbox" name="accept_terms" required />
          <span>{t("signup.terms")}</span>
        </label>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <button type="submit" disabled={busy}>
          {busy ? t("signup.busy") : t("signup.submit")}
        </button>
      </form>
      <p className="muted">
        {t("signup.have")} <Link href="/login">{t("signup.toLogin")}</Link>
      </p>
    </>
  );
}
