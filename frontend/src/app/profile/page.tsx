"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { FactCard } from "@/components/fact-card";
import { FactForm } from "@/components/fact-form";
import { api, ApiError, type Fact, type FactFields, type FactType } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { MessageKey } from "@/lib/messages";

/** Sections in reading order. "achievement" here means achievements not tied to a role. */
const SECTIONS: { type: FactType; bulk?: boolean }[] = [
  { type: "role" },
  { type: "education" },
  { type: "certification" },
  { type: "skill", bulk: true },
  { type: "language", bulk: true },
  { type: "achievement" },
];

/** Translate an API refusal; the protected-status rule has its own explanation. */
function saveErrorKey(err: unknown): MessageKey {
  if (err instanceof ApiError && err.status === 422) {
    return /authori[sz]ation|immigration|nationality/i.test(err.message) ? "profile.protected" : "common.invalid";
  }
  return "profile.saveError";
}

export default function ProfilePage() {
  const router = useRouter();
  const { t } = useI18n();
  const [facts, setFacts] = useState<Fact[] | null>(null);
  const [onlyPending, setOnlyPending] = useState(false);
  const [demo, setDemo] = useState(false);
  const [adding, setAdding] = useState<{ type: FactType; parentId?: string } | null>(null);
  const [error, setError] = useState<MessageKey | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .profile()
      .then((p) => {
        if (cancelled) return;
        setFacts(p.facts);
        setDemo(p.demo_mode);
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 401) router.replace("/login");
        else setError("profile.loadError");
      });
    return () => {
      cancelled = true;
    };
  }, [router]);

  if (facts === null) return <p className="muted">{error ? t(error) : t("common.loading")}</p>;

  const replace = (updated: Fact) => setFacts((all) => all!.map((f) => (f.id === updated.id ? updated : f)));

  async function guarded(action: () => Promise<void>) {
    setError(null);
    try {
      await action();
    } catch (err) {
      const key = saveErrorKey(err);
      setError(key);
      throw new Error(t(key)); // forms show this message next to their fields
    }
  }

  const onVerify = (fact: Fact, verified: boolean) =>
    guarded(async () => replace(await api.updateFact(fact.id, { verified })));

  const onSave = (fact: Fact, fields: FactFields & { title: string }) =>
    guarded(async () => replace(await api.updateFact(fact.id, { ...fields, verified: true })));

  const onDelete = (fact: Fact) =>
    guarded(async () => {
      await api.deleteFact(fact.id);
      setFacts((all) => all!.filter((f) => f.id !== fact.id && f.parent_id !== fact.id));
    });

  const onAdd = (type: FactType, parentId: string | undefined, fields: FactFields & { title: string }) =>
    guarded(async () => {
      const created = await api.addFact({ ...fields, fact_type: type, parent_id: parentId ?? null });
      setFacts((all) => [...all!, created]);
      setAdding(null);
    });

  async function confirmAll(type: FactType) {
    const pending = facts!.filter((f) => f.fact_type === type && !f.verified && !f.parent_id);
    await guarded(async () => {
      for (const fact of pending) replace(await api.updateFact(fact.id, { verified: true }));
    }).catch(() => undefined);
  }

  const total = facts.length;
  const confirmed = facts.filter((f) => f.verified).length;
  const pendingCount = total - confirmed;
  const percent = total ? Math.round((confirmed / total) * 100) : 0;
  const visible = (f: Fact) => !onlyPending || !f.verified;
  const cardProps = { onVerify, onSave, onDelete };

  if (total === 0) {
    return (
      <>
        <h1>{t("profile.title")}</h1>
        <div className="panel">
          <p>{t("profile.empty")}</p>
          <div className="actions">
            <Link className="button" href="/profile/cv">
              {t("profile.uploadCta")}
            </Link>
            <button className="ghost" onClick={() => setAdding({ type: "role" })}>
              {t("profile.addByHand")}
            </button>
          </div>
        </div>
        {adding && (
          <FactForm
            factType={adding.type}
            submitLabel={t("common.add")}
            onSubmit={(fields) => onAdd(adding.type, undefined, fields)}
            onCancel={() => setAdding(null)}
          />
        )}
      </>
    );
  }

  return (
    <div className="wide">
      <h1>{t("profile.title")}</h1>
      <p className="muted">{t("profile.intro")}</p>
      {demo && <p className="notice demo-notice">{t("demo.banner")}</p>}

      <div className="progress-panel" role="status" aria-live="polite">
        <div className="progress-text">
          <strong>{t("profile.progress", { done: confirmed, total })}</strong>
          <span className="muted">
            {pendingCount === 0 ? t("profile.allDone") : t("profile.left", { count: pendingCount })}
          </span>
        </div>
        <div className="progress" aria-hidden="true">
          <div className="progress-bar" style={{ width: `${percent}%` }} />
        </div>
        <label className="inline">
          <input type="checkbox" checked={onlyPending} onChange={(e) => setOnlyPending(e.target.checked)} />
          <span>{t("profile.onlyPending")}</span>
        </label>
      </div>

      {error && (
        <p className="error" role="alert">
          {t(error)}
        </p>
      )}

      {SECTIONS.map((section) => {
        const items = facts.filter((f) => f.fact_type === section.type && !f.parent_id);
        const shown = items.filter(
          (f) => visible(f) || facts.some((c) => c.parent_id === f.id && visible(c)),
        );
        const pendingHere = items.filter((f) => !f.verified).length;
        return (
          <section key={section.type} aria-labelledby={`h-${section.type}`}>
            <div className="section-head">
              <h2 id={`h-${section.type}`}>{t(`section.${section.type}`)}</h2>
              {section.bulk && pendingHere > 1 && (
                <button className="ghost" onClick={() => void confirmAll(section.type)}>
                  {t("profile.confirmAll", { count: pendingHere })}
                </button>
              )}
            </div>
            {items.length === 0 && <p className="muted">{t("profile.nothingYet")}</p>}
            {items.length > 0 && shown.length === 0 && <p className="muted">{t("profile.allConfirmed")}</p>}
            <ul className={`facts ${section.bulk ? "compact-list" : ""}`}>
              {shown.map((fact) => {
                const children = facts.filter((c) => c.parent_id === fact.id && visible(c));
                return (
                  <FactCard key={fact.id} fact={fact} compact={section.bulk} {...cardProps}>
                    {section.type === "role" && (
                      <div className="children">
                        {children.length > 0 && (
                          <ul className="facts">
                            {children.map((child) => (
                              <FactCard key={child.id} fact={child} {...cardProps} />
                            ))}
                          </ul>
                        )}
                        {adding?.parentId === fact.id ? (
                          <FactForm
                            factType="achievement"
                            submitLabel={t("common.add")}
                            onSubmit={(fields) => onAdd("achievement", fact.id, fields)}
                            onCancel={() => setAdding(null)}
                          />
                        ) : (
                          <button
                            className="link-button"
                            onClick={() => setAdding({ type: "achievement", parentId: fact.id })}
                          >
                            {t("profile.addInRole")}
                          </button>
                        )}
                      </div>
                    )}
                  </FactCard>
                );
              })}
            </ul>
            {adding?.type === section.type && !adding.parentId ? (
              <FactForm
                factType={section.type}
                submitLabel={t("common.add")}
                onSubmit={(fields) => onAdd(section.type, undefined, fields)}
                onCancel={() => setAdding(null)}
              />
            ) : (
              <button className="link-button" onClick={() => setAdding({ type: section.type })}>
                {t(`add.${section.type}`)}
              </button>
            )}
          </section>
        );
      })}

      {pendingCount === 0 && (
        <div className="panel">
          <p>{t("profile.readyText")}</p>
          <div className="actions">
            <Link className="button" href="/profile/preferences">
              {t("profile.readyCta")}
            </Link>
            <Link className="button secondary" href="/jobs">
              {t("profile.toJobs")}
            </Link>
          </div>
        </div>
      )}
    </div>
  );
}
