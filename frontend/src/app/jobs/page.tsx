"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { AddJob } from "@/components/add-job";
import { MatchCard } from "@/components/match-card";
import { api, ApiError, type JobSourceInfo, type Match, type MatchesResponse } from "@/lib/api";
import { formatDate, formatDateTime, poll } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { MessageKey } from "@/lib/messages";

const RUN_NOTICES: Record<string, MessageKey> = {
  no_verified_facts: "jobs.run.no_verified_facts",
  budget_exceeded: "jobs.run.budget_exceeded",
  llm_not_configured: "jobs.run.llm_not_configured",
  llm_unavailable: "jobs.run.llm_unavailable",
};

export default function JobsPage() {
  const router = useRouter();
  const { t } = useI18n();
  const [data, setData] = useState<MatchesResponse | null>(null);
  const [showHidden, setShowHidden] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<MessageKey | null>(null);
  const [sources, setSources] = useState<JobSourceInfo[] | null>(null);

  const load = useCallback(
    async (hidden: boolean) => {
      try {
        const result = await api.matches(hidden);
        setData(result);
        return result;
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) router.replace("/login");
        else setError("jobs.loadError");
        return null;
      }
    },
    [router],
  );

  useEffect(() => {
    let cancelled = false;
    api
      .matches(false)
      .then((r) => !cancelled && setData(r))
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 401) router.replace("/login");
        else setError("jobs.loadError");
      });
    return () => {
      cancelled = true;
    };
  }, [router]);

  async function refresh() {
    setRefreshing(true);
    setError(null);
    const before = data?.last_run?.at ?? null;
    try {
      await api.refreshMatches();
    } catch (err) {
      if (!(err instanceof ApiError && err.status === 429)) {
        setError("common.error");
        setRefreshing(false);
        return;
      }
    }
    await poll(async () => {
      const r = await load(showHidden);
      return Boolean(r?.last_run && r.last_run.at !== before);
    }, 2000, 90);
    setRefreshing(false);
  }

  function update(m: Match) {
    if (!data) return;
    setData({
      ...data,
      matches: data.matches
        .map((x) => (x.id === m.id ? m : x))
        .filter((x) => showHidden || !x.dismissed),
    });
  }

  if (!data) return <p className="muted">{error ? t(error) : t("common.loading")}</p>;

  const run = data.last_run;
  const runNotice = run ? RUN_NOTICES[run.status] : undefined;

  return (
    <div className="wide">
      <h1>{t("jobs.title")}</h1>
      <p className="muted">{t("jobs.intro")}</p>

      <div className="toolbar">
        <button type="button" onClick={refresh} disabled={refreshing}>
          {refreshing ? t("jobs.refreshing") : t("jobs.refresh")}
        </button>
        <label className="inline">
          <input
            type="checkbox"
            checked={showHidden}
            onChange={(e) => {
              setShowHidden(e.target.checked);
              load(e.target.checked);
            }}
          />
          {t("jobs.showHidden")}
        </label>
      </div>

      {run && run.status === "done" && (
        <p className="muted hint">
          {t("jobs.lastRun", {
            date: formatDateTime(run.at),
            assessed: run.assessed ?? 0,
            dropped: run.dropped_by_filter ?? 0,
          })}
        </p>
      )}
      {runNotice && (
        <p className="notice warn-notice">
          {t(runNotice)}{" "}
          {run?.status === "no_verified_facts" && <Link href="/profile">{t("jobs.toProfile")}</Link>}
        </p>
      )}
      {error && <p className="error">{t(error)}</p>}

      <AddJob onAdded={() => load(showHidden)} />

      {data.matches.length === 0 ? (
        <div className="panel">
          <p>{run ? t("jobs.none") : t("jobs.neverRun")}</p>
        </div>
      ) : (
        <div className="cards">
          {data.matches.map((m) => (
            <MatchCard key={m.id} match={m} onChange={update} />
          ))}
        </div>
      )}
      {data.unassessed > 0 && <p className="muted hint">{t("jobs.unassessed", { count: data.unassessed })}</p>}

      <details
        className="sources"
        onToggle={(e) => {
          if ((e.target as HTMLDetailsElement).open && !sources) api.sources().then(setSources).catch(() => {});
        }}
      >
        <summary>{t("jobs.sources")}</summary>
        <p className="muted hint">{t("jobs.sourcesIntro")}</p>
        {sources && (
          <ul className="compact-list">
            {sources.map((s) => (
              <li key={s.id}>
                <strong>{s.name}</strong> ({s.enabled ? t("jobs.sourceOn") : t("jobs.sourceOff")})
                {s.last_run_at && ` · ${t("jobs.sourceChecked", { date: formatDate(s.last_run_at), count: s.last_count ?? 0 })}`}
              </li>
            ))}
          </ul>
        )}
      </details>
    </div>
  );
}
