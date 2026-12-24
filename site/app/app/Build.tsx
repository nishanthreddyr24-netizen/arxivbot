"use client";

import { useMemo, useRef, useState } from "react";

import { Code, unfence, type LineKind } from "@/components/Code";
import { Prose } from "@/components/TeX";
import { exportProject, generate, verify, type Choice, type Spec, type Verdict } from "@/lib/api";
import { useCopy } from "@/lib/clipboard";

import { Decide } from "./Panel";

const FRAMEWORKS = [
  ["pytorch", "PyTorch"],
  ["jax", "JAX"],
  ["numpy", "NumPy"],
] as const;

export function Build({
  spec,
  decisions,
  decide,
  files,
  keep,
}: {
  spec: Spec;
  decisions: Choice[];
  decide: (question: string, choice: string | null) => void;
  files: Record<string, string>;
  keep: (name: string, code: string) => void;
}) {
  const [parts, setParts] = useState<string[]>([]);
  const [request, setRequest] = useState("");
  const [framework, setFramework] = useState<string>("pytorch");
  const [name, setName] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  const [line, setLine] = useState<number | null>(null);
  const [copied, copy] = useCopy();
  const run = useRef(0);

  // The questions that bear on what is ticked, so they can be settled first.
  const open = spec.unknowns.filter(
    (g) => parts.includes(g.applies_to ?? "") || (!g.applies_to && g.phase !== "run"),
  );
  const made = new Map(decisions.map((d) => [d.question, d.choice]));

  async function check(text: string, about: string[], turn: number) {
    const found = await verify(spec.arxiv_id, text, about);
    if (turn === run.current) setVerdict(found);
  }

  async function write(failure?: string) {
    const turn = ++run.current;
    const mending = failure && name ? { code, error: failure } : null;
    // A file reopened from the list is mended as what it was written as.
    const about = mending ? spec.components.map((c) => c.name).filter((n) => name!.split(" and ").includes(n)) : parts;
    const asked = mending && !about.length ? name! : request;
    const label = mending ? name! : parts.join(" and ") || request.slice(0, 60);
    setBusy(true);
    setError(null);
    setVerdict(null);
    setLine(null);
    setCode("");
    setName(label);
    try {
      const whole = await generate(
        { id: spec.arxiv_id, parts: about, request: asked, decisions, framework, ...mending },
        (text) => turn === run.current && setCode(unfence(text)),
      );
      const text = unfence(whole);
      if (turn !== run.current) return;
      if (!/generation failed:|This demo only replays/.test(text)) keep(label, text);
      await check(text, about, turn);
    } catch (cause) {
      if (turn === run.current) setError((cause as Error).message);
    } finally {
      if (turn === run.current) setBusy(false);
    }
  }

  function reopen(label: string) {
    const turn = ++run.current;
    setBusy(false);
    setName(label);
    setCode(files[label]);
    setLine(null);
    setVerdict(null);
    check(files[label], [], turn).catch((cause: Error) => setError(cause.message));
  }

  const lines = useMemo(() => {
    const out: Record<number, LineKind> = {};
    for (const l of verdict?.loose ?? []) out[l.line] = "loose";
    for (const t of verdict?.traced ?? []) out[t.line] = "found";
    for (const n of verdict?.choices ?? []) out[n] = "choice";
    for (const n of verdict?.gaps ?? []) out[n] = "gap";
    for (const u of verdict?.undefined ?? []) out[u.line] = "wrong";
    if (verdict?.error_line) out[verdict.error_line] = "wrong";
    return out;
  }, [verdict]);

  const jump = (n: number) => {
    setLine(n);
    document.getElementById(`L${n}`)?.scrollIntoView({ block: "center", behavior: "smooth" });
  };

  return (
    <div className="flex h-full flex-col overflow-y-auto lg:flex-row lg:overflow-hidden">
      <section aria-label="What to build" className="shrink-0 px-5 pt-6 lg:w-[330px] lg:overflow-y-auto">
        <fieldset>
          <legend className="mb-2 font-bold">What should it build?</legend>
          {spec.components.map((c) => (
            <label key={c.name} className="flex cursor-pointer items-start gap-2.5 px-2 py-1.5 text-sm hover:bg-sheet">
              <input
                type="checkbox"
                checked={parts.includes(c.name)}
                onChange={(e) =>
                  setParts((now) => (e.target.checked ? [...now, c.name] : now.filter((n) => n !== c.name)))
                }
                className="mt-0.5 size-4 accent-field"
              />
              {c.name}
            </label>
          ))}
        </fieldset>
        <label className="mt-5 block text-sm">
          <span className="font-bold">Anything to change?</span>
          <textarea
            value={request}
            onChange={(e) => setRequest(e.target.value)}
            rows={2}
            placeholder="For example: use RMSNorm"
            className="field mt-1.5"
          />
        </label>
        <fieldset className="mt-4 flex gap-1 bg-sheet p-1">
          <legend className="sr-only">Framework</legend>
          {FRAMEWORKS.map(([key, label]) => (
            <label key={key} className="flex-1 cursor-pointer py-1.5 text-center text-sm font-semibold has-checked:bg-white has-checked:text-black has-focus-visible:outline-3 has-focus-visible:outline-link">
              <input type="radio" name="framework" className="sr-only" checked={framework === key} onChange={() => setFramework(key)} />
              {label}
            </label>
          ))}
        </fieldset>

        {parts.length && open.length ? (
          <details className="mt-5" open={open.some((g) => !made.has(g.question))}>
            <summary className="mb-3 cursor-pointer text-sm font-bold">
              The paper leaves {open.length === 1 ? "one thing" : `${open.length} things`} up to you
            </summary>
            <ul className="space-y-3">
              {open.map((g) => (
                <Decide key={g.question} gap={g} choice={made.get(g.question)} decide={decide} />
              ))}
            </ul>
          </details>
        ) : null}

        <div className="sticky bottom-0 z-10 -mx-5 mt-5 bg-desk px-5 py-4">
          <button
            type="button"
            onClick={() => void write()}
            disabled={busy || (!parts.length && !request.trim())}
            className="btn btn-ink w-full !min-h-12"
          >
            {busy ? "Writing…" : code ? "Write it again" : "Write the code"}
          </button>
        </div>
        {error ? (
          <p role="alert" className="mt-3 bg-wrong-pale px-3 py-2 text-sm text-wrong">
            {error}
          </p>
        ) : null}

        {Object.keys(files).length ? (
          <div className="mt-8">
            <h3 className="mb-1 text-sm font-bold">Written so far</h3>
            {Object.keys(files).map((label) => (
              <button
                key={label}
                type="button"
                onClick={() => reopen(label)}
                className={`block w-full truncate px-2 py-1.5 text-left text-sm ${label === name ? "bg-sheet font-semibold" : "hover:bg-sheet"}`}
              >
                {label}
              </button>
            ))}
            <button
              type="button"
              className="btn btn-line mt-3 w-full"
              onClick={() => exportProject(spec.arxiv_id, files, decisions).catch((e: Error) => setError(e.message))}
            >
              Export as a project
            </button>
          </div>
        ) : null}
        <div className="h-6" />
      </section>

      <section aria-label="Code" className="min-h-[60dvh] relative z-20 min-w-0 flex-1 bg-sheet shadow-sheet lg:overflow-auto">
        {code ? (
          <div className="relative overflow-x-auto lg:overflow-visible">
            <Code code={code} lines={lines} active={line} onLine={jump} />
          </div>
        ) : (
          <p className="mx-auto max-w-[44ch] px-6 py-24 text-center text-soft">
            {busy
              ? "Asking the model…"
              : "Tick a part and the code appears here, with each value traced to the sentence it came from."}
          </p>
        )}
      </section>

      {code ? (
        <aside aria-label="Checks" className="shrink-0 bg-sheet px-5 py-6 text-sm lg:w-[330px] lg:overflow-y-auto lg:border-l lg:border-line">
          <button type="button" className="btn btn-line mb-6 w-full" onClick={() => copy(code)}>
            {copied === "done" ? "Copied" : copied === "failed" ? "Copying failed. Select it by hand." : "Copy code"}
          </button>
          {verdict ? (
            <>
              <Checks code={code} verdict={verdict} jump={jump} active={line} />
              <Mend key={code.length} busy={busy} mend={(failure) => void write(failure)} />
            </>
          ) : (
            <p className="text-soft">{busy ? "Checks run when it’s finished." : "Checking…"}</p>
          )}
        </aside>
      ) : null}
    </div>
  );
}

