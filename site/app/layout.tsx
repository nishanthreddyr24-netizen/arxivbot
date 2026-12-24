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

export const metadata: Metadata = {
  title: { default: `${NAME}: implement papers without guessing`, template: `%s | ${NAME}` },
  description:
    "Reads a paper's own LaTeX, shows the sentence behind every value, marks what the paper never says, and writes code with your decisions in it.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={`${archivo.variable} ${spline.variable}`}>
      <body>{children}</body>
    </html>
  );
}
