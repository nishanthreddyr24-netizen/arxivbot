"use client";

import Link from "next/link";

import { Prose } from "@/components/TeX";
import type { Job } from "@/lib/api";

const NOW: Record<string, string> = {
  fetch: "Fetching the LaTeX from arXiv",
  map: "Finding the parts of the model",
  fill: "Reading every section for values and steps",
  doubt: "Looking for what the paper leaves out, then trying to prove it wrong",
  done: "Finished",
};

/** The paper being read, shown as it happens. Nothing here is a timer. */
export function Reading({ job, error, retry }: { job: Job | null; error: string | null; retry: () => void }) {
  const stands = job?.gaps.filter((g) => g.stands) ?? [];
  const answered = job?.gaps.filter((g) => !g.stands) ?? [];
  return (
    <main className="on-field min-h-dvh bg-field px-5 py-10 text-white sm:px-8 sm:py-16">
      <div className="mx-auto max-w-[1100px]">
        <h1 className="say max-w-[22ch]">{job?.title || "Opening the paper"}</h1>
        {error ? (
          <div role="alert" className="mt-8 max-w-[60ch]">
            <p className="text-lg">{error}</p>
            <div className="mt-5 flex gap-3">
              <button type="button" onClick={retry} className="btn btn-ink">
                Try again
              </button>
              <Link href="/app" className="btn btn-white">
                Choose another paper
              </Link>
            </div>
          </div>
        ) : (
          <p role="status" className="mt-5 text-lg">
            {NOW[job?.stage ?? "fetch"] ?? "Reading"}…{" "}
            {job && job.seconds > 3 ? <span className="tabular-nums">{Math.round(job.seconds)}s</span> : null}
          </p>
        )}

        {job?.parts.length ? (
          <div className="mt-10 grid gap-x-14 gap-y-10 bg-sheet p-6 text-ink shadow-sheet sm:p-10 md:grid-cols-[1.2fr_1fr]">
            <section>
              <h2 className="mb-3 font-bold">Parts</h2>
              <ul className="paper">
                {job.parts.map((p) => (
                  <li key={p.name} className="arrive py-0.5">
                    <span className={p.done ? "bg-mark" : ""}>{p.name}</span>
                  </li>
                ))}
              </ul>
            </section>
            <section>
              <p>
                <span className="text-3xl font-extrabold tabular-nums tracking-[-0.04em]">{job.values}</span>{" "}
                values found
              </p>
              {job.gaps.length ? <h2 className="mb-3 mt-6 font-bold">Is it really missing?</h2> : null}
              <ul className="space-y-2 text-sm">
                {stands.map((g) => (
                  <li key={g.question} className="hole arrive px-3 py-2">
                    <Prose text={g.question} />
                  </li>
                ))}
                {answered.map((g) => (
                  <li key={g.question} className="arrive px-3 py-1 text-soft">
                    <s>
                      <Prose text={g.question} />
                    </s>{" "}
                    The paper answers this.
                  </li>
                ))}
              </ul>
            </section>
          </div>
        ) : null}
      </div>
    </main>
  );
}
