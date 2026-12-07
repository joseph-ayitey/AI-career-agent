"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { api, ApiError, APP_STATUSES, type Application, type AppStatus, type PilotStats } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

function percent(value: number | null): string {
  return value === null ? "–" : `${Math.round(value * 100)}%`;
}

export default function TrackerPage() {
  const router = useRouter();
  const { t } = useI18n();
  const [apps, setApps] = useState<Application[] | null>(null);
  const [stats, setStats] = useState<PilotStats | null>(null);
  const [error, setError] = useState(false);

  async function reload() {
    const [a, s] = await Promise.all([api.applications(), api.applicationStats()]);
    setApps(a);
    setStats(s);
  }

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.applications(), api.applicationStats()])
      .then(([a, s]) => {
        if (cancelled) return;
        setApps(a);
        setStats(s);
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 401) router.replace("/login");
        else setError(true);
      });
    return () => {
      cancelled = true;
    };
  }, [router]);

  async function move(app: Application, status: AppStatus) {
    setError(false);
    try {
      await api.updateApplication(app.id, { status });
    } catch (err) {
      if (err instanceof ApiError && err.code === "duplicate") {
        const ok = window.confirm(
          t("pack.duplicate", { title: String(err.detail?.job_title ?? ""), company: String(err.detail?.company ?? "") }) +
            "\n\n" +
            t("pack.duplicateConfirm"),
        );
        if (!ok) return;
        await api.updateApplication(app.id, { status, force: true });
      } else {
        setError(true);
        return;
      }
    }
    await reload();
  }

  if (!apps) return <p className="muted">{error ? t("common.error") : t("common.loading")}</p>;

  return (
    <div className="full">
      <h1>{t("tracker.title")}</h1>
      <p className="muted">{t("tracker.intro")}</p>

      {stats && (
        <dl className="stats">
          <div>
            <dt>{t("tracker.sent")}</dt>
            <dd>{stats.applications_sent}</dd>
          </div>
          <div>
            <dt>{t("tracker.responses")}</dt>
            <dd>{stats.responses}</dd>
          </div>
          <div>
            <dt>{t("tracker.interviews")}</dt>
            <dd>{stats.interviews}</dd>
          </div>
          <div>
            <dt>{t("tracker.responseRate")}</dt>
            <dd>{percent(stats.response_rate)}</dd>
          </div>
        </dl>
      )}
      {error && <p className="error">{t("common.error")}</p>}

      {apps.length === 0 ? (
        <div className="panel">
          <p>{t("tracker.empty")}</p>
          <Link className="button" href="/jobs">
            {t("tracker.toJobs")}
          </Link>
        </div>
      ) : (
        <div className="board">
          {APP_STATUSES.map((status) => {
            const column = apps.filter((a) => a.status === status);
            return (
              <section key={status} className="board-col" aria-label={t(`status.${status}`)}>
                <h2 className="board-title">
                  {t(`status.${status}`)} <span className="muted">{column.length}</span>
                </h2>
                {column.map((a) => (
                  <article key={a.id} className="board-card">
                    <Link href={`/applications/${a.id}`} className="board-card-title">
                      {a.job.title}
                    </Link>
                    <p className="muted small-text no-top">{a.job.company}</p>
                    <p className="muted small-text no-top">{t("tracker.updated", { date: formatDate(a.updated_at) })}</p>
                    {a.pending_suggestions > 0 && (
                      <Link href="/inbox" className="badge info">
                        {t("tracker.suggestion")}
                      </Link>
                    )}
                    <select
                      aria-label={t("tracker.move", { title: a.job.title })}
                      value={a.status}
                      onChange={(e) => move(a, e.target.value as AppStatus)}
                    >
                      {APP_STATUSES.map((s) => (
                        <option key={s} value={s}>
                          {t(`status.${s}`)}
                        </option>
                      ))}
                    </select>
                  </article>
                ))}
              </section>
            );
          })}
        </div>
      )}
    </div>
  );
}
