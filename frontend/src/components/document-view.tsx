"use client";

import { useState } from "react";

import { api, ApiError, type Block, type Claim, type Doc, type EditLevel } from "@/lib/api";
import { formatDate, poll } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { MessageKey } from "@/lib/messages";

const REASONS = ["no_source", "unknown_fact", "number_not_in_facts", "protected_topic", "not_checked"] as const;
const DOC_ERRORS = ["no_verified_facts", "could_not_write", "could_not_check", "llm_not_configured", "llm_unavailable"] as const;

function reasonKey(reason: string | null): MessageKey {
  const r = (REASONS as readonly string[]).includes(reason ?? "") ? (reason as (typeof REASONS)[number]) : "no_source";
  return `claim.${r}`;
}

function docErrorKey(error: string | null): MessageKey {
  const e = (DOC_ERRORS as readonly string[]).includes(error ?? "")
    ? (error as (typeof DOC_ERRORS)[number])
    : "could_not_write";
  return `doc.error.${e}`;
}

export function DocumentView({
  doc,
  onChange,
  onRegenerate,
}: {
  doc: Doc;
  onChange: (d: Doc) => void;
  onRegenerate: () => void;
}) {
  const { t } = useI18n();
  const [editing, setEditing] = useState<number | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<MessageKey | null>(null);

  const claimsByBlock = new Map<number, Claim[]>();
  for (const c of doc.claims) {
    const list = claimsByBlock.get(c.block_index) ?? [];
    list.push(c);
    claimsByBlock.set(c.block_index, list);
  }
  const unsupported = doc.claims.filter((c) => c.status === "unsupported").length;
  const locked = doc.status === "exported";
  const working = doc.status === "generating" || doc.status === "checking";

  async function waitForCheck(id: string) {
    let latest: Doc | null = null;
    await poll(async () => {
      latest = await api.document(id);
      return latest.status !== "checking" && latest.status !== "generating";
    }, 1500, 80);
    if (latest) onChange(latest);
  }

  async function run(fn: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (err) {
      if (err instanceof ApiError && err.code === "unsupported_claims") setError("doc.blocked");
      else if (err instanceof ApiError && err.status === 422) setError("doc.protected");
      else setError("common.error");
    } finally {
      setBusy(false);
    }
  }

  const saveEdit = (index: number) =>
    run(async () => {
      const updated = await api.editBlock(doc.id, index, draft.trim());
      onChange(updated);
      setEditing(null);
      await waitForCheck(doc.id);
    });

  const remove = (index: number) =>
    run(async () => {
      onChange(await api.removeBlock(doc.id, index));
    });

  const exportDoc = () => run(async () => onChange(await api.exportDocument(doc.id)));
  const newVersion = () => run(async () => onChange(await api.newVersion(doc.id)));
  const recheck = () =>
    run(async () => {
      await api.recheck(doc.id);
      onChange({ ...doc, status: "checking" });
      await waitForCheck(doc.id);
    });
  const setLevel = (level: EditLevel | null) => run(async () => onChange(await api.setEditLevel(doc.id, level)));

  function renderText(block: Block, index: number) {
    const claims = claimsByBlock.get(index);
    if (!block.checked || !claims || claims.length === 0) return block.text;
    return claims
      .sort((a, b) => a.sentence_index - b.sentence_index)
      .map((c, i) => (
        <span key={i}>
          {i > 0 && " "}
          <span className={c.status === "unsupported" ? "claim-bad" : undefined}>{c.text}</span>
          {c.status === "unsupported" && <span className="claim-reason">{t(reasonKey(c.reason))}</span>}
        </span>
      ));
  }

  return (
    <article className="card doc-card">
      <div className="doc-head">
        <h3 className="no-top">
          {doc.kind === "cv" ? t("doc.cv") : t("doc.letter")}{" "}
          <span className="muted small-text">{t("doc.version", { n: doc.version })}</span>
        </h3>
        <span className={`badge doc-${doc.status}`}>{t(`doc.status.${doc.status}`)}</span>
      </div>

      {working && (
        <div className="row-center" role="status">
          <span className="spinner small-spinner" aria-hidden="true" />
          <span>{doc.status === "generating" ? t("doc.writing") : t("doc.checking")}</span>
        </div>
      )}
      {doc.status === "failed" && (
        <div className="notice warn-notice">
          <p className="no-top">{t(docErrorKey(doc.error))}</p>
          <div className="actions">
            {doc.blocks.length > 0 ? (
              <button type="button" onClick={recheck} disabled={busy}>
                {t("doc.checkAgain")}
              </button>
            ) : (
              <button type="button" onClick={onRegenerate} disabled={busy}>
                {t("ui.retry")}
              </button>
            )}
          </div>
        </div>
      )}
      {doc.status === "needs_fixes" && (
        <p className="notice warn-notice">{t("doc.needsFixes", { count: unsupported })}</p>
      )}
      {doc.status === "ready" && <p className="notice">{t("doc.allSupported")}</p>}

      {doc.blocks.length > 0 && (
        <div className="doc-paper" lang={doc.language}>
          {doc.blocks.map((b, i) => (
            <div key={i} className={`doc-block doc-${b.kind}`}>
              {editing === i ? (
                <form
                  className="inline-form"
                  onSubmit={(e) => {
                    e.preventDefault();
                    saveEdit(i);
                  }}
                >
                  <textarea rows={4} value={draft} maxLength={3000} onChange={(e) => setDraft(e.target.value)} />
                  <div className="actions">
                    <button type="submit" disabled={busy || !draft.trim()}>
                      {t("doc.saveAndCheck")}
                    </button>
                    <button type="button" className="ghost" onClick={() => setEditing(null)}>
                      {t("common.cancel")}
                    </button>
                  </div>
                </form>
              ) : (
                <>
                  <div className="doc-text">
                    {b.kind === "bullet" && <span aria-hidden="true">• </span>}
                    {renderText(b, i)}
                  </div>
                  {!locked && !working && b.checked && (
                    <div className="block-actions">
                      {b.source === "writer" ? (
                        <button
                          type="button"
                          className="link-button"
                          onClick={() => {
                            setEditing(i);
                            setDraft(b.text);
                          }}
                        >
                          {t("fact.edit")}
                        </button>
                      ) : (
                        <span className="muted small-text">{t("doc.fromProfile")}</span>
                      )}
                      <button type="button" className="link-button danger-text" onClick={() => remove(i)} disabled={busy}>
                        {t("fact.remove")}
                      </button>
                    </div>
                  )}
                </>
              )}
            </div>
          ))}
        </div>
      )}

      <div className="actions">
        {doc.status === "ready" && (
          <button type="button" onClick={exportDoc} disabled={busy}>
            {t("doc.export")}
          </button>
        )}
        {doc.status === "needs_fixes" && (
          <button type="button" disabled title={t("doc.blocked")}>
            {t("doc.export")}
          </button>
        )}
        {locked && (
          <>
            <a className="button" href={api.downloadUrl(doc.id, "pdf")}>
              {t("doc.downloadPdf")}
            </a>
            <a className="button secondary" href={api.downloadUrl(doc.id, "docx")}>
              {t("doc.downloadDocx")}
            </a>
            <button type="button" className="ghost" onClick={newVersion} disabled={busy}>
              {t("doc.newVersion")}
            </button>
          </>
        )}
      </div>

      {locked && (
        <div className="edit-level">
          <p className="muted hint no-top">
            {t("doc.exportedOn", { date: formatDate(doc.exported_at) })} {t("doc.immutable")}
          </p>
          <label>
            {t("doc.editLevel")}
            <select
              value={doc.edit_level ?? ""}
              onChange={(e) => setLevel((e.target.value || null) as EditLevel | null)}
              disabled={busy}
            >
              <option value="">{t("doc.editLevel.unset")}</option>
              <option value="none">{t("doc.editLevel.none")}</option>
              <option value="light">{t("doc.editLevel.light")}</option>
              <option value="heavy">{t("doc.editLevel.heavy")}</option>
            </select>
          </label>
        </div>
      )}
      {error && <p className="error">{t(error)}</p>}
    </article>
  );
}
