import Link from "next/link";

import { NAME, REPO } from "@/lib/brand";

/** A sheet with a piece missing. */
export function Logo({ className = "", onRed = false }: { className?: string; onRed?: boolean }) {
  return (
    <span className={`inline-flex items-center gap-2 font-extrabold tracking-[-0.03em] ${className}`}>
      <svg viewBox="0 0 18 22" className="h-[1.05em] w-auto" aria-hidden>
        <path fill="#fff" d="M0 0h18v22H0z" />
        <path fill={onRed ? "#0a0909" : "#e01428"} d="M0 7.5h18v7H0z" />
      </svg>
      {NAME}
    </span>
  );
}

export function Bar({ on = "sheet" }: { on?: "sheet" | "field" }) {
  const field = on === "field";
  return (
    <header className={field ? "on-field text-white" : ""}>
      <nav
        aria-label="Main"
        className="wrap flex h-16 items-center gap-5 text-sm font-semibold sm:gap-8"
      >
        <Link href="/" className="mr-auto text-xl">
          <Logo onRed={field} />
        </Link>
        <Link href="/app" className="underline-offset-4 hover:underline">
          Papers
        </Link>
        <Link href="/merge" className="underline-offset-4 hover:underline">
          Combine
        </Link>
        <Link href="/evidence" className="underline-offset-4 hover:underline">
          Accuracy
        </Link>
        <a href={REPO} className="hidden underline-offset-4 hover:underline sm:block">
          Source code
        </a>
      </nav>
    </header>
  );
}

export function Foot() {
  return (
    <footer className="border-t border-line">
      <div className="wrap flex flex-wrap items-center justify-between gap-x-12 gap-y-4 py-10">
        <Logo className="text-xl" />
        <p className="max-w-[60ch] text-sm text-soft">
          Reads the LaTeX that authors submit to arXiv. Not affiliated with or endorsed by arXiv.
        </p>
      </div>
    </footer>
  );
}
