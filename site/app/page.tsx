import Link from "next/link";

import { Bar, Foot } from "@/components/Bar";
import { Demo } from "@/components/Demo";
import { Find } from "@/components/Find";
import { TeX } from "@/components/TeX";
import { REPO } from "@/lib/brand";

const TRY = [
  ["1706.03762", "Attention Is All You Need"],
  ["2006.11239", "DDPM"],
  ["2106.09685", "LoRA"],
];

function Row({ title, text, children }: { title: string; text: string; children: React.ReactNode }) {
  return (
    <section className="mx-auto grid max-w-[1760px] items-center gap-x-20 gap-y-9 px-5 py-16 sm:px-8 sm:py-24 lg:grid-cols-[0.8fr_1.2fr]">
      <div>
        <h2 className="say">{title}</h2>
        <p className="mt-5 max-w-[44ch] text-lg text-soft">{text}</p>
      </div>
      <div className="min-w-0">{children}</div>
    </section>
  );
}

export default function Home() {
  return (
    <>
      <Bar />
      <div className="mx-auto max-w-[1760px] overflow-hidden pt-8 sm:pt-10">
        <h1 aria-label="Papers leave things out" className="shout pl-5 sm:pl-8">
          <span aria-hidden className="block">
            Papers leave
          </span>
          <span aria-hidden className="mt-[0.06em] flex items-center gap-[0.14em]">
            out
            <span className="lacuna" />
          </span>
        </h1>
        <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-x-16 gap-y-12 px-5 pb-20 pt-10 sm:px-8 sm:pb-28 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
          <div className="max-w-[640px]">
            <p className="mb-8 max-w-[34ch] text-xl font-medium !leading-[1.3]">
              See what an arXiv paper specifies, what it never says, and get code where you made the missing calls.
            </p>
            <Find />
            <p className="mt-4 flex flex-wrap gap-x-5 gap-y-1 text-sm">
              {TRY.map(([id, name]) => (
                <Link key={id} href={`/app?paper=${id}`} className="py-1 font-semibold underline underline-offset-4 hover:no-underline">
                  {name}
                </Link>
              ))}
            </p>
          </div>
          <Demo />
        </div>
      </div>

      <main>
        <Row
          title="Every value has its sentence"
          text="It reads the authors’ LaTeX, not the PDF. A quote that can’t be found in the source is thrown away, and a value without a quote is marked as unverified."
        >
          <table className="w-full border-collapse text-left">
            <caption className="pb-3 text-left text-sm text-soft">From reading “Attention Is All You Need”</caption>
            <tbody>
              {[
                ["number of heads", "h", "8", "Multi-Head Attention"],
                ["key dimensionality", "d_k", "64", "Model Variations"],
                ["inner-layer dimensionality", "d_{ff}", "2048", "Position-wise Feed-Forward Networks"],
                ["warmup steps", "\\mathit{warmup\\_steps}", "4000", "Optimizer"],
              ].map(([name, symbol, value, where]) => (
                <tr key={name} className="border-t border-line last:border-b [&>*]:py-3.5 [&>*]:align-baseline">
                  <th scope="row" className="pr-4 text-base font-semibold">
                    {name}
                    <span className="block text-xs font-normal text-soft">{where}</span>
                  </th>
                  <td className="hidden text-lg sm:table-cell">
                    <TeX tex={symbol} />
                  </td>
                  <td className="text-right font-paper text-xl">
                    <span className="bg-mark px-1.5">{value}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Row>

        <div className="on-field bg-field text-white [&_.text-soft]:text-white">
          <Row
            title="Find where your code drifted"
            text="Paste an implementation you already have. Each equation, step and value in the paper is compared with what your code actually executes."
          >
            <div className="bg-desk [&_.text-wrong]:text-link">
              <div className="code overflow-x-auto py-4">
                {[
                  ["23", "h: int = 12", "wrong"],
                  ["24", "d_k: int = 64", "found"],
                  ["42", "scores = torch.matmul(Q, K.transpose(-2, -1))", "wrong"],
                  ["47", "weights = F.softmax(scores, dim=-1)", ""],
                ].map(([n, text, kind]) => (
                  <div key={n} className={`row ${kind}`}>
                    <span className="no">{n}</span>
                    <span className="tx">{text}</span>
                  </div>
                ))}
              </div>
              <ul className="border-t border-line text-sm sm:text-base">
                <li className="flex gap-4 border-b border-line px-5 py-3.5">
                  <span className="w-14 shrink-0 font-semibold text-wrong">Line 23</span>
                  <span>The code uses 12 heads. The paper uses 8.</span>
                </li>
                <li className="flex gap-4 px-5 py-3.5">
                  <span className="w-14 shrink-0 font-semibold text-wrong">Line 42</span>
                  <span>
                    The scores are never divided by <TeX tex="\sqrt{d_k}" />.
                  </span>
                </li>
              </ul>
            </div>
          </Row>
        </div>

        <Row
          title="Ask, and it can say no"
          text="Answers come from the paper with the passage attached. When the answer isn’t there, it tells you so and doesn’t fill in a plausible one."
        >
          <div className="space-y-8 text-lg">
            <div>
              <p className="mb-2 font-bold">How many warmup steps does the learning rate schedule use?</p>
              <p>
                4000 warmup steps.{" "}
                <span className="bg-mark px-1 text-sm font-semibold">Optimizer</span>
              </p>
            </div>
            <div>
              <p className="mb-2 font-bold">What gradient clipping norm did they use?</p>
              <p className="hole px-5 py-4 font-semibold">The paper does not state a gradient clipping norm.</p>
            </div>
          </div>
        </Row>

        <section className="light bg-sheet">
          <div className="mx-auto grid max-w-[1760px] gap-x-20 gap-y-8 px-5 py-16 sm:px-8 sm:py-24 lg:grid-cols-2">
            <div>
              <h2 className="say">Take a part from one paper, put it in another</h2>
              <p className="mt-5 max-w-[46ch] text-lg">
                You see which assumptions collide before you write anything: sequence order, shapes, training regime. Then it writes the bridge.
              </p>
              <Link href="/merge" className="btn btn-ink mt-7 !min-h-12 !px-6 !text-base">
                Combine two papers
              </Link>
            </div>
            <div className="lg:pt-2">
              <h2 className="text-2xl font-bold tracking-[-0.03em]">Leave with a project</h2>
              <p className="mt-4 max-w-[46ch] text-lg">
                Export the code, a config with a source on every line, and a log of each decision the paper left to you.
              </p>
              <ul className="code mt-6 !text-sm font-medium">
                {["multi_head_attention.py", "config.yaml", "DECISIONS.md", "spec.json", "README.md"].map((f) => (
                  <li key={f} className="border-t border-ink/25 py-1.5">
                    {f}
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </section>

        <section className="mx-auto max-w-[1760px] px-5 py-16 sm:px-8 sm:py-24">
          <h2 className="say max-w-[18ch]">Open source, and runs on your own key</h2>
          <p className="mt-5 max-w-[56ch] text-lg text-soft">
            A free Gemini key is enough. OpenAI, Grok, Groq, OpenRouter and local Ollama models work too.
          </p>
          <div className="mt-7 flex flex-wrap gap-3">
            <Link href="/app" className="btn btn-ink !min-h-12 !px-6 !text-base">
              Read a paper
            </Link>
            <a href={REPO} className="btn btn-line !min-h-12 !px-6 !text-base">
              Get the source code
            </a>
            <Link href="/evidence" className="btn btn-line !min-h-12 !px-6 !text-base">
              See how accurate it is
            </Link>
          </div>
        </section>
      </main>
      <Foot />
    </>
  );
}
