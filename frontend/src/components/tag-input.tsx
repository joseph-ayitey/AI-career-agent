"use client";

import { useId, useState } from "react";

import { useI18n } from "@/lib/i18n";

type Props = {
  label: string;
  hint?: string;
  values: string[];
  onChange: (values: string[]) => void;
  placeholder?: string;
  max?: number;
};

/** A list of short entries: type one, press Enter or comma to add it. */
export function TagInput({ label, hint, values, onChange, placeholder, max = 20 }: Props) {
  const { t } = useI18n();
  const id = useId();
  const [draft, setDraft] = useState("");

  function add(raw: string) {
    const value = raw.trim();
    if (!value || values.length >= max) return;
    if (!values.some((v) => v.toLowerCase() === value.toLowerCase())) onChange([...values, value]);
    setDraft("");
  }

  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {hint && <span className="muted hint">{hint}</span>}
      {values.length > 0 && (
        <ul className="tags" aria-label={label}>
          {values.map((value) => (
            <li key={value} className="tag">
              {value}
              <button
                type="button"
                aria-label={t("tags.remove", { value })}
                onClick={() => onChange(values.filter((v) => v !== value))}
              >
                ×
              </button>
            </li>
          ))}
        </ul>
      )}
      <input
        id={id}
        value={draft}
        placeholder={values.length >= max ? t("tags.max", { max }) : placeholder}
        disabled={values.length >= max}
        maxLength={500}
        onChange={(e) => {
          const text = e.target.value;
          if (text.endsWith(",")) add(text.slice(0, -1));
          else setDraft(text);
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault(); // don't submit the whole form
            add(draft);
          } else if (e.key === "Backspace" && draft === "" && values.length > 0) {
            onChange(values.slice(0, -1));
          }
        }}
        onBlur={() => add(draft)}
      />
    </div>
  );
}
