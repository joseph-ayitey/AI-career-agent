"use client";

import { useState } from "react";

import type { Requirement } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

const SHOWN = 5;

export function RequirementList({ requirements }: { requirements: Requirement[] }) {
  const { t } = useI18n();
  const [all, setAll] = useState(false);
  if (requirements.length === 0) return null;
  const visible = all ? requirements : requirements.slice(0, SHOWN);
  return (
    <>
      <ul className="req-list">
        {visible.map((r, i) => (
          <li key={i} className={`req req-${r.status}`}>
            <span className="req-status">{t(`req.${r.status}`)}</span>
            <span>
              <strong>{r.requirement}</strong>
              {r.essential && <span className="badge essential">{t("req.essential")}</span>}
              {r.explanation && <span className="muted req-why"> {r.explanation}</span>}
            </span>
          </li>
        ))}
      </ul>
      {requirements.length > SHOWN && (
        <button type="button" className="link-button" onClick={() => setAll(!all)}>
          {all ? t("ui.showLess") : t("ui.showAll", { count: requirements.length })}
        </button>
      )}
    </>
  );
}
