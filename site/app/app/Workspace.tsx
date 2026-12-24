"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { Logo } from "@/components/Bar";
import { Paper, type Hole, type Mark, type Span } from "@/components/Paper";
import { Macros } from "@/components/TeX";
import {
  ApiError,
  exportProject,
  job as pollJob,
  source as fetchSource,
  startExtract,
  type Answer,
  type Job,
  type Provenance,
  type Source,
  type SpecResult,
} from "@/lib/api";
import { NAME } from "@/lib/brand";
import { allClaims, MODEL, placeOf, TRAINING } from "@/lib/claims";
import { useSaved } from "@/lib/saved";

import { Audit } from "./Audit";
import { Build } from "./Build";
import { Ask, Gaps, Part } from "./Panel";
import { Rail } from "./Rail";
import { Reading } from "./Reading";

const wait = (ms: number) => new Promise((done) => setTimeout(done, ms));

/** Opens a paper: from the store at once, or by reading it while you watch. */
function useReading(paper: string) {
  const [result, setResult] = useState<SpecResult | null>(null);
  const [progress, setProgress] = useState<Job | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState({ n: 0, refresh: false });

  useEffect(() => {
    let live = true;
    async function run() {
      let lost = 0;
      let id = (await startExtract(paper, attempt.refresh)).job;
      while (live) {
        try {
          const now = await pollJob(id);
          if (!live) return;
          setProgress(now);
          if (now.state === "error") return setError(now.error);
          if (now.state === "done") return setResult(now as unknown as SpecResult);
        } catch (cause) {
          // The instance reading it was recycled. What it finished is kept, so
          // asking again picks up from there.
          if (!(cause instanceof ApiError && cause.status === 404) || lost++ > 2) throw cause;
          id = (await startExtract(paper)).job;
        }
        await wait(700);
      }
    }
    run().catch((cause: Error) => live && setError(cause.message));
    return () => {
      live = false;
    };
  }, [paper, attempt]);

  const again = useCallback((refresh: boolean) => {
    setError(null);
    setResult(null);
    setProgress(null);
    setAttempt((now) => ({ n: now.n + 1, refresh }));
  }, []);
  return { result, progress, error, again };
}

export function Workspace({ paper }: { paper: string }) {
  const { result, progress, error, again } = useReading(paper);
  if (!result) return <Reading job={progress} error={error} retry={() => again(false)} />;
  return <Desk result={result} reread={() => again(true)} />;
}

type Tab = "read" | "build" | "audit";
type Side = "part" | "gaps" | "ask";

