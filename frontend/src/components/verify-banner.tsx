"use client";

import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import { api, ApiError, type User } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

const PUBLIC = ["/", "/login", "/signup", "/forgot-password", "/reset-password", "/verify-email"];

/** Reminds signed-in people to confirm their email address. */
export function VerifyBanner() {
  const pathname = usePathname();
  const { t } = useI18n();
  const [user, setUser] = useState<User | null>(null);
  const [state, setState] = useState<"idle" | "sent" | "tooMany">("idle");

  useEffect(() => {
    if (PUBLIC.includes(pathname)) return;
    let cancelled = false;
    api
      .me()
      .then((u) => !cancelled && setUser(u))
      .catch(() => !cancelled && setUser(null));
    return () => {
      cancelled = true;
    };
  }, [pathname]);

  if (PUBLIC.includes(pathname) || !user || user.email_verified) return null;

  async function resend() {
    try {
      await api.resendVerification();
      setState("sent");
    } catch (err) {
      setState(err instanceof ApiError && err.status === 429 ? "tooMany" : "idle");
    }
  }

  return (
    <div className="verify-banner" role="status">
      <span>{t("auth.verifyBanner", { email: user.email })}</span>{" "}
      {state === "sent" ? (
        <strong>{t("auth.verifySent")}</strong>
      ) : state === "tooMany" ? (
        <strong>{t("auth.tooMany")}</strong>
      ) : (
        <button type="button" className="link-button" onClick={resend}>
          {t("auth.verifyResend")}
        </button>
      )}
    </div>
  );
}
