"use client";

import { useEffect, useRef, useState } from "react";

import { Prose, TeX } from "@/components/TeX";
import {
  question as askPaper,
  type Answer,
  type Choice,
  type Provenance,
  type Source,
  type Spec,
  type Unknown,
} from "@/lib/api";
import { claimsOf, isVariant, MODEL, TRAINING, allClaims, type Claim } from "@/lib/claims";

export type Show = (p: Provenance) => void;

// -------------------------------------------------------------- one part ---

function Value({ claim, active, show }: { claim: Claim; active: boolean; show: Show }) {
  const body = (
    <>
      <span className="min-w-0">
        <span className="font-semibold">
          <Prose text={claim.label} />
        </span>
        {claim.scope ? <span className="block text-xs text-soft">for {claim.scope}</span> : null}
        {!claim.provenance ? (
          <span className="block text-xs text-wrong">Not found in the paper. Check it yourself.</span>
        ) : null}
      </span>
      <span className="paper max-w-[16ch] break-words text-right !text-base">
        <Prose text={claim.value ?? "–"} />
      </span>
    </>
  );
  const style = "flex w-full items-baseline justify-between gap-4 border-b border-line py-2 text-left text-sm";
  return claim.provenance ? (
    <button
      type="button"
      id={`c:${claim.id}`}
      onClick={() => show(claim.provenance!)}
      className={`${style} hover:bg-mark-pale ${active ? "bg-mark" : ""}`}
    >
      {body}
    </button>
  ) : (
    <div id={`c:${claim.id}`} className={style}>
      {body}
    </div>
  );
}

function Values({ claims, active, show }: { claims: Claim[]; active: string | null; show: Show }) {
  const main = claims.filter((c) => c.kind === "value" && !isVariant(c));
  const rest = claims.filter((c) => c.kind === "value" && isVariant(c));
  const list = (some: Claim[]) =>
    some.map((c) => <Value key={c.id} claim={c} active={c.id === active} show={show} />);
  if (!main.length && !rest.length) return null;
  return (
    <section>
      <h3 className="border-b-2 border-ink pb-1 font-bold">Values</h3>
      {list(main)}
      {rest.length ? (
        <details open={rest.some((c) => c.id === active) || undefined}>
          <summary className="cursor-pointer py-2.5 text-sm font-semibold text-link">
            {rest.length} more from ablations and variants
          </summary>
          {list(rest)}
        </details>
      ) : null}
    </section>
  );
}

