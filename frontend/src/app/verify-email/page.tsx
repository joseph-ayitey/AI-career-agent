"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export default function VerifyEmailPage() {
  const { t } = useI18n();
  const [state, setState] = useState<"checking" | "done" | "failed">("checking");

  useEffect(() => {
    const token = new URLSearchParams(window.location.search).get("token") ?? "";
    api
      .verifyEmail(token)
      .then(() => setState("done"))
      // A second check of the same link (React runs effects twice in development) fails
      // because the link is single use: keep the first success.
      .catch(() => setState((s) => (s === "done" ? s : "failed")));
  }, []);

  return (
    <>
      <h1>{t("auth.verifyTitle")}</h1>
      {state === "checking" && <p className="muted">{t("common.loading")}</p>}
      {state === "done" && (
        <p className="notice">
          {t("auth.verifyDone")} <Link href="/profile">{t("auth.continue")}</Link>
        </p>
      )}
      {state === "failed" && (
        <p className="error" role="alert">
          {t("auth.linkInvalid")} {t("auth.verifyResendHint")}
        </p>
      )}
    </>
  );
}
