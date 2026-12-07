"use client";

import { useEffect, useState } from "react";

import { api, type Contact } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export function ContactForm() {
  const { t } = useI18n();
  const [contact, setContact] = useState<Contact | null>(null);
  const [links, setLinks] = useState("");
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState(false);

  useEffect(() => {
    let cancelled = false;
    api
      .contact()
      .then((c) => {
        if (cancelled) return;
        setContact(c);
        setLinks(c.links.join("\n"));
      })
      .catch(() => !cancelled && setError(true));
    return () => {
      cancelled = true;
    };
  }, []);

  if (!contact) return null;

  const field = (key: "full_name" | "email" | "phone" | "city", label: string, type = "text") => (
    <label>
      {label}
      <input
        type={type}
        value={contact[key] ?? ""}
        maxLength={key === "email" ? 320 : 200}
        onChange={(e) => {
          setContact({ ...contact, [key]: e.target.value });
          setSaved(false);
        }}
      />
    </label>
  );

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    setError(false);
    try {
      const result = await api.saveContact({
        ...contact!,
        links: links
          .split("\n")
          .map((l) => l.trim())
          .filter(Boolean)
          .slice(0, 5),
      });
      setContact(result);
      setSaved(true);
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section id="contact">
      <h2>{t("contact.title")}</h2>
      <p className="muted">{t("contact.intro")}</p>
      <form onSubmit={submit}>
        {field("full_name", t("contact.name"))}
        <div className="row">
          {field("email", t("contact.email"), "email")}
          {field("phone", t("contact.phone"), "tel")}
        </div>
        {field("city", t("contact.city"))}
        <label>
          {t("contact.links")}
          <textarea rows={2} value={links} onChange={(e) => setLinks(e.target.value)} />
        </label>
        <p className="muted hint">{t("contact.privacy")}</p>
        <div className="actions">
          <button type="submit" disabled={busy}>
            {busy ? t("common.saving") : t("contact.save")}
          </button>
          {saved && <span className="saved">{t("prefs.saved")}</span>}
        </div>
        {error && <p className="error">{t("common.error")}</p>}
      </form>
    </section>
  );
}
