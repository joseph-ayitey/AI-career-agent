"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { JobMeta } from "@/components/job-meta";
import { RequirementList } from "@/components/requirement-list";
import { ScoreBadge } from "@/components/score-badge";
import { api, type Match } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export function MatchCard({ match, onChange }: { match: Match; onChange: (m: Match) => void }) {
  const { t } = useI18n();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const [noteOpen, setNoteOpen] = useState(false);
  const [note, setNote] = useState(match.feedback_note ?? "");

  async function act(fn: () => Promise<void>) {
    setBusy(true);
    setError(false);
    try {
      await fn();
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }

  const save = () =>
    act(async () => {
      const app = await api.saveJob(match.job.id);
      onChange({ ...match, application_id: app.id, application_status: app.status });
    });

  const prepare = () =>
    act(async () => {
      const app = await api.saveJob(match.job.id);
      router.push(`/applications/${app.id}`);
    });

  const feedback = (value: "good" | "wrong" | null, text?: string) =>
    act(async () => {
      await api.matchFeedback(match.id, value, text);
      onChange({ ...match, feedback: value, feedback_note: text ?? null });
      if (value !== "wrong") setNoteOpen(false);
    });

  const dismiss = () =>
    act(async () => {
      const r = await api.dismissMatch(match.id, !match.dismissed);
      onChange({ ...match, dismissed: r.dismissed });
    });

  return (
    <article className="card match-card">
      <div className="match-head">
        <ScoreBadge score={match.score} />
        <div>
          <h2 className="card-title">
            <Link href={`/jobs/${match.job.id}`}>{match.job.title}</Link>
          </h2>
          <JobMeta job={match.job} />
          <div className="badges">
            {match.job.manual && <span className="badge">{t("jobs.addedByYou")}</span>}
            {match.outdated && <span className="badge warn">{t("jobs.outdated")}</span>}
            {match.application_status && (
              <span className="badge info">{t(`status.${match.application_status}`)}</span>
            )}
          </div>
        </div>
      </div>

      {match.essential_missing && <p className="notice warn-notice">{t("jobs.essentialMissing")}</p>}
      {match.summary && <p>{match.summary}</p>}
      <RequirementList requirements={match.requirements} />
      {match.deal_breakers.length > 0 && (
        <div className="notice warn-notice">
          <strong>{t("jobs.dealBreakers")}</strong>
          <ul className="compact-list">
            {match.deal_breakers.map((d, i) => (
              <li key={i}>{d}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="actions card-actions">
        {match.application_id ? (
          <Link className="button" href={`/applications/${match.application_id}`}>
            {t("jobs.openApplication")}
          </Link>
        ) : (
          <>
            <button type="button" onClick={prepare} disabled={busy}>
              {t("jobs.prepare")}
            </button>
            <button type="button" className="ghost" onClick={save} disabled={busy}>
              {t("jobs.save")}
            </button>
          </>
        )}
        <span className="spacer" />
        <button
          type="button"
          className={`ghost small${match.feedback === "good" ? " pressed" : ""}`}
          aria-pressed={match.feedback === "good"}
          onClick={() => feedback(match.feedback === "good" ? null : "good")}
          disabled={busy}
        >
          {t("jobs.goodMatch")}
        </button>
        <button
          type="button"
          className={`ghost small${match.feedback === "wrong" ? " pressed" : ""}`}
          aria-pressed={match.feedback === "wrong"}
          onClick={() => {
            if (match.feedback === "wrong") feedback(null);
            else setNoteOpen(true);
          }}
          disabled={busy}
        >
          {t("jobs.wrongMatch")}
        </button>
        <button type="button" className="link-button" onClick={dismiss} disabled={busy}>
          {match.dismissed ? t("jobs.unhide") : t("jobs.hide")}
        </button>
      </div>

      {noteOpen && (
        <form
          className="inline-form"
          onSubmit={(e) => {
            e.preventDefault();
            feedback("wrong", note.trim() || undefined);
          }}
        >
          <label>
            {t("jobs.wrongWhy")}
            <input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
          </label>
          <div className="actions">
            <button type="submit" disabled={busy}>
              {t("jobs.sendFeedback")}
            </button>
            <button type="button" className="ghost" onClick={() => setNoteOpen(false)}>
              {t("common.cancel")}
            </button>
          </div>
        </form>
      )}
      {match.feedback && !noteOpen && <p className="saved small-text">{t("jobs.thanksFeedback")}</p>}
      {error && <p className="error">{t("common.error")}</p>}
    </article>
  );
}
