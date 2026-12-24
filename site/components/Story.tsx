"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";

import { TeX } from "./TeX";

/**
 * One page of one paper, and everything the tool does with it, in the room the
 * hero sets up. The page stays while the reader scrolls. At each step a stretch
 * of it is lit, and light runs from there to whatever came of it.
 *
 * The page is section 3.2.2 of arXiv:1706.03762 with its running text left as
 * bars. It gives h and never says whether the projections have a bias.
 */
const BIAS = { none: ["No bias", "bias=False"], bias: ["With bias", "bias=True"] } as const;
type Pick = keyof typeof BIAS;
type Region = "eq" | "quote" | "gap" | "warm";
type Beam = [from: Region, to: string, kind: "found" | "gap"];

const STEPS: { title: string; text: string; beams: Beam[] }[] = [
  {
    title: "It reads the page and keeps the receipts",
    text: "Every value comes with the sentence it was taken from. A quote that isn’t in the authors’ LaTeX is thrown away.",
    beams: [["quote", "heads", "found"], ["warm", "warm", "found"]],
  },
  {
    title: "Then it finds what isn’t there",
    text: "Before a gap is shown, the whole paper is searched for an answer. What’s left is a real decision, and it’s yours.",
    beams: [["gap", "ask", "gap"]],
  },
  {
    title: "Your answer goes into the code",
    text: "PyTorch, JAX or NumPy. Each line that rests on the paper says where, and each line that rests on you says so.",
    beams: [["quote", "h", "found"], ["gap", "bias", "gap"]],
  },
  {
    title: "Already have code? It checks that too",
    text: "This line runs and the shapes are right. It also forgot to divide, and the paper says it should.",
    beams: [["eq", "scores", "gap"]],
  },
  {
    title: "Ask it anything about the paper",
    text: "Answers point to the passage. When there isn’t one, you’re told so and not given a plausible number.",
    beams: [["warm", "answer", "found"]],
  },
];

const Edge = ({ side }: { side: "l" | "r" }) => <i aria-hidden className={`edge ${side}`} />;

const Bars = ({ widths }: { widths: number[] }) => (
  <div aria-hidden className="bars">
    {widths.map((w, at) => (
      <i key={at} style={{ width: `${w}%` }} />
    ))}
  </div>
);

function Passage({ name, step, made }: { name: Region; step: number; made: boolean }) {
  const beam = STEPS[step].beams.find(([from]) => from === name);
  const cut = name === "gap" && step > 0;
  return (
    <div data-from={name} className={`passage at-${name} ${beam ? `lit ${beam[2]}` : ""} ${cut ? "cut" : ""} ${cut && made ? "made" : ""}`}>
      {name === "eq" ? (
        <TeX
          tex={`\\mathrm{Attention}(Q,K,V)=\\mathrm{softmax}\\Big(\\dfrac{QK^{\\top}}{${step === 3 ? "\\colorbox{white}{$\\color{#c20f21}\\sqrt{d_k}$}" : "\\sqrt{d_k}"}}\\Big)V`}
        />
      ) : name === "quote" ? (
        <>
          “In this work we employ <TeX tex="h = 8" /> parallel attention layers, or heads.”
        </>
      ) : name === "warm" ? (
        <TeX tex="\mathit{warmup\_steps} = 4000" />
      ) : cut ? (
        <span className="font-ui font-semibold">{made ? "Decided by you" : "Nothing here about a bias"}</span>
      ) : (
        <Bars widths={[96]} />
      )}
      <Edge side="r" />
    </div>
  );
}

function Page({ step, made }: { step: number; made: boolean }) {
  const on = { step, made };
  return (
    <div className="page">
      <Passage name="eq" {...on} />
      <Bars widths={[100, 97, 62]} />
      <p className="head">
        <span className="num">3.2.2</span>Multi-Head Attention
      </p>
      <Bars widths={[98, 100, 44]} />
      <Passage name="quote" {...on} />
      <Bars widths={[100, 93]} />
      <Passage name="gap" {...on} />
      <Bars widths={[97, 71]} />
      <p className="head">
        <span className="num">5.3</span>Optimizer
      </p>
      <Bars widths={[100, 58]} />
      <Passage name="warm" {...on} />
      <Bars widths={[94, 36]} />
    </div>
  );
}

