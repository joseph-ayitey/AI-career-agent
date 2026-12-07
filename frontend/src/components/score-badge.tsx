"use client";

import { useI18n } from "@/lib/i18n";

export function ScoreBadge({ score }: { score: number | null }) {
  const { t } = useI18n();
  if (score === null) return <span className="score">–</span>;
  const level = score >= 70 ? "high" : score >= 45 ? "mid" : "low";
  return (
    <span className={`score score-${level}`} aria-label={t("jobs.scoreLabel", { score })}>
      {score}
    </span>
  );
}
