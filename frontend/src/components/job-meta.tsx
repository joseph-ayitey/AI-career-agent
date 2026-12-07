"use client";

import type { Job } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

export function JobMeta({ job }: { job: Job }) {
  const { t } = useI18n();
  const bits = [
    job.company,
    job.location,
    job.work_mode ? t(`prefs.${job.work_mode}`) : null,
    job.contract_type ? t(`prefs.${job.contract_type}`) : null,
    job.posted_at ? t("jobs.posted", { date: formatDate(job.posted_at) }) : null,
  ].filter(Boolean);
  return <p className="muted job-meta">{bits.join(" · ")}</p>;
}
