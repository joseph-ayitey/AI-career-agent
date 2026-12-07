"use client";

import Link from "next/link";

import { useI18n } from "@/lib/i18n";

export default function Home() {
  const { t } = useI18n();
  return (
    <>
      <h1>{t("home.title")}</h1>
      <p className="muted">{t("home.intro")}</p>
      <div className="actions">
        <Link className="button" href="/signup">
          {t("home.signup")}
        </Link>
        <Link className="button secondary" href="/login">
          {t("home.login")}
        </Link>
      </div>
    </>
  );
}
