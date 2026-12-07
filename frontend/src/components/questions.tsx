"use client";

import { useState } from "react";

import { CopyButton } from "@/components/copy-button";
import { api, type Question } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { MessageKey } from "@/lib/messages";

const CATEGORIES = ["work_authorisation", "salary", "legal_declaration", "health", "diversity"] as const;

function sensitiveKey(category: string | null): MessageKey {
  const c = (CATEGORIES as readonly string[]).includes(category ?? "")
    ? (category as (typeof CATEGORIES)[number])
    : "legal_declaration";
  return `q.sensitive.${c}`;
}

function QuestionItem({ q, onChange, onDelete }: { q: Question; onChange: (q: Question) => void; onDelete: () => void }) {
  const { t } = useI18n();
  const [text, setText] = useState(q.answer ?? "");
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);

  async function save() {
    setBusy(true);
    try {
      onChange(await api.editAnswer(q.id, text));
      setSaved(true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="question">
      <p className="question-text">
        <strong>{q.question}</strong>
      </p>
      {q.state === "sensitive" ? (
        <p className="notice warn-notice">
          <strong>{t("q.answerYourself")}</strong> {t(sensitiveKey(q.sensitive_category))}
        </p>
      ) : q.state === "pending" ? (
        <p className="muted">{t("q.drafting")}</p>
      ) : (
        <>
          {q.state === "no_facts" && <p className="muted hint">{t("q.noFacts")}</p>}
          {q.state === "failed" && <p className="error">{t("q.failed")}</p>}
          {q.state === "drafted" && <p className="muted hint">{t("q.drafted")}</p>}
          <textarea
            rows={4}
            value={text}
            maxLength={5000}
            aria-label={q.question}
            onChange={(e) => {
              setText(e.target.value);
              setSaved(false);
            }}
          />
          <div className="actions">
            {text.trim() && <CopyButton text={text} />}
            {text !== (q.answer ?? "") && (
              <button type="button" className="ghost small" onClick={save} disabled={busy}>
                {t("common.save")}
              </button>
            )}
            {saved && <span className="saved">{t("prefs.saved")}</span>}
          </div>
        </>
      )}
      <button type="button" className="link-button danger-text small-text" onClick={onDelete}>
        {t("q.remove")}
      </button>
    </li>
  );
}

export function Questions({
  appId,
  questions,
  onReload,
}: {
  appId: string;
  questions: Question[];
  onReload: () => Promise<unknown>;
}) {
  const { t } = useI18n();
  const [items, setItems] = useState(questions);
  const [newText, setNewText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const [seen, setSeen] = useState(questions);
  if (seen !== questions) {
    setSeen(questions);
    setItems(questions);
  }

  async function run(fn: () => Promise<void>) {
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

  const draft = () =>
    run(async () => {
      await api.draftAnswers(appId);
      await onReload();
    });

  const add = () =>
    run(async () => {
      const lines = newText
        .split("\n")
        .map((l) => l.trim())
        .filter(Boolean);
      if (lines.length === 0) return;
      await api.addQuestions(appId, lines);
      setNewText("");
      await onReload();
    });

  return (
    <section>
      <h2>{t("q.title")}</h2>
      <p className="muted">{t("q.intro")}</p>
      <div className="actions">
        <button type="button" onClick={draft} disabled={busy}>
          {busy ? t("q.working") : items.length ? t("q.redraft") : t("q.start")}
        </button>
      </div>
      {items.length > 0 && (
        <ul className="questions">
          {items.map((q) => (
            <QuestionItem
              key={q.id}
              q={q}
              onChange={(updated) => setItems(items.map((x) => (x.id === updated.id ? updated : x)))}
              onDelete={() =>
                run(async () => {
                  await api.deleteQuestion(q.id);
                  setItems(items.filter((x) => x.id !== q.id));
                })
              }
            />
          ))}
        </ul>
      )}
      <label>
        {t("q.add")}
        <textarea rows={3} value={newText} onChange={(e) => setNewText(e.target.value)} placeholder={t("q.addHint")} />
      </label>
      <div className="actions">
        <button type="button" className="ghost" onClick={add} disabled={busy || !newText.trim()}>
          {t("q.addButton")}
        </button>
      </div>
      {error && <p className="error">{t("common.error")}</p>}
    </section>
  );
}
