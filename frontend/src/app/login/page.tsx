"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { api, ApiError } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export default function LoginPage() {
  const router = useRouter();
  const { t, adoptAccountLang } = useI18n();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setBusy(true);
    setError(null);
    try {
      const user = await api.login({ email: String(form.get("email")), password: String(form.get("password")) });
      adoptAccountLang(user.language);
      router.push("/profile");
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 401
          ? t("login.wrong")
          : err instanceof ApiError && err.status === 429
            ? t("auth.tooMany")
            : t("common.error"),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <h1>{t("login.title")}</h1>
      <form onSubmit={onSubmit}>
        <label>
          {t("auth.email")}
          <input type="email" name="email" autoComplete="email" required />
        </label>
        <label>
          {t("auth.password")}
          <input type="password" name="password" autoComplete="current-password" required />
        </label>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <button type="submit" disabled={busy}>
          {busy ? t("login.busy") : t("login.submit")}
        </button>
      </form>
      <p className="muted">
        <Link href="/forgot-password">{t("auth.forgot")}</Link>
      </p>
      <p className="muted">
        {t("login.new")} <Link href="/signup">{t("login.toSignup")}</Link>
      </p>
    </>
  );
}
