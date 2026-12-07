"use client";

import Link from "next/link";
import { useState } from "react";

import { api, ApiError } from "@/lib/api";
import { poll } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { MessageKey } from "@/lib/messages";

const IMPORT_ERRORS = [
  "paste_text",
  "job_not_found",
  "source_unavailable",
  "could_not_read",
  "llm_not_configured",
  "llm_unavailable",
] as const;

export function AddJob({ onAdded }: { onAdded: () => void }) {
  const { t } = useI18n();
  const [text, setText] = useState("");
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<MessageKey | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!text.trim() && !url.trim()) {
      setError("addJob.empty");
      return;
    }
    setBusy(true);
    setError(null);
    setJobId(null);
    try {
      const started = await api.importJob({ text: text.trim() || undefined, url: url.trim() || undefined });
      let result = started;
      await poll(async () => {
        result = await api.jobImport(started.id);
        return result.status !== "pending";
      });
      if (result.status === "done" && result.job_id) {
        setJobId(result.job_id);
        setText("");
        setUrl("");
        onAdded();
      } else if (result.status === "pending") {
        setError("addJob.slow");
      } else {
        const code = (IMPORT_ERRORS as readonly string[]).includes(result.error ?? "")
          ? (result.error as (typeof IMPORT_ERRORS)[number])
          : "could_not_read";
        setError(`addJob.error.${code}`);
      }
    } catch (err) {
      setError(err instanceof ApiError && err.status === 422 ? "addJob.badLink" : "common.error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="panel add-job">
      <summary>{t("addJob.title")}</summary>
      <p className="muted hint">{t("addJob.intro")}</p>
      <form onSubmit={submit}>
        <label>
          {t("addJob.link")}
          <input
            type="url"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://"
            maxLength={1000}
          />
        </label>
        <label>
          {t("addJob.text")}
          <textarea rows={6} value={text} onChange={(e) => setText(e.target.value)} maxLength={30000} />
        </label>
        <p className="muted hint">{t("addJob.noScraping")}</p>
        <div className="actions">
          <button type="submit" disabled={busy}>
            {busy ? t("addJob.busy") : t("addJob.submit")}
          </button>
        </div>
        {error && <p className="error">{t(error)}</p>}
        {jobId && (
          <p className="saved">
            {t("addJob.done")} <Link href={`/jobs/${jobId}`}>{t("addJob.view")}</Link>
          </p>
        )}
      </form>
    </details>
  );
}
