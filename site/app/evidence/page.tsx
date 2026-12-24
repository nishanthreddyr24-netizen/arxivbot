import type { Metadata } from "next";

import { Bar, Foot } from "@/components/Bar";
import { Ticks } from "@/components/Ticks";
import { NAME, REPO } from "@/lib/brand";
import evidence from "@/lib/evidence.json";

export const metadata: Metadata = {
  title: "Accuracy",
  description: `What ${NAME} was measured on, what it gets wrong, and how to check.`,
};

const pct = (value: number) => `${Math.round(value * 100)}%`;

const AREAS: Record<string, string> = {
  efficiency: "Efficiency",
  generative: "Generative models",
  graph: "Graph networks",
  optimisation: "Optimisation",
  rl: "Reinforcement learning",
  transformer: "Transformers",
  vision: "Vision",
};

/** What a reading found of a list fixed beforehand, now and before. */
function Found({ label, before, after, total }: { label: string; before: number; after: number; total: number }) {
  return (
    <div>
      <h3 className="flex flex-wrap items-baseline justify-between gap-x-6">
        <span className="title-3">
          {after} of {total} {label}
        </span>
        <span className="text-sm text-soft">The previous version found {before}</span>
      </h3>
      <Ticks got={after} of={total} />
    </div>
  );
}

export default function EvidencePage() {
  const { corpus, areas, audit, recall, runs } = evidence;
  const refused = evidence.refused as { id: string; short: string }[];
  return (
    <>
      <Bar />
      <main>
        <div className="slit">
          <div className="wrap grid items-end gap-x-16 gap-y-6 pb-14 pt-10 sm:pb-20 sm:pt-16 lg:grid-cols-[auto_1fr]">
            <h1 className="font-paper text-[clamp(110px,19vw,330px)] leading-[0.78] tracking-[-0.05em]">{pct(corpus.quotes)}</h1>
            <div>
            <p className="max-w-[44ch] text-xl">
              of what it says a paper states was found, word for word, in the authors’ source. Averaged over {corpus.extracted} papers. The rest is dropped or shown as unverified.
            </p>
            {evidence.corpus_outdated ? (
              <p className="mt-4 max-w-[60ch] text-soft">
                This figure and the table by field were measured on the previous version. A new run is under way.
              </p>
            ) : null}
            </div>
            <div className="lg:col-span-2">
              <Ticks got={Math.round(corpus.quotes * 100)} of={100} />
            </div>
          </div>
        </div>

        <div className="wrap space-y-24 py-20 sm:space-y-32 sm:py-28">
          <section className="grid gap-x-20 gap-y-8 lg:grid-cols-[0.8fr_1.2fr]">
            <div>
              <h2 className="title-3">Does it find what you need?</h2>
              <p className="mt-4 max-w-[48ch] text-soft">
                For {recall.papers} well-known papers we listed the parts and values you’d need to implement each one, then counted how many a reading found. The list was fixed before scoring.
              </p>
            </div>
            <div className="space-y-8">
              <Found label="values" {...recall.values} />
              <Found label="parts" {...recall.parts} />
            </div>
          </section>

          <section className="grid gap-x-20 gap-y-8 lg:grid-cols-[0.8fr_1.2fr]">
            <div>
              <h2 className="title-3">Does the code run?</h2>
            </div>
            <div className="max-w-[62ch] space-y-4">
              <Ticks got={runs.first} fixed={runs.repaired - runs.first} of={runs.total} />
              <p>
                <strong>{runs.first} of {runs.total}</strong> generated PyTorch files ran as written and passed the shape test they end in. Pasting the error back once brought it to <strong>{runs.repaired}</strong>. The parts came from 8 papers and were fixed before any was written.
              </p>
              <p className="text-soft">
                Running shows that the pieces fit together. It doesn’t show that a trained model would match the paper’s results.
              </p>
            </div>
          </section>

          <section className="grid gap-x-20 gap-y-8 lg:grid-cols-[0.8fr_1.2fr]">
            <div>
              <h2 className="title-3">Does it hold across fields?</h2>
              <p className="mt-4 max-w-[48ch] text-soft">
                {corpus.papers} papers were chosen before any was run. The last column is the share of claims whose sentence was found in the source.
              </p>
              {refused.length ? (
                <p className="mt-4 max-w-[48ch] text-soft">
                  {refused.map((r) => r.short).join(" and ")} could not be read. {refused.length === 1 ? "It was" : "They were"} submitted without usable LaTeX, and it says so instead of guessing.
                </p>
              ) : null}
            </div>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[420px] border-collapse tabular-nums">
                <thead>
                  <tr className="border-b-2 border-ink text-right text-sm [&>th]:py-2 [&>th]:pl-5 [&>th]:font-semibold">
                    <th className="!pl-0 text-left">Field</th>
                    <th>Papers</th>
                    <th>Parts each</th>
                    <th>Left open each</th>
                    <th>Sentence found</th>
                  </tr>
                </thead>
                <tbody>
                  {areas.map((row) => (
                    <tr key={row.area} className="border-b border-line text-right [&>td]:py-2.5 [&>td]:pl-5">
                      <th scope="row" className="py-2.5 text-left font-semibold">
                        {AREAS[row.area] ?? row.area}
                      </th>
                      <td>{row.papers}</td>
                      <td>{row.components.toFixed(1)}</td>
                      <td>{row.gaps.toFixed(1)}</td>
                      <td>
                        <span className="bg-mark px-1.5 font-bold">{pct(row.quotes)}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="grid gap-x-20 gap-y-8 lg:grid-cols-[0.8fr_1.2fr]">
            <div>
              <h2 className="title-3">Is the paper really silent?</h2>
            </div>
            <div className="max-w-[62ch] space-y-4">
              <p>
                Saying a paper leaves something out is the easiest claim to get wrong. In an audit of an earlier version, {audit.false} of {audit.sampled} such reports were false: the paper did say, somewhere the tool hadn’t looked.
              </p>
              <p>
                So each one is now challenged. The whole paper is searched for an answer, the passages found go back to the model, and if they settle the question it becomes a value with a source.
              </p>
            </div>
          </section>

          <section className="grid gap-x-20 gap-y-8 lg:grid-cols-[0.8fr_1.2fr]">
            <div>
              <h2 className="title-3">What it still gets wrong</h2>
            </div>
            <ul className="max-w-[62ch]">
              {[
                "Finding the sentence isn’t understanding it. A quote can be real and attached to the wrong part.",
                "Two readings of the same paper can name or divide its parts differently.",
                "Figures are images, so anything a paper says only in a diagram is missed.",
                "Generated code is checked for syntax, missing names and unsourced numbers. The site doesn’t run it, and it can be wrong in ways those checks don’t see.",
                "Papers submitted to arXiv as PDF only can’t be read at all.",
              ].map((line) => (
                <li key={line} className="border-t border-line py-3.5 last:border-b">
                  {line}
                </li>
              ))}
            </ul>
          </section>

          <p className="text-sm text-soft">
            Published {evidence.generated}. Readings used {evidence.model}; the code that was run was written by {runs.model.split("/")[1]}. The scripts, papers and raw results are in{" "}
            <a href={REPO} className="font-semibold text-link underline underline-offset-4">
              the repository
            </a>
            , under eval.
          </p>
        </div>
      </main>
      <Foot />
    </>
  );
}