/** The code is not run here, so the error has to come from where it was. */
function Mend({ busy, mend }: { busy: boolean; mend: (failure: string) => void }) {
  const [failure, setFailure] = useState("");
  return (
    <section className="mt-7">
      <label className="block">
        <span className="font-bold">Did it fail when you ran it?</span>
        <textarea
          value={failure}
          onChange={(e) => setFailure(e.target.value)}
          rows={3}
          spellCheck={false}
          placeholder="Paste the error"
          className="field mt-1.5 font-code !text-xs"
        />
      </label>
      <button
        type="button"
        className="btn btn-ink mt-2 w-full"
        disabled={busy || !failure.trim()}
        onClick={() => mend(failure)}
      >
        Fix it
      </button>
    </section>
  );
}

function Checks({ code, verdict, jump, active }: { code: string; verdict: Verdict; jump: (n: number) => void; active: number | null }) {
  const row = (line: number) =>
    `flex w-full items-baseline gap-3 border-b border-line py-1.5 text-left hover:bg-desk ${active === line ? "bg-desk font-semibold" : ""}`;
  const at = (line: number) => <span className="w-8 shrink-0 text-right font-code text-xs text-soft">{line}</span>;
  /** What the marker on a line says, without the marker. */
  const rows = code.split("\n");
  const said = (line: number) =>
    (rows[line - 1] ?? "").replace(/^.*?(TODO\(paper-silent\)|CHOICE):\s*/, "").trim();
  const broken = !verdict.parses || verdict.undefined.length > 0;
  return (
    <div className="space-y-7">
      <section>
        <h3 className="mb-1 font-bold">{broken ? "This won’t run as it is" : "No syntax errors or missing names"}</h3>
        {verdict.error ? (
          <button type="button" className={row(verdict.error_line ?? 0)} onClick={() => jump(verdict.error_line ?? 1)}>
            {at(verdict.error_line ?? 0)} <span className="text-wrong">{verdict.error}</span>
          </button>
        ) : null}
        {verdict.undefined.map((u) => (
          <button key={u.name} type="button" className={row(u.line)} onClick={() => jump(u.line)}>
            {at(u.line)} <span className="text-wrong">{u.name} is never defined</span>
          </button>
        ))}
        {!broken ? <p className="text-soft">Checked without running it. The file ends in a shape test you can run.</p> : null}
      </section>

      {verdict.traced.length ? (
        <section>
          <h3 className="mb-1 font-bold">
            <span className="bg-mark px-1">{verdict.traced.length}</span> traced to the paper
          </h3>
          {verdict.traced.map((t) => (
            <button key={`${t.line}${t.name}`} type="button" className={row(t.line)} onClick={() => jump(t.line)}>
              {at(t.line)}
              <span className="min-w-0">
                <Prose text={t.name} /> = <Prose text={t.value} />
                {active === t.line ? (
                  <span className="paper mt-1 block !text-sm font-normal">
                    “{t.quote}” <span className="font-ui text-xs text-soft">{t.section}</span>
                  </span>
                ) : null}
              </span>
            </button>
          ))}
        </section>
      ) : null}

      {verdict.gaps.length || verdict.choices.length ? (
        <section>
          <h3 className="mb-1 font-bold">Not from the paper, and marked</h3>
          {verdict.gaps.map((n) => (
            <button key={n} type="button" className={row(n)} onClick={() => jump(n)}>
              {at(n)} <span className="min-w-0">{said(n) || "Still open"}</span>
            </button>
          ))}
          {verdict.choices.map((n) => (
            <button key={n} type="button" className={row(n)} onClick={() => jump(n)}>
              {at(n)} <span className="min-w-0">You chose: {said(n) || "see the line"}</span>
            </button>
          ))}
        </section>
      ) : null}

      {verdict.loose.length ? (
        <section>
          <h3 className="mb-1 font-bold">Numbers with no source</h3>
          <p className="mb-1 text-soft">Neither the paper nor you gave these. Some are harmless, such as test sizes.</p>
          {verdict.loose.map((l) => (
            <button key={`${l.line}${l.value}`} type="button" className={row(l.line)} onClick={() => jump(l.line)}>
              {at(l.line)} <span className="min-w-0 truncate font-code text-xs">{l.text}</span>
            </button>
          ))}
        </section>
      ) : null}

      {verdict.unused.length ? (
        <section>
          <h3 className="mb-1 font-bold">In the paper, not in this code</h3>
          {verdict.unused.map((u, n) => (
            <p key={n} className="border-b border-line py-1.5">
              <Prose text={u.name} /> = <Prose text={u.value} />
              {u.applies_to ? <span className="text-soft"> for {u.applies_to}</span> : null}
            </p>
          ))}
        </section>
      ) : null}
    </div>
  );
}
