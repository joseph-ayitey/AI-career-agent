"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useCallback, useEffect, useState } from "react";

import { ApplyByEmail } from "@/components/apply-by-email";
import { DocumentView } from "@/components/document-view";
import { JobMeta } from "@/components/job-meta";
import { Questions } from "@/components/questions";
import { api, ApiError, APP_STATUSES, type AppStatus, type Contact, type Doc, type Pack } from "@/lib/api";
import { formatDate, formatDateTime, poll } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { MessageKey } from "@/lib/messages";

type Duplicate = { status: AppStatus; title: string; company: string; otherId: string };

export function PackView({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const router = useRouter();
  const { t } = useI18n();
  const [pack, setPack] = useState<Pack | null>(null);
  const [contact, setContact] = useState<Contact | null>(null);
  const [error, setError] = useState<MessageKey | null>(null);
  const [busy, setBusy] = useState(false);
  const [language, setLanguage] = useState("");
  const [duplicate, setDuplicate] = useState<Duplicate | null>(null);
  const [notes, setNotes] = useState("");
  const [notesSaved, setNotesSaved] = useState(false);

  const load = useCallback(async () => {
    const p = await api.pack(id);
    setPack(p);
    return p;
  }, [id]);

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.pack(id), api.contact()])
      .then(([p, c]) => {
        if (cancelled) return;
        setPack(p);
        setContact(c);
        setNotes(p.application.notes ?? "");
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 401) router.replace("/login");
        else setError("pack.notFound");
      });
    return () => {
      cancelled = true;
    };
  }, [id, router]);

  if (!pack) return <p className="muted">{error ? t(error) : t("common.loading")}</p>;

  const app = pack.application;
  const listing = pack.job.links.find((l) => l.apply_url || l.url);

  async function run(fn: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (err) {
      if (err instanceof ApiError && err.code === "no_verified_facts") setError("pack.needFacts");
      else if (err instanceof ApiError && err.code === "busy") setError("pack.busy");
      else setError("common.error");
    } finally {
      setBusy(false);
    }
  }

  async function setStatus(status: AppStatus, force = false) {
    await run(async () => {
      try {
        await api.updateApplication(id, { status, force });
        setDuplicate(null);
        await load();
      } catch (err) {
        if (err instanceof ApiError && err.code === "duplicate") {
          setDuplicate({
            status,
            title: String(err.detail?.job_title ?? ""),
            company: String(err.detail?.company ?? ""),
            otherId: String(err.detail?.other_application_id ?? ""),
          });
          return;
        }
        throw err;
      }
    });
  }

  const generate = () =>
    run(async () => {
      await api.generateDocuments(id, language || null);
      await load();
      await poll(async () => {
        const p = await load();
        return !p.documents.some((d) => d.status === "generating" || d.status === "checking");
      }, 2000, 90);
    });

  const saveNotes = () =>
    run(async () => {
      await api.updateApplication(id, { notes });
      setNotesSaved(true);
    });

  const remove = () =>
    run(async () => {
      if (!window.confirm(t("pack.deleteConfirm"))) return;
      await api.deleteApplication(id);
      router.push("/tracker");
    });

  const replaceDoc = (d: Doc) =>
    setPack({ ...pack, documents: pack.documents.map((x) => (x.kind === d.kind ? d : x)) });

  const notSubmitted = app.status === "saved" || app.status === "preparing";

  return (
    <div className="wide">
      <p>
        <Link href="/tracker">{t("ui.backToTracker")}</Link>
      </p>
      <h1 className="no-top">{pack.job.title}</h1>
      <JobMeta job={pack.job} />

      <div className="panel status-panel">
        <label>
          {t("pack.status")}
          <select value={app.status} onChange={(e) => setStatus(e.target.value as AppStatus)} disabled={busy}>
            {APP_STATUSES.map((s) => (
              <option key={s} value={s}>
                {t(`status.${s}`)}
              </option>
            ))}
          </select>
        </label>
        {app.applied_at && <p className="muted hint">{t("pack.appliedOn", { date: formatDate(app.applied_at) })}</p>}
        <div className="actions">
          {listing && (
            <a className="button secondary" href={listing.apply_url ?? listing.url ?? "#"} target="_blank" rel="noopener noreferrer">
              {t("pack.openListing")}
            </a>
          )}
          {notSubmitted && (
            <button type="button" onClick={() => setStatus("applied")} disabled={busy}>
              {t("pack.markApplied")}
            </button>
          )}
        </div>
        <p className="muted hint">{t("pack.youSubmit")}</p>
        {duplicate && (
          <div className="notice warn-notice" role="alert">
            <p className="no-top">
              {t("pack.duplicate", { title: duplicate.title, company: duplicate.company })}{" "}
              <Link href={`/applications/${duplicate.otherId}`}>{t("pack.seeOther")}</Link>
            </p>
            <div className="actions">
              <button type="button" onClick={() => setStatus(duplicate.status, true)} disabled={busy}>
                {t("pack.duplicateConfirm")}
              </button>
              <button type="button" className="ghost" onClick={() => setDuplicate(null)}>
                {t("common.cancel")}
              </button>
            </div>
          </div>
        )}
      </div>

      <section>
        <h2>{t("pack.documents")}</h2>
        <p className="muted">{t("pack.documentsIntro")}</p>
        {!pack.has_verified_facts && (
          <p className="notice warn-notice">
            {t("pack.needFacts")} <Link href="/profile">{t("jobs.toProfile")}</Link>
          </p>
        )}
        {contact && !contact.full_name && (
          <p className="notice">
            {t("pack.noContact")} <Link href="/profile/preferences#contact">{t("pack.addContact")}</Link>
          </p>
        )}
        <div className="toolbar">
          <label className="inline-select">
            {t("pack.language")}
            <select value={language} onChange={(e) => setLanguage(e.target.value)}>
              <option value="">{t("pack.languageAuto")}</option>
              <option value="en">English</option>
              <option value="es">Español</option>
              <option value="ca">Català</option>
            </select>
          </label>
          <button type="button" onClick={generate} disabled={busy || !pack.has_verified_facts}>
            {pack.documents.length ? t("pack.regenerate") : t("pack.generate")}
          </button>
        </div>
        <div className="cards">
          {pack.documents.map((d) => (
            <DocumentView key={d.id} doc={d} onChange={replaceDoc} onRegenerate={generate} />
          ))}
        </div>
        {pack.versions.length > pack.documents.length && (
          <details>
            <summary>{t("pack.versions")}</summary>
            <ul className="compact-list">
              {pack.versions.map((v) => (
                <li key={v.id}>
                  {v.kind === "cv" ? t("doc.cv") : t("doc.letter")} {t("doc.version", { n: v.version })} ·{" "}
                  {t(`doc.status.${v.status}`)} · {formatDate(v.created_at)}
                  {v.status === "exported" && (
                    <>
                      {" · "}
                      <a href={api.downloadUrl(v.id, "pdf")}>PDF</a> · <a href={api.downloadUrl(v.id, "docx")}>Word</a>
                    </>
                  )}
                </li>
              ))}
            </ul>
          </details>
        )}
      </section>

      <ApplyByEmail
        appId={id}
        addresses={pack.job.apply_emails}
        hasExportedCv={pack.documents.some((d) => d.kind === "cv" && d.status === "exported")}
        onSent={() => void load()}
      />

      <Questions appId={id} questions={pack.questions} onReload={load} />

      <section>
        <h2>{t("pack.notes")}</h2>
        <textarea
          rows={3}
          value={notes}
          maxLength={5000}
          aria-label={t("pack.notes")}
          onChange={(e) => {
            setNotes(e.target.value);
            setNotesSaved(false);
          }}
        />
        <div className="actions">
          <button type="button" className="ghost" onClick={saveNotes} disabled={busy}>
            {t("common.save")}
          </button>
          {notesSaved && <span className="saved">{t("prefs.saved")}</span>}
        </div>
      </section>

      {pack.emails.length > 0 && (
        <section>
          <h2>{t("pack.emails")}</h2>
          <ul className="compact-list">
            {pack.emails.map((e) => (
              <li key={e.id}>
                <span className="badge">{t(`email.${e.category}`)}</span> {e.subject}{" "}
                <span className="muted">· {formatDate(e.received_at)}</span>
              </li>
            ))}
          </ul>
          <Link href="/inbox">{t("pack.toInbox")}</Link>
        </section>
      )}

      <section>
        <h2>{t("pack.history")}</h2>
        <ol className="compact-list">
          {pack.events.map((e, i) => (
            <li key={i}>
              {formatDateTime(e.created_at)}: {t(`status.${e.to_status}`)}
              {e.source === "email" && <span className="muted"> ({t("pack.fromEmail")})</span>}
            </li>
          ))}
        </ol>
      </section>

      {error && <p className="error">{t(error)}</p>}

      <section>
        <button type="button" className="danger" onClick={remove} disabled={busy}>
          {t("pack.delete")}
        </button>
      </section>
    </div>
  );
}
