import type { Metadata } from "next";
import "./globals.css";
export const metadata: Metadata = {
  title: "RS AI — Creative workspace",
  description:
    "One workspace to think, create, and build with AI. Beyond Intelligence.",
  icons: { icon: "/mark.svg" },
};
export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body>{children}</body>
    </html>
  );
}
