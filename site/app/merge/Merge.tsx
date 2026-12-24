"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { Code, unfence, type LineKind } from "@/components/Code";
import { generateMerge, mergePapers, recent, type MergeResult, type RecentPaper } from "@/lib/api";
import { useCopy } from "@/lib/clipboard";

const HOW: Record<string, string> = {
  adapter: "Write an adapter",
  choose: "Pick one convention",
  rethink: "Can’t be bridged",
};

/** `self_supervised` is how the comparison spells it, not how people do. */
const words = (text: string) => {
  const plain = text.replace(/_/g, " ");
  return plain.charAt(0).toUpperCase() + plain.slice(1);
};
const AXES: Record<string, string> = { regime: "Training setting", ordering: "Sequence order", modality: "Kind of input" };

function Pick({
  label,
  papers,
  paper,
  onPaper,
  part,
  onPart,
  none,
}: {
  label: string;
  papers: RecentPaper[];
  paper: string;
  onPaper: (id: string) => void;
  part: string;
  onPart: (name: string) => void;
  none?: string;
}) {
  const chosen = papers.find((p) => p.arxiv_id === paper);
  return (
    <fieldset className="bg-sheet p-5 text-ink shadow-sheet sm:p-7">
      <legend className="float-left mb-3 text-xl font-bold tracking-[-0.02em]">{label}</legend>
      <select value={paper} onChange={(e) => onPaper(e.target.value)} aria-label={`${label}: paper`} className="field clear-both font-semibold">
        <option value="" disabled>
          Choose a paper
        </option>
        {papers.map((p) => (
          <option key={p.arxiv_id} value={p.arxiv_id}>
            {p.title}
          </option>
        ))}
      </select>
      <div className="mt-4 max-h-[300px] overflow-y-auto">
        {(chosen ? [...(none ? [""] : []), ...chosen.components] : []).map((name) => (
          <label key={name} className="flex cursor-pointer items-start gap-2.5 px-2 py-1.5 text-sm hover:bg-desk has-checked:bg-white has-checked:text-black has-checked:font-semibold">
            <input type="radio" name={label} checked={part === name} onChange={() => onPart(name)} className="mt-0.5 size-4 accent-field" />
            {name || none}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export function Merge({ host: startHost, donor: startDonor }: { host: string; donor: string }) {
  const [papers, setPapers] = useState<RecentPaper[] | null>(null);
  const [host, setHost] = useState("");
  const [donor, setDonor] = useState("");
  const [part, setPart] = useState("");
  const [replaces, setReplaces] = useState("");
  const [result, setResult] = useState<MergeResult | null>(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState<"compare" | "write" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, copy] = useCopy();

  useEffect(() => {
    let live = true;
    recent()
      .then(({ papers: found }) => {
        if (!live) return;
        const usable = found.filter((p) => p.components.length);
        const named = (id: string) => usable.find((p) => id && p.arxiv_id.startsWith(id))?.arxiv_id;
        setPapers(usable);
        setHost(named(startHost) ?? named("1706.03762") ?? usable[0]?.arxiv_id ?? "");
        setDonor(named(startDonor) ?? "");
      })
      .catch((e: Error) => {
        if (live) {
          setPapers([]);
          setError(e.message);
        }
      });
    return () => {
      live = false;
    };
  }, [startHost, startDonor]);

  const clear = () => {
    setResult(null);
    setCode("");
    setError(null);
  };

  async function compare() {
    clear();
    setBusy("compare");
    try {
      setResult(await mergePapers(host, donor, part, replaces || undefined));
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function write() {
    setBusy("write");
    setError(null);
    try {
      await generateMerge({ host, donor, component: part, replaces: replaces || undefined }, (t) => setCode(unfence(t)));
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(null);
    }
  }

  const lines = useMemo(() => {
    const out: Record<number, LineKind> = {};
    code.split("\n").forEach((text, at) => {
      if (/TODO\(paper-silent\)/.test(text)) out[at + 1] = "gap";
      else if (/#\s*BRIDGE/.test(text)) out[at + 1] = "choice";
    });
    return out;
  }, [code]);

  return (
    <main>
      <div className="on-field bg-field px-5 py-10 text-white sm:px-8 sm:py-14">
        <div className="mx-auto max-w-[1696px]">
          <h1 className="say max-w-[20ch]">Put one paper’s part into another</h1>
          <p className="mt-4 max-w-[58ch] text-lg">
            The two papers’ assumptions are compared axis by axis. You see what clashes before any code is written.
          </p>
          {papers && papers.length < 2 && !error ? (
            <p className="mt-8 text-lg">
              This needs two papers that have been read.{" "}
              <Link href="/app" className="font-bold underline underline-offset-4">
                Read a paper first
              </Link>
            </p>
          ) : null}
          {papers && papers.length > 1 ? (
            <>
              <div className="mt-9 grid items-start gap-5 md:grid-cols-2">
                <Pick label="Take" papers={papers} paper={donor} onPaper={(id) => { setDonor(id); setPart(""); clear(); }} part={part} onPart={(n) => { setPart(n); clear(); }} />
                <Pick label="Put it into" papers={papers} paper={host} onPaper={(id) => { setHost(id); setReplaces(""); clear(); }} part={replaces} onPart={(n) => { setReplaces(n); clear(); }} none="Add it alongside, replacing nothing" />
              </div>
              <button type="button" onClick={() => void compare()} disabled={!host || !donor || !part || host === donor || busy !== null} className="btn btn-ink mt-6 !min-h-12 !px-7 !text-base">
                {busy === "compare" ? "Comparing…" : "Compare assumptions"}
              </button>
              {host && host === donor ? <p className="mt-3">Choose two different papers.</p> : null}
            </>
          ) : null}
          {error ? (
            <p role="alert" className="mt-6 max-w-[60ch] bg-black px-4 py-3 text-white">
              {error}
            </p>
          ) : null}
        </div>
      </div>

      {result ? (
        <div className="mx-auto max-w-[1760px] px-5 py-14 sm:px-8">
          <h2 className="max-w-[34ch] text-2xl font-extrabold tracking-[-0.03em]">
            {result.conflicts.length
              ? `${result.conflicts.length} ${result.conflicts.length === 1 ? "assumption clashes" : "assumptions clash"}, ${result.buildable ? "but nothing here rules it out" : "and it can’t all be bridged"}`
              : "No recorded assumptions clash"}
          </h2>
          <p className="mt-3 max-w-[64ch] text-soft">
            {result.donated} from {result.donor.title}, {result.replaced ? `in place of ${result.replaced}` : "added"} in {result.host.title}.
            {result.conflicts.length ? "" : " They agree where both papers were explicit. That isn’t proof that the parts fit."}
          </p>

          {result.conflicts.length ? (
            <div className="mt-8 overflow-x-auto">
              <table className="w-full min-w-[720px] border-collapse text-sm">
                <thead>
                  <tr className="border-b-2 border-ink text-left [&>th]:py-2 [&>th]:pr-6 [&>th]:font-semibold">
                    <th>Assumption</th>
                    <th>Where it goes</th>
                    <th>What the part expects</th>
                    <th>What it means</th>
                    <th>Fix</th>
                  </tr>
                </thead>
                <tbody>
                  {result.conflicts.map((c) => (
                    <tr key={c.axis} className="border-b border-line align-top [&>td]:py-3 [&>td]:pr-6">
                      <td className="font-bold">{AXES[c.axis] ?? words(c.axis)}</td>
                      <td>{words(c.host)}</td>
                      <td>{words(c.donor)}</td>
                      <td className="max-w-[48ch] text-soft">{words(c.detail)}.</td>
                      <td className="font-semibold">{HOW[c.resolution] ?? c.resolution}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
          {result.notes.map((note) => (
            <p key={note} className="mt-4 max-w-[70ch] text-sm">
              {note}
            </p>
          ))}

          {!code ? (
            <button type="button" onClick={() => void write()} disabled={busy !== null} className="btn btn-ink mt-8 !min-h-12 !px-7 !text-base">
              {busy === "write" ? "Asking the model…" : result.conflicts.length ? "Write the part and its bridges" : "Write the part"}
            </button>
          ) : (
            <section className="mt-8 border border-line">
              <div className="flex items-center justify-between gap-4 border-b border-line px-4 py-2">
                <p className="text-sm text-soft">{busy === "write" ? "Writing…" : "Bridges and open questions are marked. This has not been run."}</p>
                <button type="button" className="btn btn-line" onClick={() => copy(code)}>
                  {copied === "done" ? "Copied" : copied === "failed" ? "Copying failed" : "Copy code"}
                </button>
              </div>
              <div className="max-h-[80dvh] overflow-auto">
                <Code code={code} lines={lines} />
              </div>
            </section>
          )}
        </div>
      ) : null}
    </main>
  );
}
