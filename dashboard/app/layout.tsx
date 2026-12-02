import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  title: "Foreman",
  description: "Owner-level contacts for trade companies",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <header className="topbar">
          <Link href="/" className="brand">
            Foreman
          </Link>
          <nav>
            <Link href="/">Leads</Link>
            <Link href="/add">Add companies</Link>
          </nav>
        </header>
        <main>{children}</main>
      </body>
    </html>
  );
}
