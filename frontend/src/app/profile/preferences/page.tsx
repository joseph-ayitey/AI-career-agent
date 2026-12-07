"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { TagInput } from "@/components/tag-input";
import { api, ApiError, type ContractType, type Preferences, type WorkMode } from "@/lib/api";

const WORK_MODES: { value: WorkMode; label: string }[] = [
  { value: "remote", label: "Remote" },
  { value: "hybrid", label: "Hybrid" },
  { value: "onsite", label: "On site" },
];

const CONTRACT_TYPES: { value: ContractType; label: string }[] = [
  { value: "permanent", label: "Permanent" },
  { value: "temporary", label: "Temporary" },
  { value: "part_time", label: "Part-time" },
  { value: "freelance", label: "Freelance" },
  { value: "internship", label: "Internship" },
];

const CURRENCIES = ["EUR", "GBP", "USD"];

function toggle<T>(list: T[], value: T, on: boolean): T[] {
  return on ? [...list, value] : list.filter((v) => v !== value);
}

export default function PreferencesPage() {
  const router = useRouter();
  const [prefs, setPrefs] = useState<Preferences | null>(null);
  const [salaryText, setSalaryText] = useState("");
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .preferences()
      .then((p) => {
        if (cancelled) return;
        setPrefs(p);
        setSalaryText(p.min_salary === null ? "" : String(p.min_salary));
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 401) router.replace("/login");
        else setError("Could not load your preferences.");
      });
    return () => {
      cancelled = true;
    };
  }, [router]);

  if (!prefs) return <p className="muted">{error ?? "Loading..."}</p>;

  const update = (patch: Partial<Preferences>) => {
    setPrefs({ ...prefs, ...patch });
    setSaved(false);
  };

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const digits = salaryText.replace(/[^\d]/g, "");
    setSaving(true);
    setError(null);
    try {
      const result = await api.savePreferences({ ...prefs!, min_salary: digits ? Number(digits) : null });
      setPrefs(result);
      setSalaryText(result.min_salary === null ? "" : String(result.min_salary));
      setSaved(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save your preferences.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <h1>Job preferences</h1>
      <p className="muted">Tell the agent what you are looking for. You can change this at any time.</p>

      <form onSubmit={onSubmit}>
        <TagInput
          label="Job titles you want"
          hint="Press Enter after each one."
          placeholder="e.g. Data analyst"
          values={prefs.target_titles}
          onChange={(target_titles) => update({ target_titles })}
        />
        <TagInput
          label="Where you want to work"
          hint="Cities, regions or countries."
          placeholder="e.g. Barcelona"
          values={prefs.locations}
          onChange={(locations) => update({ locations })}
        />

        <fieldset>
          <legend>Way of working</legend>
          {WORK_MODES.map((m) => (
            <label key={m.value} className="inline">
              <input
                type="checkbox"
                checked={prefs.work_modes.includes(m.value)}
                onChange={(e) => update({ work_modes: toggle(prefs.work_modes, m.value, e.target.checked) })}
              />
              <span>{m.label}</span>
            </label>
          ))}
        </fieldset>

        <fieldset>
          <legend>Type of contract</legend>
          {CONTRACT_TYPES.map((c) => (
            <label key={c.value} className="inline">
              <input
                type="checkbox"
                checked={prefs.contract_types.includes(c.value)}
                onChange={(e) =>
                  update({ contract_types: toggle(prefs.contract_types, c.value, e.target.checked) })
                }
              />
              <span>{c.label}</span>
            </label>
          ))}
        </fieldset>

        <TagInput
          label="Languages you are happy to work in"
          placeholder="e.g. English"
          values={prefs.work_languages}
          max={10}
          onChange={(work_languages) => update({ work_languages })}
        />

        <div className="field">
          <span className="field-label">Minimum yearly salary (gross, optional)</span>
          <span className="muted hint">
            Used only to filter out jobs that pay less. It is never written into your CV or letters.
          </span>
          <div className="row">
            <input
              aria-label="Minimum yearly salary"
              inputMode="numeric"
              placeholder="e.g. 28000"
              value={salaryText}
              onChange={(e) => {
                setSalaryText(e.target.value);
                setSaved(false);
              }}
            />
            <select
              aria-label="Currency"
              value={prefs.salary_currency}
              onChange={(e) => update({ salary_currency: e.target.value })}
            >
              {CURRENCIES.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          </div>
        </div>

        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <div className="actions">
          <button type="submit" disabled={saving}>
            {saving ? "Saving..." : "Save preferences"}
          </button>
          {saved && (
            <span className="saved" role="status">
              Saved
            </span>
          )}
        </div>
      </form>
    </>
  );
}
