import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import "./globals.css";
import { RegisterSW } from "@/components/RegisterSW";

export const metadata: Metadata = {
  title: "Aladdin AI — your personal genie",
  description: "A magical personal AI agent that understands Sinhala and English. Make a wish.",
  manifest: "/manifest.webmanifest",
  applicationName: "Aladdin AI",
  appleWebApp: { capable: true, title: "Aladdin AI", statusBarStyle: "black-translucent" },
  icons: { icon: "/icon.svg", apple: "/icon.svg" },
};

export const viewport: Viewport = {
  themeColor: "#07040f",
  width: "device-width",
  initialScale: 1,
  maximumScale: 1,
  viewportFit: "cover",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className="h-full">
      <head>
        {/* Sinhala-capable fonts. Loaded at runtime; the UI falls back gracefully offline. */}
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
        <link
          rel="stylesheet"
          href="https://fonts.googleapis.com/css2?family=Cinzel:wght@500;700&family=Inter:wght@400;500;600&family=Noto+Sans+Sinhala:wght@400;600&family=Noto+Serif+Sinhala:wght@600&display=swap"
        />
      </head>
      <body className="h-full antialiased">
        {children}
        <RegisterSW />
      </body>
    </html>
  );
}
