"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useEffect, useState } from "react";

import { JobMeta } from "@/components/job-meta";
import { RequirementList } from "@/components/requirement-list";
import { ScoreBadge } from "@/components/score-badge";
import { api, ApiError, type JobDetail, type Match } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export function JobDetailView({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const router = useRouter();
  const { t } = useI18n();
  const [job, setJob] = useState<JobDetail | null>(null);
  const [match, setMatch] = useState<Match | null>(null);
  const [error, setError] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.job(id), api.matches(true)])
      .then(([j, m]) => {
        if (cancelled) return;
        setJob(j);
        setMatch(m.matches.find((x) => x.job.id === id) ?? null);
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 401) router.replace("/login");
        else setError(true);
      });
    return () => {
      cancelled = true;
    };
  }, [id, router]);

  if (error) return <p className="error">{t("jobs.notFound")}</p>;
  if (!job) return <p className="muted">{t("common.loading")}</p>;

  async function prepare() {
    setBusy(true);
    try {
      const app = await api.saveJob(job!.id);
      router.push(`/applications/${app.id}`);
    } catch {
      setError(true);
      setBusy(false);
    }
  }

  const listing = job.links.find((l) => l.url)?.url;

  return (
    <div className="wide">
      <p>
        <Link href="/jobs">{t("ui.backToJobs")}</Link>
      </p>
      <div className="match-head">
        {match && <ScoreBadge score={match.score} />}
        <div>
          <h1 className="no-top">{job.title}</h1>
          <JobMeta job={job} />
        </div>
      </div>

      <div className="actions">
        {match?.application_id ? (
          <Link className="button" href={`/applications/${match.application_id}`}>
            {t("jobs.openApplication")}
          </Link>
        ) : (
          <button type="button" onClick={prepare} disabled={busy}>
            {t("jobs.prepare")}
          </button>
        )}
        {listing && (
          <a className="button ghost-link" href={listing} target="_blank" rel="noopener noreferrer">
            {t("jobs.viewListing")}
          </a>
        )}
      </div>

      {match && (
        <section className="panel">
          <h2>{t("jobs.whyScore")}</h2>
          {match.essential_missing && <p className="notice warn-notice">{t("jobs.essentialMissing")}</p>}
          {match.summary && <p>{match.summary}</p>}
          <RequirementList requirements={match.requirements} />
        </section>
      )}

      <section>
        <h2>{t("jobs.description")}</h2>
        <div className="job-description">{job.description || t("jobs.noDescription")}</div>
      </section>

      {job.links.length > 1 && (
        <section>
          <h2>{t("jobs.foundOn")}</h2>
          <ul className="compact-list">
            {job.links.map((l) => (
              <li key={l.source_id + (l.url ?? "")}>
                {l.url ? (
                  <a href={l.url} target="_blank" rel="noopener noreferrer">
                    {l.source_id}
                  </a>
                ) : (
                  l.source_id
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
