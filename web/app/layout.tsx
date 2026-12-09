import type { Metadata, Viewport } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  title: "Start/Sit",
  description: "Weekly lineup and free-agent recommendations for your Sleeper leagues.",
};

export const viewport: Viewport = { themeColor: "#f2f4ef", width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="" />
        <link
          rel="stylesheet"
          href="https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@600;700&family=Barlow:wght@400;500;600&display=swap"
        />
      </head>
      <body>
        <div className="wrap">
          <header className="topbar">
            <Link href="/" className="brand">Start<span>/</span>Sit</Link>
            <span className="small">For Sleeper leagues</span>
          </header>
          {children}
        </div>
      </body>
    </html>
  );
}
