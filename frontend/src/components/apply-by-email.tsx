"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { OutgoingEditor } from "@/components/outgoing-editor";
import { api, ApiError, OUTBOX_ERRORS, type GmailStatus, type Outgoing, type OutboxError } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

/** Shown when the job advert gives an address to send applications to. */
export function ApplyByEmail({
  appId,
  addresses,
  hasExportedCv,
  onSent,
}: {
  appId: string;
  addresses: string[];
  hasExportedCv: boolean;
  onSent: () => void;
}) {
  const { t } = useI18n();
  const [status, setStatus] = useState<GmailStatus | null>(null);
  const [outgoing, setOutgoing] = useState<Outgoing | null>(null);
  const [error, setError] = useState<OutboxError | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.gmailStatus(), api.outbox(appId)]).then(([s, list]) => {
      if (cancelled) return;
      setStatus(s);
      setOutgoing(list.find((o) => o.kind === "application") ?? null);
    });
    return () => {
      cancelled = true;
    };
  }, [appId]);

  if (!status || (addresses.length === 0 && !outgoing)) return null;

  async function prepare() {
    setBusy(true);
    setError(null);
    try {
      setOutgoing(await api.startApplicationEmail(appId));
    } catch (err) {
      const code = err instanceof ApiError ? err.code : null;
      setError((OUTBOX_ERRORS as readonly string[]).includes(code ?? "") ? (code as OutboxError) : "send_failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section>
      <h2>{t("outbox.applyTitle")}</h2>
      <p className="muted">{t("outbox.applyIntro", { address: addresses.join(", ") })}</p>
      {outgoing ? (
        <OutgoingEditor initial={outgoing} onSent={onSent} onDiscard={() => setOutgoing(null)} />
      ) : !status.connected ? (
        <p className="notice">
          {t("outbox.connectFirst")} <Link href="/inbox">{t("pack.toInbox")}</Link>
        </p>
      ) : !status.can_send ? (
        <p className="notice">{status.send_available ? t("outbox.reconnectToSend") : t("outbox.sendingOff")}</p>
      ) : !hasExportedCv ? (
        <p className="notice">{t("outbox.error.export_first")}</p>
      ) : (
        <button type="button" onClick={prepare} disabled={busy}>
          {t("outbox.prepare")}
        </button>
      )}
      {error && (
        <p className="error" role="alert">
          {t(`outbox.error.${error}`)}
        </p>
      )}
    </section>
  );
}