function Desk({ result, reread }: { result: SpecResult; reread: () => void }) {
  const { spec } = result;
  const id = spec.arxiv_id;
  const saved = useSaved(id);
  const { decisions, files, decide, keep } = saved;

  const [source, setSource] = useState<Source | null>(null);
  const [noSource, setNoSource] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("read");
  const [side, setSide] = useState<Side>("part");
  const [part, setPart] = useState(
    // Open on a part with something left open, which is what people come for.
    () =>
      spec.components.find((c) => spec.unknowns.some((g) => g.applies_to === c.name))?.name ??
      spec.components[0]?.name ??
      MODEL,
  );
  const [claim, setClaim] = useState<string | null>(null);
  const [focus, setFocus] = useState<Span | null>(null);
  const [hole, setHole] = useState<string | null>(null);
  const [turns, setTurns] = useState<Answer[]>([]);
  const [small, setSmall] = useState<"paper" | "notes">("paper");
  const [failed, setFailed] = useState<string | null>(null);
  const panel = useRef<HTMLDivElement>(null);
  const desk = useRef<HTMLElement>(null);

  const claims = useMemo(() => allClaims(spec), [spec]);

  useEffect(() => {
    let live = true;
    document.title = `${spec.title} | ${NAME}`;
    fetchSource(id)
      .then((s) => {
        if (!live) return;
        setSource(s);
        const first = claims.find((c) => c.owner === part && c.provenance?.char_end);
        if (first?.provenance)
          setFocus({ s: first.provenance.char_start!, e: first.provenance.char_end! });
      })
      .catch((e: Error) => live && setNoSource(e.message));
    return () => {
      live = false;
    };
    // Only on arrival: choosing another part must not fetch the paper again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, spec.title]);

  const marks = useMemo<Mark[]>(
    () =>
      claims.flatMap((c) =>
        c.provenance?.char_start !== undefined && c.provenance.char_end
          ? [{ id: c.id, s: c.provenance.char_start, e: c.provenance.char_end, on: c.owner === part }]
          : [],
      ),
    [claims, part],
  );
  const holes = useMemo<Hole[]>(() => {
    if (!source) return [];
    const made = new Map(decisions.map((d) => [d.question, d.choice]));
    return spec.unknowns.map((g) => ({
      question: g.question,
      at: placeOf(g, spec, source),
      choice: made.get(g.question),
    }));
  }, [spec, source, decisions]);

  const show = useCallback((p: Provenance) => {
    setTab("read");
    setSmall("paper");
    // Always a new object, so asking for the same sentence twice scrolls twice.
    if (p.char_start !== undefined && p.char_end) setFocus({ s: p.char_start, e: p.char_end });
  }, []);
  const onMark = useCallback(
    (markId: string) => {
      const hit = claims.find((c) => c.id === markId);
      if (!hit) return;
      setPart(hit.owner);
      setClaim(markId);
      setSide("part");
      setSmall("notes");
      requestAnimationFrame(() =>
        document.getElementById(`c:${markId}`)?.scrollIntoView({ block: "center", behavior: "smooth" }),
      );
    },
    [claims],
  );
  const onHole = useCallback((question: string) => {
    setSide("gaps");
    setSmall("notes");
    setHole(question);
  }, []);
  const choose = (name: string) => {
    setPart(name);
    setClaim(null);
    setSide("part");
    panel.current?.scrollTo({ top: 0 });
    const first = claims.find((c) => c.owner === name && c.provenance?.char_start !== undefined);
    if (first?.provenance) setFocus({ s: first.provenance.char_start!, e: first.provenance.char_end! });
  };

  const openCount = (name: string) =>
    spec.unknowns.filter((g) => g.applies_to === name && !decisions.some((d) => d.question === g.question)).length;
  const left = spec.unknowns.filter((g) => !decisions.some((d) => d.question === g.question)).length;
  const others = [
    ...(spec.hyperparameters?.length ? [MODEL] : []),
    ...(spec.training ? [TRAINING] : []),
  ];

  const tabs: [Tab, string][] = [["read", "Read"], ["build", "Build"], ["audit", "Audit"]];
  return (
    <Macros.Provider value={source?.macros}>
    <div className="flex h-dvh flex-col bg-desk">
      <header className="flex shrink-0 flex-wrap items-center gap-x-6 border-b border-line bg-desk px-4 sm:px-6">
        <Link href="/app" aria-label="All papers" className="flex h-14 items-center text-lg">
          <Logo />
        </Link>
        <p className="hidden min-w-0 flex-1 truncate text-sm font-semibold md:block">{spec.title}</p>
        <nav aria-label="View" className="ml-auto flex self-stretch">
          {tabs.map(([key, label]) => (
            <button
              key={key}
              type="button"
              aria-current={tab === key ? "page" : undefined}
              onClick={() => setTab(key)}
              className={`min-h-14 border-b-4 px-4 text-sm font-bold sm:px-6 ${tab === key ? "border-field" : "border-transparent hover:border-line"}`}
            >
              {label}
            </button>
          ))}
        </nav>
        <button
          type="button"
          onClick={() => exportProject(id, files, decisions).catch((e: Error) => setFailed(e.message))}
          className="btn btn-white hidden sm:inline-flex"
        >
          Export project
        </button>
      </header>
      {failed ? (
        <p role="alert" className="bg-wrong-pale px-6 py-2 text-sm text-wrong">
          {failed}
        </p>
      ) : null}
      {result.stale ? (
        <p className="flex flex-wrap items-center gap-x-4 bg-mark px-6 py-2 text-sm">
          This paper was read by an older version, which found less.
          <button type="button" onClick={reread} className="font-bold underline underline-offset-4">
            Read it again
          </button>
        </p>
      ) : null}
      {!result.stale && spec.gaps_checked === false ? (
        <p className="flex flex-wrap items-center gap-x-4 bg-mark px-6 py-2 text-sm">
          The search for what this paper leaves out was cut short, so there may be more than is listed.
          <button type="button" onClick={reread} className="font-bold underline underline-offset-4">
            Finish it
          </button>
        </p>
      ) : null}
      {result.report.warnings.length && !result.cached ? (
        <p className="bg-mark-pale px-6 py-2 text-sm">{result.report.warnings.join(" ")}</p>
      ) : null}

      {/* Build and audit stay mounted, so switching tabs never loses work. */}
      <div className={tab === "build" ? "min-h-0 flex-1" : "hidden"}>
        <Build spec={spec} decisions={decisions} decide={decide} files={files} keep={keep} />
      </div>
      <div className={tab === "audit" ? "min-h-0 flex-1" : "hidden"}>
        <Audit spec={spec} show={show} />
      </div>

      <div className={tab === "read" ? "flex min-h-0 flex-1 flex-col lg:flex-row" : "hidden"}>
        <nav aria-label="Parts" className="hidden w-[250px] shrink-0 overflow-y-auto px-3 py-6 lg:block">
          <h2 className="mb-2 px-3 text-sm font-bold">Parts</h2>
          {[...spec.components.map((c) => c.name), ...others].map((name, at) => (
            <button
              key={name}
              type="button"
              aria-current={part === name && side === "part" ? "true" : undefined}
              onClick={() => choose(name)}
              className={`flex w-full items-start justify-between gap-2 px-3 py-1.5 text-left text-sm ${
                part === name ? "bg-mark font-semibold" : "hover:bg-sheet"
              } ${at === spec.components.length ? "mt-4" : ""}`}
            >
              {name}
              {openCount(name) ? (
                <span className="mt-px shrink-0 bg-field px-1.5 text-xs font-semibold text-white" title="Open questions">
                  {openCount(name)}
                </span>
              ) : null}
            </button>
          ))}
          <div className="mt-8 space-y-1.5 px-3 text-xs text-soft">
            <p>
              <span className="mr-1 bg-white px-1 text-black">White</span> found in the paper
            </p>
            <p>
              <span className="mr-1 bg-field px-1 text-white">Red</span> the paper doesn’t say
            </p>
            <p className="pt-3">
              <a href={`https://arxiv.org/abs/${id}`} className="font-semibold text-link underline underline-offset-4">
                {id} on arXiv
              </a>
            </p>
            {spec.official_repo ? (
              <p>
                <a href={spec.official_repo} className="font-semibold text-link underline underline-offset-4">
                  Authors’ code
                </a>
              </p>
            ) : null}
          </div>
        </nav>

        <div className="flex shrink-0 gap-2 px-4 py-2 lg:hidden">
          <select value={part} onChange={(e) => choose(e.target.value)} aria-label="Part" className="field min-w-0 flex-1">
            {[...spec.components.map((c) => c.name), ...others].map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
          <button type="button" className="btn btn-ink" onClick={() => setSmall(small === "paper" ? "notes" : "paper")}>
            {small === "paper" ? "Show notes" : "Show paper"}
          </button>
        </div>

        <main ref={desk} className={`bare min-w-0 flex-1 overflow-y-auto lg:block lg:px-6 lg:py-8 ${small === "paper" ? "" : "hidden"}`}>
          {source ? (
            <Paper source={source} title={spec.title} marks={marks} holes={holes} focus={focus} onMark={onMark} onHole={onHole} />
          ) : (
            <p className="px-6 py-20 text-center text-soft">
              {noSource ? `The paper’s text could not be loaded. ${noSource}` : "Setting the paper…"}
            </p>
          )}
        </main>
        <Rail scroller={desk} redraw={source && tab === "read" ? `${part}${decisions.length}${focus?.s}` : null} />

        <aside
          className={`min-h-0 shrink-0 flex-col bg-sheet lg:flex lg:w-[400px] ${small === "notes" ? "flex flex-1 lg:flex-none" : "hidden"}`}
        >
          <div role="tablist" className="flex shrink-0 border-b border-line px-3">
            {(
              [
                ["part", "Findings"],
                ["gaps", `Left open${left ? ` (${left})` : ""}`],
                ["ask", "Ask"],
              ] as [Side, string][]
            ).map(([key, label]) => (
              <button
                key={key}
                role="tab"
                type="button"
                aria-selected={side === key}
                onClick={() => {
                  setSide(key);
                  setHole(null);
                }}
                className={`-mb-px min-h-12 flex-1 border-b-[3px] px-2 text-sm font-bold ${
                  side === key ? "border-ink" : "border-transparent text-soft hover:text-ink"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
          <div ref={panel} role="tabpanel" className="min-h-0 flex-1 overflow-y-auto px-5 pb-10 pt-6">
            {side === "part" ? (
              <Part spec={spec} source={source} name={part} active={claim} show={show} choose={choose} />
            ) : side === "gaps" ? (
              <Gaps gaps={spec.unknowns} decisions={decisions} decide={decide} focused={hole} />
            ) : (
              <Ask id={id} title={spec.title} turns={turns} setTurns={setTurns} show={show} />
            )}
          </div>
        </aside>
      </div>
    </div>
    </Macros.Provider>
  );
}
