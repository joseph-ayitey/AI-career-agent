"use client";

import { useState } from "react";

import { FactForm } from "@/components/fact-form";
import type { Fact, FactFields } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { MessageKey } from "@/lib/messages";

/** "2021-03" -> "03/2021"; "2021" stays "2021" (European order). */
export function formatDate(value: string | null): string | null {
  if (!value) return null;
  const [year, month] = value.split("-");
  return month ? `${month}/${year}` : year;
}

type T = (key: MessageKey, vars?: Record<string, string | number>) => string;

function dateRange(fact: Fact, t: T): string | null {
  const start = formatDate(fact.start_date);
  const end = fact.is_current ? t("fact.present") : formatDate(fact.end_date);
  if (fact.fact_type === "certification") return start;
  if (start && end) return t("fact.range", { start, end });
  return start ?? (end ? t("fact.until", { date: end }) : null);
}

type Props = {
  fact: Fact;
  onVerify: (fact: Fact, verified: boolean) => Promise<void>;
  onSave: (fact: Fact, fields: FactFields & { title: string }) => Promise<void>;
  onDelete: (fact: Fact) => Promise<void>;
  compact?: boolean;
  children?: React.ReactNode;
};

export function FactCard({ fact, onVerify, onSave, onDelete, compact, children }: Props) {
  const { t } = useI18n();
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    try {
      await action();
    } catch {
      // The page shows the error message; nothing more to do here.
    } finally {
      setBusy(false);
    }
  }

  function confirmDelete() {
    const extra = fact.fact_type === "role" ? t("fact.removeRoleExtra") : "";
    if (window.confirm(t("fact.removeConfirm", { title: fact.title }) + extra)) void run(() => onDelete(fact));
  }

  const meta = [fact.organisation, fact.level, dateRange(fact, t)].filter(Boolean).join(" · ");

  return (
    <li className={`fact ${fact.verified ? "verified" : "pending"} ${compact ? "compact" : ""}`}>
      {editing ? (
        <FactForm
          factType={fact.fact_type}
          initial={fact}
          submitLabel={t("fact.saveConfirm")}
          onSubmit={async (fields) => {
            await onSave(fact, fields);
            setEditing(false);
          }}
          onCancel={() => setEditing(false)}
        />
      ) : (
        <div className="fact-body">
          <div className="fact-text">
            <span className={`badge ${fact.verified ? "ok" : "todo"}`}>
              {fact.verified ? t("fact.confirmed") : t("fact.toCheck")}
            </span>
            <strong className="fact-title">{fact.title}</strong>
            {meta && <span className="muted fact-meta">{meta}</span>}
            {fact.description && <p className="fact-description">{fact.description}</p>}
          </div>
          <div className="fact-actions">
            {fact.verified ? (
              <button className="ghost" disabled={busy} onClick={() => void run(() => onVerify(fact, false))}>
                {t("fact.undo")}
              </button>
            ) : (
              <button disabled={busy} onClick={() => void run(() => onVerify(fact, true))}>
                {t("fact.confirm")}
              </button>
            )}
            <button className="ghost" disabled={busy} onClick={() => setEditing(true)}>
              {t("fact.edit")}
            </button>
            <button className="ghost danger-text" disabled={busy} onClick={confirmDelete}>
              {t("fact.remove")}
            </button>
          </div>
        </div>
      )}
      {children}
    </li>
  );
}
