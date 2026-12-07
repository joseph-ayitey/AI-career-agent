"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { ContactForm } from "@/components/contact-form";
import { TagInput } from "@/components/tag-input";
import { api, ApiError, type ContractType, type Preferences, type WorkMode } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { MessageKey } from "@/lib/messages";

const WORK_MODES: WorkMode[] = ["remote", "hybrid", "onsite"];
const CONTRACT_TYPES: ContractType[] = ["permanent", "temporary", "part_time", "freelance", "internship"];

const CURRENCIES = ["EUR", "GBP", "USD"];

function toggle<T>(list: T[], value: T, on: boolean): T[] {
  return on ? [...list, value] : list.filter((v) => v !== value);
}

export default function PreferencesPage() {
  const router = useRouter();
  const { t } = useI18n();
  const [prefs, setPrefs] = useState<Preferences | null>(null);
  const [salaryText, setSalaryText] = useState("");
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<MessageKey | null>(null);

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
        else setError("prefs.loadError");
      });
    return () => {
      cancelled = true;
    };
  }, [router]);

  if (!prefs) return <p className="muted">{error ? t(error) : t("common.loading")}</p>;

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
      setError(err instanceof ApiError && err.status === 422 ? "common.invalid" : "prefs.saveError");
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <h1>{t("prefs.title")}</h1>
      <p className="muted">{t("prefs.intro")}</p>

      <form onSubmit={onSubmit}>
        <TagInput
          label={t("prefs.titles")}
          hint={t("prefs.titlesHint")}
          placeholder={t("prefs.titlesPlaceholder")}
          values={prefs.target_titles}
          onChange={(target_titles) => update({ target_titles })}
        />
        <TagInput
          label={t("prefs.locations")}
          hint={t("prefs.locationsHint")}
          placeholder={t("prefs.locationsPlaceholder")}
          values={prefs.locations}
          onChange={(locations) => update({ locations })}
        />

        <fieldset>
          <legend>{t("prefs.workMode")}</legend>
          {WORK_MODES.map((m) => (
            <label key={m} className="inline">
              <input
                type="checkbox"
                checked={prefs.work_modes.includes(m)}
                onChange={(e) => update({ work_modes: toggle(prefs.work_modes, m, e.target.checked) })}
              />
              <span>{t(`prefs.${m}`)}</span>
            </label>
          ))}
        </fieldset>

        <fieldset>
          <legend>{t("prefs.contract")}</legend>
          {CONTRACT_TYPES.map((c) => (
            <label key={c} className="inline">
              <input
                type="checkbox"
                checked={prefs.contract_types.includes(c)}
                onChange={(e) => update({ contract_types: toggle(prefs.contract_types, c, e.target.checked) })}
              />
              <span>{t(`prefs.${c}`)}</span>
            </label>
          ))}
        </fieldset>

        <TagInput
          label={t("prefs.languages")}
          placeholder={t("prefs.languagesPlaceholder")}
          values={prefs.work_languages}
          max={10}
          onChange={(work_languages) => update({ work_languages })}
        />

        <div className="field">
          <span className="field-label">{t("prefs.salary")}</span>
          <span className="muted hint">{t("prefs.salaryHint")}</span>
          <div className="row">
            <input
              aria-label={t("prefs.salary")}
              inputMode="numeric"
              placeholder={t("prefs.salaryPlaceholder")}
              value={salaryText}
              onChange={(e) => {
                setSalaryText(e.target.value);
                setSaved(false);
              }}
            />
            <select
              aria-label={t("prefs.currency")}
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
            {t(error)}
          </p>
        )}
        <div className="actions">
          <button type="submit" disabled={saving}>
            {saving ? t("common.saving") : t("prefs.save")}
          </button>
          {saved && (
            <span className="saved" role="status">
              {t("prefs.saved")}
            </span>
          )}
        </div>
      </form>

      <ContactForm />
    </>
  );
}
