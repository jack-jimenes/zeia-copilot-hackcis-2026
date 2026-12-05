import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";
import "./infrastructure.css";
import "./cad-executive.css";
import "../components/iso/iso.css";
import "./cad-twin.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "FisiOps · Zeia Copilot — Centro de Control Ejecutivo",
  description:
    "Control financiero eléctrico, ahorro por zonas de tienda, proyección multi-sede y copiloto ejecutivo para Gerencia General.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="es"
      className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}
    >
      <body className="min-h-full bg-[#FAFAFA] text-zinc-950 font-sans">
        {children}
      </body>
    </html>
  );
}
