"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { api, ApiError, CV_ERRORS, type CvUpload } from "@/lib/api";

const MAX_MB = 5;
const POLL_MS = 2000;

type Stage = "loading" | "needs-consent" | "ready" | "uploading" | "reading";

export default function UploadCvPage() {
  const router = useRouter();
  const fileInput = useRef<HTMLInputElement>(null);
  const [stage, setStage] = useState<Stage>("loading");
  const [pendingFacts, setPendingFacts] = useState(0);
  const [upload, setUpload] = useState<CvUpload | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Load consent and current profile state.
  useEffect(() => {
    let cancelled = false;
    Promise.all([api.consents(), api.profile()])
      .then(([consents, profile]) => {
        if (cancelled) return;
        const granted = consents.some((c) => c.consent_type === "cv_processing" && c.granted);
        setPendingFacts(profile.pending_count);
        const latest = profile.latest_upload;
        if (latest && (latest.status === "uploaded" || latest.status === "processing")) {
          setUpload(latest);
          setStage("reading");
        } else {
          if (latest?.status === "failed") setError(CV_ERRORS[latest.error ?? "error"] ?? CV_ERRORS.error);
          setStage(granted ? "ready" : "needs-consent");
        }
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 401) router.replace("/login");
        else setError("Could not load your profile.");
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
          setError(CV_ERRORS[current.error ?? "error"] ?? CV_ERRORS.error);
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
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save your choice.");
    }
  }

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const file = fileInput.current?.files?.[0];
    if (!file) return;
    if (file.size > MAX_MB * 1024 * 1024) {
      setError(`The file is larger than ${MAX_MB} MB.`);
      return;
    }
    setError(null);
    setStage("uploading");
    try {
      const created = await api.uploadCv(file);
      setUpload(created);
      setStage("reading");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Upload failed. Please try again.");
      setStage("ready");
    }
  }

  if (stage === "loading") return <p className="muted">{error ?? "Loading..."}</p>;

  return (
    <>
      <h1>Upload your CV</h1>
      <p className="muted">
        The agent reads your CV and turns it into a list of facts: your roles, education, skills and
        languages. You then check each fact. Nothing is used until you have confirmed it.
      </p>

      {stage === "needs-consent" && (
        <div className="panel">
          <h2>First, your permission</h2>
          <p>
            To read your CV, the agent sends its text to an AI service (Anthropic&apos;s Claude). You
            can withdraw this permission at any time on your{" "}
            <Link href="/account">account page</Link>.
          </p>
          <p className="muted">
            We never store work authorisation, immigration status or nationality, even if your CV
            mentions them.
          </p>
          <button onClick={() => void giveConsent()}>Allow the agent to read my CV</button>
        </div>
      )}

      {(stage === "ready" || stage === "uploading") && (
        <form onSubmit={onSubmit}>
          <label>
            Your CV (PDF or Word, up to {MAX_MB} MB)
            <input
              ref={fileInput}
              type="file"
              name="file"
              accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
              required
            />
          </label>
          {pendingFacts > 0 && (
            <p className="notice">
              You have {pendingFacts} facts still waiting for review. A new CV replaces them. Facts
              you have already confirmed are kept.
            </p>
          )}
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          <button type="submit" disabled={stage === "uploading"}>
            {stage === "uploading" ? "Uploading..." : "Upload and read my CV"}
          </button>
        </form>
      )}

      {stage === "reading" && (
        <div className="panel" role="status" aria-live="polite">
          <div className="spinner" aria-hidden="true" />
          <h2>Reading your CV</h2>
          <p className="muted">
            This usually takes under a minute. You can stay on this page; we&apos;ll take you to your
            profile when it&apos;s ready.
          </p>
        </div>
      )}

      {stage === "needs-consent" && error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </>
  );
}
