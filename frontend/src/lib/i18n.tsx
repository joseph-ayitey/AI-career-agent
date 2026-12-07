"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { api, ApiError } from "@/lib/api";
import { LANGUAGES, MESSAGES, type Lang, type MessageKey } from "@/lib/messages";

type Vars = Record<string, string | number>;

type I18n = {
  lang: Lang;
  setLang: (lang: Lang) => void;
  /** Use the language saved on the account (after login), without saving it again. */
  adoptAccountLang: (lang: string) => void;
  t: (key: MessageKey, vars?: Vars) => string;
};

const STORAGE_KEY = "lang";
const I18nContext = createContext<I18n | null>(null);

function isLang(value: unknown): value is Lang {
  return LANGUAGES.some((l) => l.code === value);
}

function browserLang(): Lang {
  const stored = window.localStorage.getItem(STORAGE_KEY);
  if (isLang(stored)) return stored;
  const preferred = navigator.language.slice(0, 2);
  return isLang(preferred) ? preferred : "en";
}

export function I18nProvider({ children }: { children: React.ReactNode }) {
  // Start in English so the first render matches the prerendered page, then switch.
  const [lang, setLangState] = useState<Lang>("en");

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reads browser-only storage once
    setLangState(browserLang());
    // A signed-in user's saved language wins over the browser's.
    api
      .me()
      .then((user) => {
        if (isLang(user.language)) {
          setLangState(user.language);
          window.localStorage.setItem(STORAGE_KEY, user.language);
        }
      })
      .catch(() => undefined); // signed out: keep the browser choice
  }, []);

  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

  const setLang = useCallback((next: Lang) => {
    setLangState(next);
    window.localStorage.setItem(STORAGE_KEY, next);
    api.setLanguage(next).catch((err) => {
      if (!(err instanceof ApiError && err.status === 401)) console.warn("Could not save language", err);
    });
  }, []);

  const adoptAccountLang = useCallback((next: string) => {
    if (!isLang(next)) return;
    setLangState(next);
    window.localStorage.setItem(STORAGE_KEY, next);
  }, []);

  const t = useCallback(
    (key: MessageKey, vars?: Vars) => {
      let text = MESSAGES[lang][key] ?? MESSAGES.en[key] ?? key;
      if (vars) for (const [name, value] of Object.entries(vars)) text = text.replaceAll(`{${name}}`, String(value));
      return text;
    },
    [lang],
  );

  const value = useMemo(() => ({ lang, setLang, adoptAccountLang, t }), [lang, setLang, adoptAccountLang, t]);
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18n {
  const ctx = useContext(I18nContext);
  if (!ctx) throw new Error("useI18n must be used inside I18nProvider");
  return ctx;
}
