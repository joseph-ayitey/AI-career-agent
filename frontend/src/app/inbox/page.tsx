"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { CopyButton } from "@/components/copy-button";
import { OutgoingEditor } from "@/components/outgoing-editor";
import {
  api,
  ApiError,
  EMAIL_CATEGORIES,
  OUTBOX_ERRORS,
  type EmailCategory,
  type EmailItem,
  type GmailStatus,
  type Outgoing,
  type OutboxError,
} from "@/lib/api";
import { formatDateTime, poll } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { MessageKey } from "@/lib/messages";

function EmailCard({
  email,
  onChange,
  canSend,
  outgoing: initialOutgoing,
}: {
  email: EmailItem;
  onChange: (e: EmailItem) => void;
  canSend: boolean;
  outgoing: Outgoing | null;
}) {
  const { t } = useI18n();
  const [busy, setBusy] = useState(false);
  const [outgoing, setOutgoing] = useState<Outgoing | null>(initialOutgoing);
  const [replyError, setReplyError] = useState<OutboxError | null>(null);

  async function startReply() {
    setBusy(true);
    setReplyError(null);
    try {
      setOutgoing(await api.startReply(email.id));
    } catch (err) {
      const code = err instanceof ApiError ? err.code : null;
      setReplyError((OUTBOX_ERRORS as readonly string[]).includes(code ?? "") ? (code as OutboxError) : "send_failed");
    } finally {
      setBusy(false);
    }
  }

  async function run(fn: () => Promise<EmailItem>) {
    setBusy(true);
    try {
      onChange(await fn());
    } finally {
      setBusy(false);
    }
  }

  return (
    <article className="card email-card">
      <div className="email-head">
        <span className={`badge cat-${email.category}`}>{t(`email.${email.category}`)}</span>
        <span className="muted small-text">{formatDateTime(email.received_at)}</span>
      </div>
      <h2 className="card-title">{email.subject}</h2>
      <p className="muted small-text no-top">{email.sender}</p>
      <p>{email.snippet}</p>
      {email.application_id && (
        <p className="small-text">
          {t("inbox.about")} <Link href={`/applications/${email.application_id}`}>{email.application_label}</Link>
        </p>
      )}

      {email.suggestion_state === "pending" && email.suggested_status && (
        <div className="notice">
          <p className="no-top">
            {t("inbox.suggest", { status: t(`status.${email.suggested_status}`), job: email.application_label ?? "" })}
          </p>
          <div className="actions">
            <button type="button" onClick={() => run(() => api.answerSuggestion(email.id, true))} disabled={busy}>
              {t("inbox.accept")}
            </button>
            <button
              type="button"
              className="ghost"
              onClick={() => run(() => api.answerSuggestion(email.id, false))}
              disabled={busy}
            >
              {t("inbox.dismiss")}
            </button>
          </div>
        </div>
      )}
      {email.suggestion_state === "accepted" && <p className="saved small-text">{t("inbox.accepted")}</p>}

      {outgoing ? (
        <div className="draft">
          <p className="no-top">
            <strong>{t("outbox.replyTitle")}</strong>
          </p>
          <OutgoingEditor initial={outgoing} onDiscard={() => setOutgoing(null)} />
        </div>
      ) : (
        <>
          {email.draft_reply && (
            <div className="draft">
              <p className="no-top">
                <strong>{t("inbox.draft")}</strong>{" "}
                <span className="muted small-text">{canSend ? t("outbox.reviewHint") : t("inbox.neverSent")}</span>
              </p>
              <pre className="draft-text">{email.draft_reply}</pre>
              <div className="actions">
                {canSend && (
                  <button type="button" onClick={startReply} disabled={busy}>
                    {t("outbox.review")}
                  </button>
                )}
                <CopyButton text={email.draft_reply} />
              </div>
            </div>
          )}
          {!email.draft_reply && canSend && email.category !== "other" && (
            <button type="button" className="ghost small" onClick={startReply} disabled={busy}>
              {t("outbox.writeReply")}
            </button>
          )}
          {replyError && (
            <p className="error" role="alert">
              {t(`outbox.error.${replyError}`)}
            </p>
          )}
        </>
      )}

      <label className="inline-select small-text">
        {email.corrected ? t("inbox.corrected") : t("inbox.wrongCategory")}
        <select
          value={email.category}
          onChange={(e) => run(() => api.correctEmail(email.id, e.target.value as EmailCategory))}
          disabled={busy}
        >
          {EMAIL_CATEGORIES.map((c) => (
            <option key={c} value={c}>
              {t(`email.${c}`)}
            </option>
          ))}
        </select>
      </label>
    </article>
  );
}

