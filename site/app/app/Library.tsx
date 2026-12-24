"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { Find } from "@/components/Find";
import { health, recent, search, type PaperCard, type RecentPaper } from "@/lib/api";

const open = (id: string) => `/app?paper=${encodeURIComponent(id)}`;

function people(authors: string[]) {
  return authors.length > 3 ? `${authors[0]} and ${authors.length - 1} others` : authors.join(", ");
}

/** Where in the paper its values, equations and steps came from. */
function Print({ at }: { at: number[] }) {
  return (
    <svg aria-hidden viewBox="0 0 1000 10" preserveAspectRatio="none" className="print hidden lg:block">
      <path d={at.map((x) => `M${Math.round(x * 996) + 2} 0V10`).join("")} />
    </svg>
  );
}

export function Library({ find }: { find: string }) {
  const [found, setFound] = useState<PaperCard[] | null>(null);
  const [read, setRead] = useState<RecentPaper[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [fixed, setFixed] = useState(false);

  useEffect(() => {
    health().then((h) => setFixed(h.demo)).catch(() => {});
  }, []);

  useEffect(() => {
    let live = true;
    recent()
      .then((r) => live && setRead(r.papers))
      .catch((e: Error) => {
        if (live) {
          setRead([]);
          if (!find) setError(e.message);
        }
      });
    if (find)
      search(find)
        .then((r) => live && setFound(r.papers))
        .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [find]);

  return (
    <main className="min-h-[70dvh]">
      <div className="slit">
        <div className="wrap grid items-end gap-x-16 gap-y-8 pb-12 pt-10 sm:pb-16 sm:pt-14 lg:grid-cols-[1fr_1.1fr]">
          <h1 className="title-1">{find ? "Pick the paper" : "Which paper?"}</h1>
          <div className="lg:pb-2">
            <Find initial={find} autoFocus={!find} />
            {fixed ? (
              <p className="mt-3 text-sm text-soft">
                New papers can’t be read on this copy yet. The ones below are open in full.
              </p>
            ) : null}
          </div>
        </div>
      </div>

      <div className="wrap py-14">
        {error ? (
          <p role="alert" className="mb-10 max-w-[60ch] bg-wrong-pale px-4 py-3 text-wrong">
            {error}
          </p>
        ) : null}

        {find && !error ? (
          <section className="mb-16" aria-busy={!found}>
            {!found ? <p className="text-soft">Searching arXiv…</p> : null}
            {found && !found.length ? (
              <p className="max-w-[60ch]">
                Nothing on arXiv matches “{find}”. Try fewer words, or paste the link to the paper.
              </p>
            ) : null}
            <ul>
              {found?.map((p) => (
                <li key={p.arxiv_id} className="border-b border-line">
                  <Link href={open(p.arxiv_id)} className="group grid gap-x-10 gap-y-1 py-5 lg:grid-cols-[1.1fr_1fr]">
                    <span>
                      <span className="block font-paper text-xl underline-offset-4 group-hover:underline">
                        {p.title}
                      </span>
                      <span className="text-sm text-soft">
                        {people(p.authors)}, {p.published.slice(0, 4)}, {p.arxiv_id}
                      </span>
                    </span>
                    <span className="line-clamp-3 text-sm text-soft">{p.abstract}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        ) : null}

        <div className="mb-6 flex flex-wrap items-baseline justify-between gap-x-10 gap-y-1">
          <h2 className="title-3">Already read</h2>
          <p className="hidden text-sm text-soft lg:block">Each line is a sentence something was taken from, first page to last.</p>
        </div>
        {read && !read.length ? (
          <p className="max-w-[60ch] text-soft">
            Nothing yet. Papers you open are kept, so the second visit is instant.
          </p>
        ) : null}
        {read?.length ? (
          <ul>
            {read.map((p) => (
              <li key={p.arxiv_id} className="border-t border-line">
                <Link
                  href={open(p.arxiv_id)}
                  className="group -mx-4 grid items-center gap-x-12 gap-y-3 px-4 py-5 hover:bg-sheet sm:grid-cols-[minmax(0,1fr)_auto] lg:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)_9.5rem]"
                >
                  <span>
                    <span className="block font-paper text-xl underline-offset-4 group-hover:underline">{p.title}</span>
                    <span className="text-sm text-soft">
                      {p.components.length} parts, {p.stated} values
                      {p.stale ? ", read by an older version" : ""}
                    </span>
                  </span>
                  <Print at={p.at ?? []} />
                  <span className="text-sm sm:text-right">
                    {p.gaps ? (
                      <span className="inline-block bg-field px-2.5 py-1 font-semibold text-white">{p.gaps} left open</span>
                    ) : (
                      <span className="text-soft">None left open</span>
                    )}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        ) : null}
      </div>
    </main>
  );
}
