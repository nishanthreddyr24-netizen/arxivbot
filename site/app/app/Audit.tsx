"use client";

import { useMemo, useState } from "react";

import { Code, type LineKind } from "@/components/Code";
import { Prose } from "@/components/TeX";
import example from "@/lib/example.json";
import { audit, type Audit as Result, type Finding, type Spec } from "@/lib/api";

import type { Show } from "./Panel";

/** Hold code that already exists against what the paper states. */
export function Audit({ spec, show }: { spec: Spec; show: Show }) {
  const [code, setCode] = useState("");
  const [part, setPart] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [line, setLine] = useState<number | null>(null);

  async function run() {
    setBusy(true);
    setError(null);
    try {
      setResult(await audit(spec.arxiv_id, code, part ? [part] : []));
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const lines = useMemo(() => {
    const out: Record<number, LineKind> = {};
    for (const s of result?.silent ?? []) out[s.line] = "choice";
    for (const f of result?.findings ?? []) if (f.line && f.verdict === "matches") out[f.line] = "found";
    for (const f of result?.findings ?? []) if (f.line && f.verdict === "contradicts") out[f.line] = "wrong";
    return out;
  }, [result]);

  const jump = (n?: number | null) => {
    if (!n) return;
    setLine(n);
    document.getElementById("audited")?.querySelector(`#L${n}`)?.scrollIntoView({ block: "center", behavior: "smooth" });
  };

  if (!result)
    return (
      <form
        className="mx-auto flex h-full max-w-[1000px] flex-col px-5 py-8"
        onSubmit={(event) => {
          event.preventDefault();
          void run();
        }}
      >
        <h2 className="title-3">Does your code do what the paper says?</h2>
        <p className="mb-5 mt-2 max-w-[62ch] text-soft">
          Paste an implementation. Each value, equation and step the paper states is checked against it, and every mismatch points to the line.
        </p>
        <textarea
          value={code}
          onChange={(e) => setCode(e.target.value)}
          spellCheck={false}
          aria-label="Your implementation"
          placeholder="Paste Python here"
          className="field code min-h-[240px] flex-1 resize-none !p-4 !text-[13px]"
        />
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <label className="btn btn-line cursor-pointer has-focus-visible:outline-3 has-focus-visible:outline-link">
            Open a file
            <input
              type="file"
              accept=".py,.txt"
              className="sr-only"
              onChange={(e) => void e.target.files?.[0]?.text().then(setCode)}
            />
          </label>
          {spec.arxiv_id.startsWith(example.paper) ? (
            <button type="button" className="btn btn-line" onClick={() => { setCode(example.code); setPart(""); }}>
              Try code with two mistakes in it
            </button>
          ) : null}
          <select value={part} onChange={(e) => setPart(e.target.value)} aria-label="Part to check" className="field !w-auto max-w-[260px]">
            <option value="">Check every part</option>
            {spec.components.map((c) => (
              <option key={c.name}>{c.name}</option>
            ))}
          </select>
          <button type="submit" disabled={busy || code.trim().length < 20 || code.length > 60000} className="btn btn-ink ml-auto !min-h-12 !px-6">
            {busy ? "Checking…" : "Check my code"}
          </button>
        </div>
        {code.length > 60000 ? <p className="mt-3 text-sm text-wrong">That file is over 60,000 characters. Paste only the model.</p> : null}
        {error ? <p role="alert" className="mt-4 bg-wrong-pale px-3 py-2 text-sm text-wrong">{error}</p> : null}
      </form>
    );

  const of = (verdict: Finding["verdict"]) => result.findings.filter((f) => f.verdict === verdict);
  const wrong = of("contradicts");
  const card = (f: Finding, n: number) => (
    <li key={n} className={`border-b border-line py-3 ${line && f.line === line ? "bg-desk" : ""}`}>
      <button type="button" onClick={() => jump(f.line)} className="block w-full text-left">
        <span className="flex justify-between gap-3">
          <span className="font-semibold">{f.note}</span>
          {f.line ? <span className="shrink-0 font-code text-xs text-soft">line {f.line}</span> : null}
        </span>
      </button>
      <button type="button" onClick={() => show(f.provenance)} className="mt-1.5 block w-full text-left text-soft hover:text-ink">
        <span className="bg-mark-pale">The paper: {f.kind === "value" ? <Prose text={f.claim} /> : <Prose text={f.claim.split(/: (?=[\\{])/)[0]} />}</span>{" "}
        <span className="text-xs">{f.provenance.section.replace(/:$/, "")}</span>
      </button>
    </li>
  );

  return (
    <div className="flex h-full flex-col overflow-y-auto lg:flex-row lg:overflow-hidden">
      <section id="audited" aria-label="Your code" className="order-2 min-w-0 flex-1 overflow-x-auto bg-sheet shadow-sheet lg:order-1 lg:overflow-auto">
        <Code code={code} lines={lines} active={line} onLine={jump} />
      </section>
      <aside aria-label="Findings" className="order-1 shrink-0 space-y-8 bg-sheet px-5 py-6 text-sm lg:order-2 lg:w-[430px] lg:overflow-y-auto lg:border-l lg:border-line">
        <header>
          <h2 className="text-xl font-extrabold tracking-[-0.02em]">
            {wrong.length
              ? `${wrong.length} ${wrong.length === 1 ? "place departs" : "places depart"} from the paper`
              : "Nothing here contradicts the paper"}
          </h2>
          <p className="mt-1.5 text-soft">
            Matching statements: {result.counts.matches}. About things this code doesn’t contain: {result.counts.absent}.
            {result.counts.unchecked ? ` Not checked: ${result.counts.unchecked}.` : ""} A model made these comparisons, so read the line before you change it.
          </p>
          <button type="button" className="btn btn-line mt-4" onClick={() => { setResult(null); setLine(null); }}>
            Change the code
          </button>
        </header>
        {wrong.length ? (
          <section>
            <h3 className="border-b-2 border-wrong pb-1 font-bold text-wrong">Departs from the paper</h3>
            <ul>{wrong.map(card)}</ul>
          </section>
        ) : null}
        {result.silent.length ? (
          <section>
            <h3 className="border-b-2 border-field pb-1 font-bold text-link">Your choices where the paper is silent</h3>
            <ul>
              {result.silent.map((s) => (
                <li key={s.question} className="border-b border-line py-3">
                  <button type="button" onClick={() => jump(s.line)} className="block w-full text-left">
                    <Prose text={s.question} /> <span className="block font-semibold">{s.choice}</span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        ) : null}
        {of("matches").length ? (
          <section>
            <h3 className="border-b-2 border-ink pb-1 font-bold">Matches</h3>
            <ul>{of("matches").map(card)}</ul>
          </section>
        ) : null}
      </aside>
    </div>
  );
}
