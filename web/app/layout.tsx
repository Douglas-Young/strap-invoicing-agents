import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Strap",
  description: "Invoice processing",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body className="min-h-screen">{children}</body>
    </html>
  );
}