export default function InboxPage() {
  const router = useRouter();
  const { t } = useI18n();
  const [status, setStatus] = useState<GmailStatus | null>(null);
  const [emails, setEmails] = useState<EmailItem[]>([]);
  const [outbox, setOutbox] = useState<Outgoing[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<MessageKey | null>(null);
  const [error, setError] = useState<MessageKey | null>(null);

  const reload = useCallback(async () => {
    const [s, e, o] = await Promise.all([api.gmailStatus(), api.emails(), api.outbox()]);
    setStatus(s);
    setEmails(e);
    setOutbox(o);
    return s;
  }, []);

  useEffect(() => {
    let cancelled = false;
    // Read the result of the Google redirect without needing a Suspense boundary.
    const result = new URLSearchParams(window.location.search).get("gmail");
    Promise.all([api.gmailStatus(), api.emails()])
      .then(async ([s, e]) => {
        if (cancelled) return;
        setStatus(s);
        setEmails(e);
        if (result === "cancelled") setMessage("inbox.cancelled");
        if (result === "failed") setError("inbox.connectFailed");
        if (result === "connecting" && !s.connected) {
          setMessage("inbox.connecting");
          await poll(async () => (await reload()).connected, 2000, 30);
          if (!cancelled) setMessage(null);
        }
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 401) router.replace("/login");
        else setError("inbox.loadError");
      });
    return () => {
      cancelled = true;
    };
  }, [router, reload]);

  async function run(fn: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (err) {
      if (err instanceof ApiError && err.status === 429) setError("inbox.tooSoon");
      else setError("common.error");
    } finally {
      setBusy(false);
    }
  }

  const allow = () => run(async () => {
    await api.setConsent("gmail_access", true);
    await reload();
  });

  const connect = () =>
    run(async () => {
      const { url } = await api.gmailConnect();
      window.location.href = url;
    });

  const connectDemo = () =>
    run(async () => {
      await api.gmailConnectDemo();
      await poll(async () => Boolean((await reload()).last_sync_at), 1500, 30);
    });

  const sync = () =>
    run(async () => {
      const before = status?.last_sync_at ?? null;
      await api.gmailSync();
      await poll(async () => (await reload()).last_sync_at !== before, 2000, 45);
    });

  const disconnect = () =>
    run(async () => {
      if (!window.confirm(t("inbox.disconnectConfirm"))) return;
      await api.gmailDisconnect();
      await reload();
    });

  if (!status) return <p className="muted">{error ? t(error) : t("common.loading")}</p>;

  return (
    <div className="wide">
      <h1>{t("inbox.title")}</h1>
      <p className="muted">{status?.can_send ? t("outbox.inboxIntro") : t("inbox.intro")}</p>
      {message && <p className="notice">{t(message)}</p>}

      {!status.consent ? (
        <div className="panel">
          <h2>{t("inbox.consentTitle")}</h2>
          <ul className="compact-list">
            <li>{t("inbox.consentRead")}</li>
            <li>{t("inbox.consentStore")}</li>
            <li>{status?.send_available ? t("outbox.consentSend") : t("inbox.consentNever")}</li>
            <li>{t("inbox.consentDelete")}</li>
          </ul>
          <button type="button" onClick={allow} disabled={busy}>
            {t("inbox.consentButton")}
          </button>
        </div>
      ) : !status.connected ? (
        <div className="panel">
          <h2>{t("inbox.connectTitle")}</h2>
          <div className="actions">
            {status.google_available && (
              <button type="button" onClick={connect} disabled={busy}>
                {t("inbox.connect")}
              </button>
            )}
            {status.demo_available && (
              <button type="button" className={status.google_available ? "ghost" : undefined} onClick={connectDemo} disabled={busy}>
                {t("inbox.connectDemo")}
              </button>
            )}
          </div>
          {!status.google_available && <p className="muted hint">{t("inbox.googleMissing")}</p>}
        </div>
      ) : (
        <div className="panel">
          <p className="no-top">
            {status.demo ? t("inbox.demoConnected") : t("inbox.connectedAs", { email: status.google_email ?? "" })}
          </p>
          {status.demo && <p className="notice demo-notice">{t("inbox.demoNotice")}</p>}
          {!status.demo && !status.can_send && (
            <p className="muted small-text">
              {status.send_available ? t("outbox.reconnectToSend") : t("outbox.sendingOff")}
            </p>
          )}
          <p className="muted hint">
            {status.last_sync_at ? t("inbox.lastChecked", { date: formatDateTime(status.last_sync_at) }) : t("inbox.notChecked")}
          </p>
          {status.last_error && <p className="error">{t("inbox.syncError")}</p>}
          <div className="actions">
            <button type="button" onClick={sync} disabled={busy}>
              {busy ? t("inbox.checking") : t("inbox.checkNow")}
            </button>
            <button type="button" className="ghost danger-text" onClick={disconnect} disabled={busy}>
              {t("inbox.disconnect")}
            </button>
          </div>
        </div>
      )}
      {error && <p className="error">{t(error)}</p>}

      {status.connected &&
        (emails.length === 0 ? (
          <p className="muted">{t("inbox.empty")}</p>
        ) : (
          <div className="cards">
            {emails.map((e) => (
              <EmailCard
                key={e.id}
                email={e}
                canSend={Boolean(status?.can_send)}
                outgoing={outbox.find((o) => o.reply_to_email_id === e.id) ?? null}
                onChange={(u) => setEmails(emails.map((x) => (x.id === u.id ? u : x)))}
              />
            ))}
          </div>
        ))}
    </div>
  );
}
