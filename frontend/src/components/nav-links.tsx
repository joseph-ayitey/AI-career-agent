"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/profile", label: "Profile" },
  { href: "/profile/cv", label: "Upload CV" },
  { href: "/profile/preferences", label: "Preferences" },
  { href: "/account", label: "Account" },
];

export function NavLinks() {
  const pathname = usePathname();
  // Signed-out pages keep the bar clean.
  if (pathname === "/" || pathname === "/login" || pathname === "/signup") return null;
  return (
    <nav className="nav" aria-label="Main">
      {LINKS.map((link) => (
        <Link
          key={link.href}
          href={link.href}
          className={pathname === link.href ? "active" : undefined}
          aria-current={pathname === link.href ? "page" : undefined}
        >
          {link.label}
        </Link>
      ))}
    </nav>
  );
}
