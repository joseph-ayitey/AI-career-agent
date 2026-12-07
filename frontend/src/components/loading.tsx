"use client";

import { useI18n } from "@/lib/i18n";

export function Loading() {
  const { t } = useI18n();
  return <p className="muted">{t("common.loading")}</p>;
}
