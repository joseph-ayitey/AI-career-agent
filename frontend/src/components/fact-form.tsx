"use client";

import { useState } from "react";

import type { Fact, FactFields, FactType } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { MessageKey } from "@/lib/messages";

/** Which fields each kind of fact has (labels are message keys). */
export const FIELDS: Record<
  FactType,
  {
    title: MessageKey;
    organisation?: MessageKey;
    dates?: "range" | "single";
    level?: MessageKey;
    description?: MessageKey;
  }
> = {
  role: {
    title: "field.role.title",
    organisation: "field.role.organisation",
    dates: "range",
    description: "field.role.description",
  },
  education: {
    title: "field.education.title",
    organisation: "field.education.organisation",
    dates: "range",
    description: "field.education.description",
  },
  certification: {
    title: "field.certification.title",
    organisation: "field.certification.organisation",
    dates: "single",
  },
  skill: { title: "field.skill.title" },
  language: { title: "field.language.title", level: "field.language.level" },
  achievement: { title: "field.achievement.title" },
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
  const { t } = useI18n();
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
      setError(err instanceof Error ? err.message : t("common.error"));
      setBusy(false);
    }
  }

  return (
    <form className="fact-form" onSubmit={handle}>
      <label>
        {t(spec.title)}
        <input name="title" defaultValue={initial?.title ?? ""} required maxLength={500} autoFocus />
      </label>
      {spec.organisation && (
        <label>
          {t(spec.organisation)}
          <input name="organisation" defaultValue={initial?.organisation ?? ""} maxLength={300} />
        </label>
      )}
      {spec.level && (
        <label>
          {t(spec.level)}
          <input name="level" defaultValue={initial?.level ?? ""} maxLength={50} />
        </label>
      )}
      {spec.dates && (
        <div className="row">
          <label>
            {spec.dates === "range" ? t("field.from") : t("field.date")}
            <input
              name="start_date"
              defaultValue={initial?.start_date ?? ""}
              placeholder="2021-03 or 2021"
              pattern={DATE_PATTERN}
              title={t("field.dateHint")}
            />
          </label>
          {spec.dates === "range" && !isCurrent && (
            <label>
              {t("field.to")}
              <input
                name="end_date"
                defaultValue={initial?.end_date ?? ""}
                placeholder="2023-06 or 2023"
                pattern={DATE_PATTERN}
                title={t("field.dateHint")}
              />
            </label>
          )}
        </div>
      )}
      {spec.dates === "range" && (
        <label className="inline">
          <input type="checkbox" checked={isCurrent} onChange={(e) => setIsCurrent(e.target.checked)} />
          <span>{factType === "role" ? t("field.currentRole") : t("field.currentStudy")}</span>
        </label>
      )}
      {spec.description && (
        <label>
          {t(spec.description)}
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
          {busy ? t("common.saving") : submitLabel}
        </button>
        <button type="button" className="ghost" onClick={onCancel} disabled={busy}>
          {t("common.cancel")}
        </button>
      </div>
    </form>
  );
}
