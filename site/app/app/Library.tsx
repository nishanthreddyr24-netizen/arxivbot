"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { Find } from "@/components/Find";
import { recent, search, type PaperCard, type RecentPaper } from "@/lib/api";

const open = (id: string) => `/app?paper=${encodeURIComponent(id)}`;

function people(authors: string[]) {
  return authors.length > 3 ? `${authors[0]} and ${authors.length - 1} others` : authors.join(", ");
}

export function Library({ find }: { find: string }) {
  const [found, setFound] = useState<PaperCard[] | null>(null);
  const [read, setRead] = useState<RecentPaper[] | null>(null);
  const [error, setError] = useState<string | null>(null);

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
      <div className="on-field bg-field px-5 py-10 sm:px-8 sm:py-14">
        <div className="mx-auto max-w-[1696px]">
          <h1 className="say mb-7 text-white">{find ? "Pick the paper" : "Which paper?"}</h1>
          <div className="max-w-[760px]">
            <Find initial={find} autoFocus={!find} />
          </div>
        </div>
      </div>

      <div className="mx-auto max-w-[1760px] px-5 py-12 sm:px-8">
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
                      <span className="block text-lg font-bold underline-offset-4 group-hover:underline">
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

        <h2 className="mb-2 text-xl font-bold">Already read</h2>
        {read && !read.length ? (
          <p className="max-w-[60ch] text-soft">
            Nothing yet. Papers you open are kept, so the second visit is instant.
          </p>
        ) : null}
        {read?.length ? (
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="border-b-2 border-ink text-left">
                <th className="py-2 pr-6 font-semibold">Paper</th>
                <th className="hidden py-2 pr-6 text-right font-semibold sm:table-cell">Parts</th>
                <th className="hidden py-2 pr-6 text-right font-semibold sm:table-cell">Values found</th>
                <th className="py-2 text-right font-semibold">Left open</th>
              </tr>
            </thead>
            <tbody>
              {read.map((p) => (
                <tr key={p.arxiv_id} className="border-b border-line align-baseline hover:bg-desk">
                  <td className="py-3 pr-6">
                    <Link href={open(p.arxiv_id)} className="text-base font-semibold underline-offset-4 hover:underline">
                      {p.title}
                    </Link>
                    <span className="block text-soft">
                      {p.arxiv_id}
                      {p.stale ? ", read by an older version" : ""}
                    </span>
                  </td>
                  <td className="hidden py-3 pr-6 text-right tabular-nums sm:table-cell">{p.components.length}</td>
                  <td className="hidden py-3 pr-6 text-right tabular-nums sm:table-cell">
                    <span className="bg-mark-pale px-1.5">{p.stated}</span>
                  </td>
                  <td className="py-3 text-right tabular-nums">
                    {p.gaps ? <span className=" bg-field px-2 py-0.5 font-semibold text-white">{p.gaps}</span> : 0}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </div>
    </main>
  );
}
