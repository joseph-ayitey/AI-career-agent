"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { useI18n } from "@/lib/i18n";
import { LANGUAGES, type Lang, type MessageKey } from "@/lib/messages";

const LINKS: { href: string; label: MessageKey }[] = [
  { href: "/profile", label: "nav.profile" },
  { href: "/profile/cv", label: "nav.upload" },
  { href: "/profile/preferences", label: "nav.preferences" },
  { href: "/jobs", label: "nav.jobs" },
  { href: "/tracker", label: "nav.tracker" },
  { href: "/inbox", label: "nav.inbox" },
  { href: "/account", label: "nav.account" },
];

const SIGNED_OUT = ["/", "/login", "/signup"];

export function NavLinks() {
  const pathname = usePathname();
  const { t, lang, setLang } = useI18n();
  return (
    <>
      {!SIGNED_OUT.includes(pathname) && (
        <nav className="nav" aria-label="Main">
          {LINKS.map((link) => (
            <Link
              key={link.href}
              href={link.href}
              className={pathname === link.href || (link.href !== "/profile" && pathname.startsWith(link.href + "/")) ? "active" : undefined}
              aria-current={pathname === link.href ? "page" : undefined}
            >
              {t(link.label)}
            </Link>
          ))}
        </nav>
      )}
      <select
        className="lang-select"
        aria-label={t("nav.language")}
        value={lang}
        onChange={(e) => setLang(e.target.value as Lang)}
      >
        {LANGUAGES.map((l) => (
          <option key={l.code} value={l.code}>
            {l.label}
          </option>
        ))}
      </select>
    </>
  );
}
