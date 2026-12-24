import Link from "next/link";

import { Bar, Foot } from "@/components/Bar";
import { Find } from "@/components/Find";
import { Light } from "@/components/Light";
import { Story } from "@/components/Story";
import { Ticks } from "@/components/Ticks";
import evidence from "@/lib/evidence.json";

const TRY = [
  ["1706.03762", "Attention Is All You Need"],
  ["2006.11239", "DDPM"],
  ["2106.09685", "LoRA"],
];

function Tally({ got, fixed = 0, of, children }: { got: number; fixed?: number; of: number; children: React.ReactNode }) {
  return (
    <div className="tally">
      <p className="title-2">
        {got} of {of}
      </p>
      <Ticks got={got} fixed={fixed} of={of} />
      <p className="text-soft">{children}</p>
    </div>
  );
}

/** Two pages facing each other. The strip cut from one fits the hole in the other. */
function Transplant() {
  const page = (side: string, top: number[], bottom: number[]) => (
    <div className={`leaf ${side}`}>
      {[top, bottom].map((widths, half) => (
        <div key={half} className="bars">
          {widths.map((w, at) => (
            <i key={at} style={{ width: `${w}%` }} />
          ))}
        </div>
      ))}
    </div>
  );
  return (
    <div className="leaves" role="img" aria-label="A strip cut from one paper moving into the gap in another">
      {page("from", [55, 100, 96, 100, 92], [100, 94, 98, 100, 61])}
      {page("to", [70, 97, 100, 93, 100], [96, 100, 91, 100, 44])}
      <div className="graft">
        <div className="bars">
          <i style={{ width: "100%" }} />
          <i style={{ width: "94%" }} />
          <i style={{ width: "66%" }} />
        </div>
      </div>
    </div>
  );
}

export default function Home() {
  const { recall, runs } = evidence;
  return (
    <>
      <div data-stage className="stage">
        <Light />
        <Bar />
        <div className="stage-body wrap">
          <div className="relative">
            <h1 className="title-1">Papers leave things out</h1>
            <p className="mt-6 max-w-[36ch] text-xl !leading-[1.4] sm:mt-8">
              Lacuna reads an arXiv paper, shows you what it never says, and writes the code with your answers in it.
            </p>
            <div className="mt-8 max-w-[560px]">
              <Find />
            </div>
            <p className="mt-4 flex flex-wrap gap-x-5 gap-y-1 text-sm">
              {TRY.map(([id, name]) => (
                <Link key={id} href={`/app?paper=${id}`} className="py-1.5 underline decoration-white/50 underline-offset-4 hover:decoration-white">
                  {name}
                </Link>
              ))}
            </p>
          </div>
          <div data-page aria-hidden className="stage-page" />
        </div>
      </div>

      <main>
        <Story />

        <section className="wrap pb-24 pt-16 sm:pb-40 sm:pt-24">
          <div className="mb-14 flex flex-wrap items-end justify-between gap-x-16 gap-y-5">
            <h2 className="title-2 max-w-[20ch]">Scored on a list we wrote before it ran</h2>
            <Link href="/evidence" className="btn btn-line !min-h-12 !px-6 !text-base">
              See what it gets wrong
            </Link>
          </div>
          <div className="grid gap-x-14 gap-y-14 lg:grid-cols-[44fr_28fr_17fr]">
            <Tally got={recall.values.after} of={recall.values.total}>
              values needed to rebuild {recall.papers} well-known papers, found
            </Tally>
            <Tally got={recall.parts.after} of={recall.parts.total}>
              parts of those models, found
            </Tally>
            <Tally got={runs.first} fixed={runs.repaired - runs.first} of={runs.total}>
              generated files ran first time, and one more after its error was pasted back
            </Tally>
          </div>
        </section>

        <section className="wrap grid items-center gap-x-20 gap-y-12 py-16 sm:py-24 lg:grid-cols-[0.62fr_1.1fr]">
          <div>
            <h2 className="title-2">Move a part from one paper into another</h2>
            <p className="mt-5 max-w-[42ch] text-lg text-soft">
              See where their assumptions clash before anything is written. Then export the project: code, a sourced config, and a log of every decision you made.
            </p>
            <Link href="/merge" className="btn btn-white mt-8 !min-h-12 !px-6 !text-base">
              Combine two papers
            </Link>
          </div>
          <Transplant />
        </section>

        <section className="slot">
          <div className="wrap">
            <h2 className="title-1 text-center">What did yours leave out?</h2>
            <div className="slot-gap">
              <Find />
            </div>
          </div>
          <div aria-hidden className="slot-light" />
          <p className="slot-note text-sm text-soft">
            Open source. Runs on a free Gemini key, or OpenAI, Grok, Groq, OpenRouter and local Ollama models.
          </p>
        </section>
      </main>
      <Foot />
    </>
  );
}
