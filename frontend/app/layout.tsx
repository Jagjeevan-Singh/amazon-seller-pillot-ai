import type { Metadata } from "next";
import { headers } from "next/headers";
import "@fontsource-variable/inter";
import "./globals.css";
import "./listings.css";
import "./operations.css";
import "./assistant.css";
import "./reporting.css";
import "./recommendation-centre.css";
import "./amc.css";
import "./auth.css";
import "./integration-centre.css";
import "./public.css";
import { AppShell } from "@/components/shell";
import { AuthGate } from "@/components/auth-gate";

export const metadata: Metadata = {
  title: "SellerPilot AI",
  description: "Bold & Brew’s local Amazon India workspace",
};

export default async function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const nonce = (await headers()).get("x-sellerpilot-nonce") ?? undefined;
  return <html lang="en-IN" suppressHydrationWarning>
    <head><script nonce={nonce} dangerouslySetInnerHTML={{ __html: "try{document.documentElement.dataset.theme=localStorage.getItem('sellerpilot-theme')==='light'?'light':'dark'}catch{}" }} /></head>
    <body><AuthGate><AppShell>{children}</AppShell></AuthGate></body>
  </html>;
}
