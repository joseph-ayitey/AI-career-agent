"use client";

import { useState } from "react";

import { useI18n } from "@/lib/i18n";

export function CopyButton({ text, label }: { text: string; label?: string }) {
  const { t } = useI18n();
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  }

  return (
    <button type="button" className="ghost small" onClick={copy} aria-live="polite">
      {copied ? t("ui.copied") : (label ?? t("ui.copy"))}
    </button>
  );
}
