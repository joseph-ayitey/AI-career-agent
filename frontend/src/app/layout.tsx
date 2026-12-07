import Link from "next/link";
import { Suspense } from "react";
import type { Metadata } from "next";
import { Raleway } from "next/font/google";
import { NavLinks } from "@/components/nav-links";
import { VerifyBanner } from "@/components/verify-banner";
import { I18nProvider } from "@/lib/i18n";
import "./globals.css";

const raleway = Raleway({
  variable: "--font-raleway",
  subsets: ["latin"],
  weight: ["400", "500", "700", "800"],
});

export const metadata: Metadata = {
  title: "AI Career Agent",
  description: "Find better-matched jobs and prepare stronger applications.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={raleway.variable}>
      <body>
        <I18nProvider>
          <header className="topbar">
            <Link href="/" className="brand">
              AI Career Agent
            </Link>
            <Suspense fallback={null}>
              <NavLinks />
            </Suspense>
          </header>
          <Suspense fallback={null}>
            <VerifyBanner />
          </Suspense>
          <main className="container">{children}</main>
        </I18nProvider>
      </body>
    </html>
  );
}
