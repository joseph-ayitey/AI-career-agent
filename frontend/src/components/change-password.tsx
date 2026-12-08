"use client";

import { useState } from "react";

import { api, ApiError } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export function ChangePassword() {
  const { t } = useI18n();
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const formEl = e.currentTarget;
    const form = new FormData(formEl);
    const next = String(form.get("new"));
    if (next !== String(form.get("repeat"))) {
      setMessage({ ok: false, text: t("auth.passwordsDiffer") });
      return;
    }
    setBusy(true);
    setMessage(null);
    try {
      await api.changePassword(String(form.get("current")), next);
      formEl.reset();
      setMessage({ ok: true, text: t("auth.passwordChanged") });
    } catch (err) {
      const text =
        err instanceof ApiError && err.status === 401
          ? t("auth.currentWrong")
          : err instanceof ApiError && err.status === 422
            ? t("auth.passwordTooShort")
            : t("common.error");
      setMessage({ ok: false, text });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section>
      <h2>{t("auth.changeTitle")}</h2>
      <form onSubmit={onSubmit}>
        <label>
          {t("auth.currentPassword")}
          <input type="password" name="current" autoComplete="current-password" required />
        </label>
        <label>
          {t("auth.newPassword")}
          <input type="password" name="new" autoComplete="new-password" minLength={12} required />
        </label>
        <label>
          {t("auth.repeatPassword")}
          <input type="password" name="repeat" autoComplete="new-password" minLength={12} required />
        </label>
        <p className="muted hint no-top">{t("auth.changeHint")}</p>
        {message && (
          <p className={message.ok ? "saved" : "error"} role="status">
            {message.text}
          </p>
        )}
        <div className="actions">
          <button type="submit" disabled={busy}>
            {t("auth.changeSubmit")}
          </button>
        </div>
      </form>
    </section>
  );
}
