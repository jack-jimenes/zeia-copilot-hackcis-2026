import type { Metadata } from "next";
import "./globals.css";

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
      className="h-full antialiased"
    >
      <body className="min-h-full bg-[#FAFAFA] text-zinc-950 font-sans">
        {children}
      </body>
    </html>
  );
}
