"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { FactCard } from "@/components/fact-card";
import { FactForm } from "@/components/fact-form";
import { api, ApiError, type Fact, type FactFields, type FactType } from "@/lib/api";

/** Sections in reading order. "achievement" here means achievements not tied to a role. */
const SECTIONS: { type: FactType; heading: string; addLabel: string; bulk?: boolean }[] = [
  { type: "role", heading: "Work experience", addLabel: "Add a role" },
  { type: "education", heading: "Education", addLabel: "Add education" },
  { type: "certification", heading: "Certificates", addLabel: "Add a certificate" },
  { type: "skill", heading: "Skills", addLabel: "Add a skill", bulk: true },
  { type: "language", heading: "Languages", addLabel: "Add a language", bulk: true },
  { type: "achievement", heading: "Other achievements", addLabel: "Add an achievement" },
];

export default function ProfilePage() {
  const router = useRouter();
  const [facts, setFacts] = useState<Fact[] | null>(null);
  const [onlyPending, setOnlyPending] = useState(false);
  const [adding, setAdding] = useState<{ type: FactType; parentId?: string } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .profile()
      .then((p) => !cancelled && setFacts(p.facts))
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 401) router.replace("/login");
        else setError("Could not load your profile.");
      });
    return () => {
      cancelled = true;
    };
  }, [router]);

  if (facts === null) return <p className="muted">{error ?? "Loading..."}</p>;

  const replace = (updated: Fact) => setFacts((all) => all!.map((f) => (f.id === updated.id ? updated : f)));

  async function guarded(action: () => Promise<void>) {
    setError(null);
    try {
      await action();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save your change.");
      throw err;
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
        <h1>Your profile</h1>
        <div className="panel">
          <p>Your profile is empty. Upload your CV and the agent will list your experience for you to check.</p>
          <div className="actions">
            <Link className="button" href="/profile/cv">
              Upload my CV
            </Link>
            <button className="ghost" onClick={() => setAdding({ type: "role" })}>
              Or add facts by hand
            </button>
          </div>
        </div>
        {adding && (
          <FactForm
            factType={adding.type}
            submitLabel="Add"
            onSubmit={(fields) => onAdd(adding.type, undefined, fields)}
            onCancel={() => setAdding(null)}
          />
        )}
      </>
    );
  }

  return (
    <div className="wide">
      <h1>Your profile</h1>
      <p className="muted">
        Check each fact the agent found in your CV. Only confirmed facts are ever used in your applications.
        Fix anything that is wrong, and remove anything you don&apos;t want to share.
      </p>

      <div className="progress-panel" role="status" aria-live="polite">
        <div className="progress-text">
          <strong>
            {confirmed} of {total} confirmed
          </strong>
          <span className="muted">{pendingCount === 0 ? "All done, thank you." : `${pendingCount} left to check`}</span>
        </div>
        <div className="progress" aria-hidden="true">
          <div className="progress-bar" style={{ width: `${percent}%` }} />
        </div>
        <label className="inline">
          <input type="checkbox" checked={onlyPending} onChange={(e) => setOnlyPending(e.target.checked)} />
          <span>Show only facts left to check</span>
        </label>
      </div>

      {error && (
        <p className="error" role="alert">
          {error}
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
              <h2 id={`h-${section.type}`}>{section.heading}</h2>
              {section.bulk && pendingHere > 1 && (
                <button className="ghost" onClick={() => void confirmAll(section.type)}>
                  Confirm all {pendingHere}
                </button>
              )}
            </div>
            {items.length === 0 && <p className="muted">Nothing here yet.</p>}
            {items.length > 0 && shown.length === 0 && <p className="muted">All confirmed.</p>}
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
                            submitLabel="Add"
                            onSubmit={(fields) => onAdd("achievement", fact.id, fields)}
                            onCancel={() => setAdding(null)}
                          />
                        ) : (
                          <button
                            className="link-button"
                            onClick={() => setAdding({ type: "achievement", parentId: fact.id })}
                          >
                            + Add an achievement in this role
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
                submitLabel="Add"
                onSubmit={(fields) => onAdd(section.type, undefined, fields)}
                onCancel={() => setAdding(null)}
              />
            ) : (
              <button className="link-button" onClick={() => setAdding({ type: section.type })}>
                + {section.addLabel}
              </button>
            )}
          </section>
        );
      })}

      {pendingCount === 0 && (
        <div className="panel">
          <p>
            Your profile is ready. Next, tell the agent what kind of job you are looking for.
          </p>
          <Link className="button" href="/profile/preferences">
            Set my job preferences
          </Link>
        </div>
      )}
    </div>
  );
}