function Line({ n, text }: { n: number; text: string }) {
  return (
    <div className="row">
      <span className="no">{n}</span>
      <span className="tx">{text || " "}</span>
    </div>
  );
}

function Panel({ step, pick, setPick }: { step: number; pick: Pick | null; setPick: (p: Pick | null) => void }) {
  if (step === 0)
    return (
      <dl className="found-list">
        {[
          ["heads", "number of heads", "8"],
          ["model", "model dimension", "512"],
          ["ff", "feed-forward dimension", "2048"],
          ["warm", "warmup steps", "4000"],
        ].map(([key, name, value]) => (
          <div key={key} data-to={key}>
            <Edge side="l" />
            <dt>{name}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
    );
  if (step === 1)
    return (
      <div data-to="ask" className={`question ${pick ? "made" : ""}`}>
        <Edge side="l" />
        <p className="font-paper text-[clamp(24px,2vw,31px)] leading-[1.2]">
          Do <TeX tex="W^Q" />, <TeX tex="W^K" /> and <TeX tex="W^V" /> have a bias?
        </p>
        <p className="mt-3">It changes the parameter count and the results.</p>
        <div className="mt-6 flex flex-wrap gap-2" role="group" aria-label="Decide">
          {(Object.keys(BIAS) as Pick[]).map((key) => (
            <button
              key={key}
              type="button"
              aria-pressed={pick === key}
              onClick={() => setPick(pick === key ? null : key)}
              className={`btn ${pick === key ? "!bg-black text-white" : "btn-white"}`}
            >
              {BIAS[key][0]}
            </button>
          ))}
        </div>
      </div>
    );
  if (step === 2)
    return (
      <div className="code">
        <Line n={10} text="class Config:" />
        <Line n={11} text="    d_model: int = 512" />
        <div data-to="h" className="lit-lines found">
          <Edge side="l" />
          <Line n={12} text="    h: int = 8  # Multi-Head Attention" />
        </div>
        <Line n={13} text="" />
        <Line n={14} text="class MultiHeadAttention(nn.Module):" />
        <Line n={15} text="    def __init__(self, c):" />
        <Line n={16} text="        super().__init__()" />
        <div data-to="bias" className={`lit-lines ${pick ? "made" : "gap"}`}>
          <Edge side="l" />
          <Line n={17} text={pick ? "        # CHOICE: bias on the projections" : "        # TODO(paper-silent): bias?"} />
          {["q", "k", "v"].map((name, at) => (
            <Line key={name} n={18 + at} text={`        self.W_${name} = Linear(d, d, ${pick ? BIAS[pick][1] : "bias=False"})`} />
          ))}
        </div>
        <Line n={21} text="        self.W_o = Linear(d, d)" />
      </div>
    );
  if (step === 3)
    return (
      <div className="code">
        <Line n={39} text="def attention(Q, K, V, mask=None):" />
        <Line n={40} text="    d_k = Q.size(-1)" />
        <div data-to="scores" className="lit-lines gap">
          <Edge side="l" />
          <Line n={41} text="    scores = Q @ K.transpose(-2, -1)" />
        </div>
        <Line n={42} text="    if mask is not None:" />
        <Line n={43} text="        scores.masked_fill_(mask, -inf)" />
        <Line n={44} text="    return scores.softmax(-1) @ V" />
        <p className="note">
          <strong>Line 41</strong> never divides by <TeX tex="\sqrt{d_k}" />.
        </p>
      </div>
    );
  return (
    <div className="qa">
      <p className="q">How many warmup steps does the schedule use?</p>
      <p className="a" data-to="answer">
        <Edge side="l" />
        4000
      </p>
      <p className="q">What gradient clipping norm did they use?</p>
      <p className="a none">The paper doesn’t state one.</p>
    </div>
  );
}

/** Light from each lit passage to what it became, as straight-edged as light is. */
function useBeams(scene: React.RefObject<HTMLDivElement | null>, step: number, made: boolean) {
  const [beams, setBeams] = useState<{ step: number; drawn: { d: string; kind: string; x1: number; x2: number }[] }>({ step: -1, drawn: [] });
  useLayoutEffect(() => {
    const node = scene.current;
    if (!node) return;
    const measure = () => {
      const box = node.getBoundingClientRect();
      const drawn = STEPS[step].beams.flatMap(([from, to, kind]) => {
        const a = node.querySelector(`[data-from="${from}"] > .edge`)?.getBoundingClientRect();
        const b = node.querySelector(`[data-step="${step}"] [data-to="${to}"] > .edge`)?.getBoundingClientRect();
        if (!a || !b || !a.height || b.left - a.left < 20) return [];
        const [x1, x2] = [a.left - box.left, b.left - box.left + 1];
        const [t1, b1, t2, b2] = [a.top, a.bottom, b.top, b.bottom].map((y) => y - box.top);
        return [{ d: `M${x1} ${t1}L${x2} ${t2}V${b2}L${x1} ${b1}Z`, kind: kind === "gap" && made ? "made" : kind, x1, x2 }];
      });
      setBeams({ step, drawn });
    };
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(node);
    for (const each of node.querySelectorAll("[data-from],[data-to]")) watch.observe(each);
    document.fonts.ready.then(measure).catch(() => undefined);
    return () => watch.disconnect();
  }, [scene, step, made]);
  return beams.step === step ? beams.drawn : [];
}

export function Story() {
  const [step, setStep] = useState(0);
  const [pick, setPick] = useState<Pick | null>(null);
  const root = useRef<HTMLDivElement>(null);
  const scene = useRef<HTMLDivElement>(null);
  const made = pick !== null;
  const beams = useBeams(scene, step, made);

  useEffect(() => {
    const look = new IntersectionObserver(
      (entries) => {
        for (const entry of entries)
          if (entry.isIntersecting) setStep(Number((entry.target as HTMLElement).dataset.at));
      },
      { rootMargin: "-50% 0px -50% 0px" },
    );
    root.current?.querySelectorAll("[data-at]").forEach((node) => look.observe(node));
    return () => look.disconnect();
  }, []);

  return (
    <section ref={root} className="overflow-x-clip" aria-label="What it does">
    <div className="story wrap">
      <div className="story-steps">
        {STEPS.map((each, at) => (
          <div key={each.title} data-at={at} className="story-step" data-now={at === step ? "" : undefined}>
            <h2 className="title-2">{each.title}</h2>
            <p className="mt-5 max-w-[40ch] text-lg text-soft">{each.text}</p>
            {/* On a phone each step carries its own piece of the page. */}
            <div className="story-inline">
              <div className="page">
                {each.beams.map(([from]) => (
                  <Passage key={from} name={from} step={at} made={made} />
                ))}
              </div>
              <div className="panel">
                <Panel step={at} pick={pick} setPick={setPick} />
              </div>
            </div>
          </div>
        ))}
      </div>

      <div className="story-hold">
        <div ref={scene} className="scene">
          <div aria-hidden className="glow" data-kind={STEPS[step].beams.some((b) => b[2] === "gap") ? "gap" : ""} />
          <Page step={step} made={made} />
          <svg key={`${step}${made}`} aria-hidden className="beams">
            <defs>
              {beams.map((beam, at) => (
                <linearGradient key={at} id={`beam${at}`} gradientUnits="userSpaceOnUse" x1={beam.x1} x2={beam.x2} y1="0" y2="0" className={beam.kind}>
                  <stop offset="0" stopOpacity=".95" />
                  <stop offset="1" stopOpacity=".5" />
                </linearGradient>
              ))}
            </defs>
            {beams.map((beam, at) => (
              <g key={at}>
                <path d={beam.d} fill={`url(#beam${at})`} className="halo" />
                <path d={beam.d} fill={`url(#beam${at})`} />
              </g>
            ))}
          </svg>
          <div className="panels">
            {STEPS.map((each, at) => (
              <div key={each.title} data-step={at} className="panel" inert={at !== step}>
                <Panel step={at} pick={pick} setPick={setPick} />
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
    </section>
  );
}
