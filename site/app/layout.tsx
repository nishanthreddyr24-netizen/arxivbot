import type { Metadata } from "next";
import { Archivo, Spline_Sans_Mono } from "next/font/google";

import { NAME } from "@/lib/brand";

import "./globals.css";

const archivo = Archivo({
  subsets: ["latin"],
  axes: ["wdth"],
  variable: "--font-archivo",
  display: "swap",
});

const spline = Spline_Sans_Mono({
  subsets: ["latin"],
  variable: "--font-spline",
  display: "swap",
});

const title = `${NAME}: implement papers without guessing`;
const description =
  "Reads a paper's own LaTeX, shows the sentence behind every value, marks what the paper never says, and writes code with your decisions in it.";

export const metadata: Metadata = {
  title: { default: title, template: `%s | ${NAME}` },
  description,
  openGraph: { title, description, siteName: NAME, type: "website" },
  twitter: { card: "summary_large_image" },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={`${archivo.variable} ${spline.variable}`}>
      <body>{children}</body>
    </html>
  );
}
