"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { api, ApiError, cvErrorCode, type CvUpload } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { MessageKey } from "@/lib/messages";

const MAX_MB = 5;
const POLL_MS = 2000;

type Stage = "loading" | "needs-consent" | "ready" | "uploading" | "reading";

/** What to show for each upload refusal from the API. */
const UPLOAD_ERRORS: Record<number, MessageKey> = {
  403: "cv.needsConsent",
  409: "cv.busy",
  413: "cv.tooLarge",
  415: "cv.wrongType",
};

export default function UploadCvPage() {
  const router = useRouter();
  const { t } = useI18n();
  const fileInput = useRef<HTMLInputElement>(null);
  const [stage, setStage] = useState<Stage>("loading");
  const [pendingFacts, setPendingFacts] = useState(0);
  const [demo, setDemo] = useState(false);
  const [upload, setUpload] = useState<CvUpload | null>(null);
  // Message key (plus values) rather than text, so it follows a language switch.
  const [error, setError] = useState<MessageKey | null>(null);

  // Load consent and current profile state.
  useEffect(() => {
    let cancelled = false;
    Promise.all([api.consents(), api.profile()])
      .then(([consents, profile]) => {
        if (cancelled) return;
        const granted = consents.some((c) => c.consent_type === "cv_processing" && c.granted);
        setPendingFacts(profile.pending_count);
        setDemo(profile.demo_mode);
        const latest = profile.latest_upload;
        if (latest && (latest.status === "uploaded" || latest.status === "processing")) {
          setUpload(latest);
          setStage("reading");
        } else {
          if (latest?.status === "failed") setError(`cvError.${cvErrorCode(latest.error)}`);
          setStage(granted ? "ready" : "needs-consent");
        }
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 401) router.replace("/login");
        else setError("cv.loadError");
      });
    return () => {
      cancelled = true;
    };
  }, [router]);

  // While the CV is being read, check its status every few seconds.
  useEffect(() => {
    if (stage !== "reading" || !upload) return;
    const timer = setInterval(async () => {
      try {
        const current = await api.cvUpload(upload.id);
        if (current.status === "extracted") {
          clearInterval(timer);
          router.push("/profile");
        } else if (current.status === "failed") {
          clearInterval(timer);
          setError(`cvError.${cvErrorCode(current.error)}`);
          setStage("ready");
        }
      } catch {
        // A missed check is fine; the next one will try again.
      }
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [stage, upload, router]);

  async function giveConsent() {
    setError(null);
    try {
      await api.setConsent("cv_processing", true);
      setStage("ready");
    } catch {
      setError("account.saveError");
    }
  }

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const file = fileInput.current?.files?.[0];
    if (!file) return;
    if (file.size > MAX_MB * 1024 * 1024) {
      setError("cv.tooLarge");
      return;
    }
    setError(null);
    setStage("uploading");
    try {
      const created = await api.uploadCv(file);
      setUpload(created);
      setStage("reading");
    } catch (err) {
      setError((err instanceof ApiError && UPLOAD_ERRORS[err.status]) || "common.error");
      setStage("ready");
    }
  }

  const errorText = error && t(error, { mb: MAX_MB });

  if (stage === "loading") return <p className="muted">{errorText ?? t("common.loading")}</p>;

  return (
    <>
      <h1>{t("cv.title")}</h1>
      <p className="muted">{t("cv.intro")}</p>
      {demo && <p className="notice demo-notice">{t("demo.banner")}</p>}

      {stage === "needs-consent" && (
        <div className="panel">
          <h2>{t("cv.consentTitle")}</h2>
          <p>{t("cv.consentText")}</p>
          <p className="muted">{t("cv.consentNote")}</p>
          <div className="actions">
            <button onClick={() => void giveConsent()}>{t("cv.consentButton")}</button>
            <Link className="button ghost-link" href="/account">
              {t("nav.account")}
            </Link>
          </div>
        </div>
      )}

      {(stage === "ready" || stage === "uploading") && (
        <form onSubmit={onSubmit}>
          <label>
            {t("cv.fileLabel", { mb: MAX_MB })}
            <input
              ref={fileInput}
              type="file"
              name="file"
              accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
              required
            />
          </label>
          {pendingFacts > 0 && (
            <p className="notice">{t("cv.pendingWarning", { count: pendingFacts })}</p>
          )}
          {errorText && (
            <p className="error" role="alert">
              {errorText}
            </p>
          )}
          <button type="submit" disabled={stage === "uploading"}>
            {stage === "uploading" ? t("cv.uploading") : t("cv.submit")}
          </button>
        </form>
      )}

      {stage === "reading" && (
        <div className="panel" role="status" aria-live="polite">
          <div className="spinner" aria-hidden="true" />
          <h2>{t("cv.readingTitle")}</h2>
          <p className="muted">{t("cv.readingText")}</p>
        </div>
      )}

      {stage === "needs-consent" && errorText && (
        <p className="error" role="alert">
          {errorText}
        </p>
      )}
    </>
  );
}