export function Part({
  spec,
  source,
  name,
  active,
  show,
  choose,
}: {
  spec: Spec;
  source: Source | null;
  name: string;
  active: string | null;
  show: Show;
  choose: (name: string) => void;
}) {
  const component = spec.components.find((c) => c.name === name);
  if (!component) {
    const claims = allClaims(spec).filter((c) => c.owner === name);
    const training = name === TRAINING ? spec.training : null;
    return (
      <div className="space-y-6">
        <h2 className="text-xl font-bold">{name}</h2>
        {training ? (
          <dl className="space-y-2 text-sm">
            {(["objective", "optimizer", "schedule"] as const).map((key) =>
              training[key] ? (
                <div key={key}>
                  <dt className="font-semibold capitalize">{key}</dt>
                  <dd className="text-soft">
                    <Prose text={training[key]} />
                  </dd>
                </div>
              ) : null,
            )}
          </dl>
        ) : null}
        <Values claims={claims} active={active} show={show} />
      </div>
    );
  }

  const claims = claimsOf(component);
  const steps = claims.filter((c) => c.kind === "step");
  const equations = claims.filter((c) => c.kind === "equation");
  return (
    <div className="space-y-7">
      <header>
        <h2 className="text-xl font-bold">{component.name}</h2>
        <p className="mt-2 text-sm text-soft">
          <Prose text={component.role} />
        </p>
        {component.depends_on?.length ? (
          <p className="mt-2 text-sm">
            Built from{" "}
            {component.depends_on.map((d, at) => (
              <span key={d}>
                {at ? ", " : ""}
                <button type="button" onClick={() => choose(d)} className="font-semibold text-link underline underline-offset-4">
                  {d}
                </button>
              </span>
            ))}
          </p>
        ) : null}
      </header>

      <Values claims={claims} active={active} show={show} />

      {equations.length ? (
        <section>
          <h3 className="border-b-2 border-ink pb-1 font-bold">Equations</h3>
          {equations.map((c) => (
            <button
              key={c.id}
              id={`c:${c.id}`}
              type="button"
              disabled={!c.provenance}
              onClick={() => show(c.provenance!)}
              className={`block w-full border-b border-line py-3 text-left enabled:hover:bg-mark-pale ${c.id === active ? "bg-mark" : ""}`}
            >
              <span className="block overflow-x-auto overflow-y-hidden py-1 text-sm">
                <TeX tex={c.latex!} macros={source?.macros} />
              </span>
              <span className="mt-1.5 block text-xs text-soft">
                <Prose text={c.label} />
              </span>
            </button>
          ))}
        </section>
      ) : null}

      {steps.length ? (
        <section>
          <h3 className="border-b-2 border-ink pb-1 font-bold">Steps, in order</h3>
          <ol>
            {steps.map((c) => (
              <li key={c.id}>
                <button
                  id={`c:${c.id}`}
                  type="button"
                  disabled={!c.provenance}
                  onClick={() => show(c.provenance!)}
                  className={`block w-full border-b border-line py-2 text-left text-sm enabled:hover:bg-mark-pale ${c.id === active ? "bg-mark" : ""}`}
                >
                  <Prose text={c.label} />
                </button>
              </li>
            ))}
          </ol>
        </section>
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------- the gaps ---

const WEIGHT = { blocking: "Can’t build without it", significant: "Changes results", minor: "Small effect" };

export function Decide({
  gap,
  choice,
  decide,
  focused = false,
}: {
  gap: Unknown;
  choice?: string;
  decide: (question: string, choice: string | null) => void;
  focused?: boolean;
}) {
  const [own, setOwn] = useState("");
  const box = useRef<HTMLLIElement>(null);
  useEffect(() => {
    if (focused) box.current?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [focused]);

  return (
    <li ref={box} className={`hole px-4 py-3.5 text-sm ${choice ? "patched" : "on-field"} ${focused ? "outline-3 outline-offset-2 outline-ink" : ""}`}>
      <p className="font-bold">
        <Prose text={gap.question} />
      </p>
      {choice ? (
        <div className="mt-2 flex items-start justify-between gap-3">
          <p>
            You decided: <span className="font-semibold">{choice}</span>
          </p>
          <button type="button" onClick={() => decide(gap.question, null)} className="shrink-0 font-semibold text-link underline underline-offset-4">
            Undo
          </button>
        </div>
      ) : (
        <>
          <p className="mt-1.5">
            {WEIGHT[gap.severity]}. <Prose text={gap.why_it_matters} />
          </p>
          {gap.conventional_default ? (
            <button
              type="button"
              onClick={() => decide(gap.question, gap.conventional_default!)}
              className="mt-3 block w-full bg-white px-3 py-2.5 text-left text-black hover:bg-black hover:text-white [&_.text-soft]:text-inherit"
            >
              <span className="block text-xs text-soft">Use the common choice</span>
              <span className="break-words font-code text-xs">{gap.conventional_default}</span>
            </button>
          ) : null}
          <form
            className="mt-2 flex gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              if (own.trim()) decide(gap.question, own);
            }}
          >
            <input
              value={own}
              onChange={(event) => setOwn(event.target.value)}
              aria-label={`Your answer: ${gap.question}`}
              placeholder="Or type your own"
              className="min-w-0 flex-1 bg-white px-3 py-2 text-black placeholder:text-[#5e5653]"
            />
            <button type="submit" disabled={!own.trim()} className="btn btn-ink">
              Set
            </button>
          </form>
        </>
      )}
    </li>
  );
}

export function Gaps({
  gaps,
  decisions,
  decide,
  focused,
}: {
  gaps: Unknown[];
  decisions: Choice[];
  decide: (question: string, choice: string | null) => void;
  focused: string | null;
}) {
  if (!gaps.length)
    return (
      <p className="text-sm text-soft">
        No open questions were found. That means none survived checking. It does not mean the paper is complete.
      </p>
    );
  const made = new Map(decisions.map((d) => [d.question, d.choice]));
  const usual = gaps.filter((g) => g.conventional_default && !made.has(g.question));
  return (
    <div>
      <p className="mb-4 text-sm text-soft">
        The whole paper was searched for each of these and no answer turned up. Your answers go into the code and the export.
      </p>
      {usual.length > 1 ? (
        <button
          type="button"
          onClick={() => usual.forEach((g) => decide(g.question, g.conventional_default!))}
          className="btn btn-line mb-4 w-full"
        >
          Use the common choice for all {usual.length}
        </button>
      ) : null}
      <ul className="space-y-3">
        {gaps.map((g) => (
          <Decide key={g.question} gap={g} choice={made.get(g.question)} decide={decide} focused={focused === g.question} />
        ))}
      </ul>
    </div>
  );
}

// ------------------------------------------------------------------ asking ---

export function Ask({ id, title, turns, setTurns, show }: {
  id: string;
  title: string;
  turns: Answer[];
  setTurns: (next: (now: Answer[]) => Answer[]) => void;
  show: Show;
}) {
  const [text, setText] = useState("");
  const [waiting, setWaiting] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function send(wanted: string) {
    if (wanted.trim().length < 3 || waiting) return;
    setWaiting(wanted);
    setError(null);
    setText("");
    try {
      const history = turns.slice(-3).map((t) => ({
        question: t.question,
        answer: t.points.map((p) => p.text).join(" ") || "The paper does not say.",
      }));
      const answer = await askPaper(id, wanted, history);
      setTurns((now) => [...now, answer]);
    } catch (cause) {
      setError((cause as Error).message);
      setText(wanted);
    } finally {
      setWaiting(null);
    }
  }

  return (
    <div className="flex min-h-full flex-col">
      <div className="flex-1 space-y-7" aria-live="polite">
        {!turns.length && !waiting ? (
          <div className="text-sm">
            <p className="text-soft">
              Answers come only from this paper, and each one opens the sentence it rests on. If the paper doesn’t say, you’ll be told that.
            </p>
            <div className="mt-4 space-y-2">
              {["What do I need to reproduce the main result?", "What data was it trained on, and how was it prepared?", "Which choices did the ablations show to matter?"].map((s) => (
                <button key={s} type="button" onClick={() => void send(s)} className="block w-full border-[1.5px] border-line px-3 py-2 text-left font-semibold hover:border-ink">
                  {s}
                </button>
              ))}
            </div>
          </div>
        ) : null}
        {turns.map((turn, at) => (
          <article key={at} className="arrive text-sm">
            <h3 className="mb-2 text-base font-bold">{turn.question}</h3>
            {turn.points.map((p) => (
              <button
                key={p.text}
                type="button"
                onClick={() => show(p.provenance)}
                className="mb-2 block w-full text-left hover:bg-mark-pale"
              >
                <Prose text={p.text} />{" "}
                <span className="bg-mark-pale px-1 text-xs font-semibold">{p.provenance.section.replace(/:$/, "")}</span>
              </button>
            ))}
            {turn.silent_on ? (
              <div className="hole px-3 py-2.5">
                <Prose text={turn.silent_on} />
                {turn.usual_choice ? (
                  <span className="mt-1 block">
                    Not from the paper: <Prose text={turn.usual_choice} />
                  </span>
                ) : null}
              </div>
            ) : null}
          </article>
        ))}
        {waiting ? (
          <div className="text-sm">
            <h3 className="mb-1 text-base font-bold">{waiting}</h3>
            <p className="text-soft">Reading the paper…</p>
          </div>
        ) : null}
        {error ? <p role="alert" className=" bg-wrong-pale px-3 py-2 text-sm text-wrong">{error}</p> : null}
      </div>
      <form
        className="sticky bottom-0 mt-6 flex gap-2 bg-sheet py-4"
        onSubmit={(event) => {
          event.preventDefault();
          void send(text);
        }}
      >
        <input value={text} onChange={(e) => setText(e.target.value)} aria-label={`Ask about ${title}`} placeholder="Ask this paper" className="field" />
        <button type="submit" className="btn btn-ink" disabled={!!waiting || text.trim().length < 3}>
          Ask
        </button>
      </form>
    </div>
  );
}

export { MODEL, TRAINING };
