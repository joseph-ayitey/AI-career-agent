"use client";

import { useState } from "react";

import type { Fact, FactFields, FactType } from "@/lib/api";

/** Which fields each kind of fact has, and what to call them. */
export const FIELDS: Record<
  FactType,
  { title: string; organisation?: string; dates?: "range" | "single"; level?: string; description?: string }
> = {
  role: { title: "Job title", organisation: "Employer", dates: "range", description: "Responsibilities" },
  education: { title: "Qualification", organisation: "School or university", dates: "range", description: "Details" },
  certification: { title: "Certificate", organisation: "Issued by", dates: "single" },
  skill: { title: "Skill" },
  language: { title: "Language", level: "Level (e.g. native, C1, fluent)" },
  achievement: { title: "Achievement" },
};

const DATE_PATTERN = "\\d{4}(-(0[1-9]|1[0-2]))?";

type Props = {
  factType: FactType;
  initial?: Fact;
  submitLabel: string;
  onSubmit: (fields: FactFields & { title: string }) => Promise<void>;
  onCancel: () => void;
};

export function FactForm({ factType, initial, submitLabel, onSubmit, onCancel }: Props) {
  const spec = FIELDS[factType];
  const [isCurrent, setIsCurrent] = useState(initial?.is_current ?? false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handle(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const text = (name: string) => {
      const value = String(form.get(name) ?? "").trim();
      return value === "" ? null : value;
    };
    const fields: FactFields & { title: string } = { title: text("title") ?? "" };
    if (spec.organisation) fields.organisation = text("organisation");
    if (spec.description) fields.description = text("description");
    if (spec.level) fields.level = text("level");
    if (spec.dates) {
      fields.start_date = text("start_date");
      if (spec.dates === "range") {
        fields.is_current = isCurrent;
        fields.end_date = isCurrent ? null : text("end_date");
      }
    }
    setBusy(true);
    setError(null);
    try {
      await onSubmit(fields);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save.");
      setBusy(false);
    }
  }

  return (
    <form className="fact-form" onSubmit={handle}>
      <label>
        {spec.title}
        <input name="title" defaultValue={initial?.title ?? ""} required maxLength={500} autoFocus />
      </label>
      {spec.organisation && (
        <label>
          {spec.organisation}
          <input name="organisation" defaultValue={initial?.organisation ?? ""} maxLength={300} />
        </label>
      )}
      {spec.level && (
        <label>
          {spec.level}
          <input name="level" defaultValue={initial?.level ?? ""} maxLength={50} />
        </label>
      )}
      {spec.dates && (
        <div className="row">
          <label>
            {spec.dates === "range" ? "From" : "Date"}
            <input
              name="start_date"
              defaultValue={initial?.start_date ?? ""}
              placeholder="2021-03 or 2021"
              pattern={DATE_PATTERN}
              title="Year, or year and month: 2021 or 2021-03"
            />
          </label>
          {spec.dates === "range" && !isCurrent && (
            <label>
              To
              <input
                name="end_date"
                defaultValue={initial?.end_date ?? ""}
                placeholder="2023-06 or 2023"
                pattern={DATE_PATTERN}
                title="Year, or year and month: 2023 or 2023-06"
              />
            </label>
          )}
        </div>
      )}
      {spec.dates === "range" && (
        <label className="inline">
          <input type="checkbox" checked={isCurrent} onChange={(e) => setIsCurrent(e.target.checked)} />
          <span>{factType === "role" ? "I work here now" : "I study here now"}</span>
        </label>
      )}
      {spec.description && (
        <label>
          {spec.description}
          <textarea name="description" defaultValue={initial?.description ?? ""} rows={3} maxLength={5000} />
        </label>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="actions">
        <button type="submit" disabled={busy}>
          {busy ? "Saving..." : submitLabel}
        </button>
        <button type="button" className="ghost" onClick={onCancel} disabled={busy}>
          Cancel
        </button>
      </div>
    </form>
  );
}
