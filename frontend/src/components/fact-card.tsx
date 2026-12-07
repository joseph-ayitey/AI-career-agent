"use client";

import { useState } from "react";

import { FactForm } from "@/components/fact-form";
import type { Fact, FactFields } from "@/lib/api";

/** "2021-03" -> "03/2021"; "2021" stays "2021" (European order). */
export function formatDate(value: string | null): string | null {
  if (!value) return null;
  const [year, month] = value.split("-");
  return month ? `${month}/${year}` : year;
}

function dateRange(fact: Fact): string | null {
  const start = formatDate(fact.start_date);
  const end = fact.is_current ? "present" : formatDate(fact.end_date);
  if (fact.fact_type === "certification") return start;
  if (start && end) return `${start} to ${end}`;
  return start ?? (end ? `until ${end}` : null);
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
    const extra = fact.fact_type === "role" ? " Achievements listed under it are removed too." : "";
    if (window.confirm(`Remove "${fact.title}" from your profile?${extra}`)) void run(() => onDelete(fact));
  }

  const meta = [fact.organisation, fact.level, dateRange(fact)].filter(Boolean).join(" · ");

  return (
    <li className={`fact ${fact.verified ? "verified" : "pending"} ${compact ? "compact" : ""}`}>
      {editing ? (
        <FactForm
          factType={fact.fact_type}
          initial={fact}
          submitLabel="Save and confirm"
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
              {fact.verified ? "Confirmed" : "To check"}
            </span>
            <strong className="fact-title">{fact.title}</strong>
            {meta && <span className="muted fact-meta">{meta}</span>}
            {fact.description && <p className="fact-description">{fact.description}</p>}
          </div>
          <div className="fact-actions">
            {fact.verified ? (
              <button className="ghost" disabled={busy} onClick={() => void run(() => onVerify(fact, false))}>
                Undo
              </button>
            ) : (
              <button disabled={busy} onClick={() => void run(() => onVerify(fact, true))}>
                Confirm
              </button>
            )}
            <button className="ghost" disabled={busy} onClick={() => setEditing(true)}>
              Edit
            </button>
            <button className="ghost danger-text" disabled={busy} onClick={confirmDelete}>
              Remove
            </button>
          </div>
        </div>
      )}
      {children}
    </li>
  );
}
