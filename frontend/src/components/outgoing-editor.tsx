"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { api, ApiError, OUTBOX_ERRORS, type Outgoing, type OutboxError } from "@/lib/api";
import { formatDateTime, poll } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

type Duplicate = { application_id: string; title: string; company: string };

function outboxError(code: string | null | undefined): OutboxError {
  return (OUTBOX_ERRORS as readonly string[]).includes(code ?? "") ? (code as OutboxError) : "send_failed";
}

/**
 * Review an email before it goes out from the candidate's own mailbox. Nothing is sent
 * until they tick the confirmation and press Send; the text they see is the text sent.
 */
export function OutgoingEditor({
  initial,
  onSent,
  onDiscard,
}: {
  initial: Outgoing;
  onSent?: (o: Outgoing) => void;
  onDiscard?: () => void;
}) {
  const { t } = useI18n();
  const [row, setRow] = useState(initial);
  const [to, setTo] = useState(initial.to_address);
  const [subject, setSubject] = useState(initial.subject);
  const [body, setBody] = useState(initial.body);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<OutboxError | null>(row.status === "failed" ? outboxError(row.error) : null);
  const [duplicate, setDuplicate] = useState<Duplicate | null>(null);

  const editable = row.status === "draft" || row.status === "failed";
  const changed = to !== row.to_address || subject !== row.subject || body !== row.body;

  useEffect(() => {
    if (row.status !== "queued") return;
    let stop = false;
    poll(async () => {
      if (stop) return true;
      const list = await api.outbox(row.application_id ?? undefined);
      const fresh = list.find((o) => o.id === row.id);
      if (fresh && fresh.status !== "queued") {
        setRow(fresh);
        if (fresh.status === "failed") setError(outboxError(fresh.error));
        if (fresh.status === "sent") onSent?.(fresh);
        return true;
      }
      return false;
    });
    return () => {
      stop = true;
    };
  }, [row.status, row.id, row.application_id, onSent]);

  async function save(): Promise<Outgoing | null> {
    if (!changed) return row;
    const saved = await api.editOutgoing(row.id, { to_address: to, subject, body });
    setRow(saved);
    return saved;
  }

  async function send(force = false) {
    setBusy(true);
    setError(null);
    try {
      if (!(await save())) return;
      await api.sendOutgoing(row.id, force);
      setDuplicate(null);
      setRow((r) => ({ ...r, status: "queued" }));
    } catch (err) {
      if (err instanceof ApiError && err.code === "duplicate" && err.detail) {
        setDuplicate(err.detail as unknown as Duplicate);
      } else if (err instanceof ApiError) {
        setError(outboxError(err.code));
      } else {
        setError("send_failed");
      }
    } finally {
      setBusy(false);
    }
  }

  async function discard() {
    setBusy(true);
    try {
      await api.deleteOutgoing(row.id);
      onDiscard?.();
    } catch {
      setError("send_failed");
    } finally {
      setBusy(false);
    }
  }

  if (row.status === "sent") {
    return (
      <div className="outgoing sent">
        <p className="saved no-top">
          {t("outbox.sentOn", { date: formatDateTime(row.sent_at), to: row.to_address })}
        </p>
        <details>
          <summary>{t("outbox.showSent")}</summary>
          <p className="small-text">
            <strong>{row.subject}</strong>
          </p>
          <pre className="draft-text">{row.body}</pre>
        </details>
      </div>
    );
  }

  return (
    <div className="outgoing">
      <label>
        {t("outbox.to")}
        <input type="email" value={to} onChange={(e) => setTo(e.target.value)} disabled={!editable || busy} required />
      </label>
      <label>
        {t("outbox.subject")}
        <input value={subject} onChange={(e) => setSubject(e.target.value)} disabled={!editable || busy} />
      </label>
      <label>
        {t("outbox.body")}
        <textarea rows={9} value={body} onChange={(e) => setBody(e.target.value)} disabled={!editable || busy} />
      </label>
      {/\[[^\]]{2,60}\]/.test(body) && <p className="notice warn-notice">{t("outbox.fillPlaceholders")}</p>}
      {row.attachments.length > 0 && (
        <p className="small-text no-top">
          {t("outbox.attached")}{" "}
          {row.attachments
            .map((a) => `${a.kind === "cv" ? t("doc.cv") : t("doc.letter")} (${t("doc.version", { n: a.version })})`)
            .join(", ")}
        </p>
      )}

      {row.status === "queued" ? (
        <p className="row-center">
          <span className="spinner small-spinner" aria-hidden="true" /> {t("outbox.sending")}
        </p>
      ) : (
        <>
          <label className="inline">
            <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
            <span>{t("outbox.confirm", { to: to || "…" })}</span>
          </label>
          {error && (
            <p className="error" role="alert">
              {t(`outbox.error.${error}`)}
            </p>
          )}
          {duplicate && (
            <div className="notice warn-notice">
              <p className="no-top">{t("pack.duplicate", { title: duplicate.title, company: duplicate.company })}</p>
              <div className="actions">
                <Link href={`/applications/${duplicate.application_id}`}>{t("pack.seeOther")}</Link>
                <button type="button" className="ghost" onClick={() => send(true)} disabled={busy}>
                  {t("outbox.sendAnyway")}
                </button>
              </div>
            </div>
          )}
          <div className="actions">
            <button type="button" onClick={() => send()} disabled={!confirmed || busy || !to.trim()}>
              {busy ? t("outbox.sending") : t("outbox.send")}
            </button>
            {changed && (
              <button type="button" className="ghost" onClick={() => save()} disabled={busy}>
                {t("outbox.saveDraft")}
              </button>
            )}
            <button type="button" className="ghost danger-text" onClick={discard} disabled={busy}>
              {t("outbox.discard")}
            </button>
          </div>
          <p className="muted small-text no-top">{t("outbox.fromYourMailbox")}</p>
        </>
      )}
    </div>
  );
}
