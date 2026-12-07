import Link from "next/link";
import type { Metadata } from "next";
import { Raleway } from "next/font/google";
import { NavLinks } from "@/components/nav-links";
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
        <header className="topbar">
          <Link href="/" className="brand">
            AI Career Agent
          </Link>
          <NavLinks />
        </header>
        <main className="container">{children}</main>
      </body>
    </html>
  );
}
