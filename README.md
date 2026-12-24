# Lacuna

**Live: [lacuna-hazel.vercel.app](https://lacuna-hazel.vercel.app)**

Implement papers without guessing.

Give it an arXiv paper. It reads the authors' LaTeX, records every value,
equation and step with the sentence it came from, and lists what the paper
**never says**. You settle those questions, and it writes code with your
decisions marked in it. It can also hold code you already have against the
paper and point at the lines that differ.

The Python package and its command are still called `arxivbot`. The product
name lives in one file, `site/lib/brand.ts`.

## Why

Most paper-to-code tools optimise for producing *complete* code. Papers are
always underspecified, so "complete" means the model invents the 30-40% the
authors left out — and says nothing about which 30-40% that was. The output
looks authoritative and is quietly fabricated.

arxivbot inverts that. The primary artifact is an **`ImplementationSpec`**: a
structured, machine-readable record of what the paper actually states, with
citations, plus an explicit list of what it does not. Code generation is a
rendering of that spec, not a replacement for it.

Two design choices follow from this:

**LaTeX source, not PDF.** arXiv serves the author's original submission at
`arxiv.org/e-print/<id>`. That gives real `\section{}` boundaries, `algorithm`
environments, equations as LaTeX and hyperparameters as `tabular` — all of which
PDF text extraction destroys. Roughly 90% of submissions ship source; PDF is a
fallback, not the main path.

**Structural retrieval, not embeddings.** For a single paper the corpus is
smaller than a model's context window, and LaTeX already tells you which chunk
is the methodology. Chunking that into fixed-size pieces and retrieving by
cosine similarity replaces ground truth with a guess. There is no vector
database here, and for the single-paper path there does not need to be one.

## Install

```bash
git clone https://github.com/nishanthreddyr24-netizen/arxivbot
cd arxivbot
pip install -e .
```

Requires Python 3.11+. The ingestion layer has one dependency (`httpx`) and
needs no API key of any kind.

## Usage

Inspect a paper's structure:

```bash
arxivbot inspect 1706.03762
```

```
Attention Is All You Need
  Ashish Vaswani, Noam Shazeer, Niki Parmar, Jakob Uszkoreit et al.
  1706.03762v7  [cs.CL, cs.LG]
  source: 1,150,988 bytes -> 11 tex files -> 53,878 chars

sections (30):
  Introduction  (2,180 chars)
  Model Architecture  (11,174 chars)
    Encoder and Decoder Stacks  (1,415 chars)
    Attention  (5,820 chars)
    ...

algorithm blocks: 0   tables: 10
appendix sections: ['Attention Visualizations', ...]
```

Print a section's text:

```bash
arxivbot inspect 2006.11239 --show "diffusion" --chars 3000
```

### The app

Two processes: the Python service, and the site in front of it.

```bash
pip install -r requirements.txt uvicorn
python -m uvicorn api.index:app --port 8777
cd site && npm install && npm run dev      # http://localhost:3000
```

| | |
|---|---|
| **Read** | The paper, typeset from its source. Evidence is shaded, and each question the paper leaves open is a red strip placed where it matters. |
| **Left open** | Take the common choice for each gap, type your own, or leave it. |
| **Ask** | Answers made only of sentences that were found in the paper, or a plain "it doesn't say". |
| **Build** | PyTorch, JAX or NumPy for the parts you tick. Each value is traced to its sentence, and any number with no source is listed. |
| **Audit** | Paste an implementation. Each stated value, equation and step is compared with it. |
| **Export** | A zip: the code, `config.yaml` with a source on every line, `DECISIONS.md`, `spec.json`. |
| **Combine** | A part from one paper inside another, with the clashing assumptions worked out first. |

`arxivbot serve` still opens the older single-page interface, which needs no
Node but has none of the above beyond reading and generating.

### Extracting a spec

This is the part that needs a model. Set `GEMINI_API_KEY` in your environment or
a `.env` file — a free key takes a minute to get from
[aistudio.google.com/apikey](https://aistudio.google.com/apikey), no card needed.

```bash
arxivbot spec 1706.03762
```

```
components (4):
  Multi-Head Attention
      Performs multiple attention functions in parallel on linearly projected
      versions of queries, keys, and values, then concatenates the results.
      built from: Scaled Dot-Product Attention
      * h = 8
      * d_k = 64

values: 11 stated, 0 conventional, 1 unverified

the paper does not specify (4):
  [blocking   ] What is the weight initialization scheme for the linear layers?
  [blocking   ] What loss function is used for training?
  [minor      ] How are biases initialized throughout the network?

7 model calls
quotes verified against the source: 92%
```

A `*` marks a value the paper states and whose supporting sentence was found in
the source. A `?` marks one that could not be verified.

### Asking about one part

Extraction happens once per paper. Asking costs nothing and involves no model
call — the spec is already on disk.

```bash
arxivbot ask 1706.03762 "the attention block"
arxivbot ask 1706.03762 "the residual stream"
```

Requests that contradict the paper are honoured, and labelled:

```bash
$ arxivbot ask 1706.03762 "feed forward but with gelu instead of relu"

# !! DEVIATION - activation
#    you asked for : gelu
#    paper states  : relu (Position-wise Feed-Forward Networks)
#    This code implements your choice, not the paper's.
```

### Checking code against a paper

```bash
arxivbot audit 1706.03762 model.py --part "Multi-Head Attention"
```

Prints each line that departs from the paper and exits 1 if there are any, so
a build can stop on it. A model makes the comparison and has to point at a
real line of the file. It can still be wrong, so read the line before changing
it.

```bash
arxivbot question 1706.03762 "how long is the warmup?"
```

### Models

Set one key and it is picked up. Nothing here requires a paid account.

| Variable | Provider |
|---|---|
| `GEMINI_API_KEY` | Gemini, the default. The free tier is enough. |
| `XAI_API_KEY` | Grok |
| `OPENAI_API_KEY` | OpenAI |
| `GROQ_API_KEY` | Groq |
| `OPENROUTER_API_KEY` | OpenRouter |

For a local Ollama set `ARXIVBOT_PROVIDER=ollama`. `ARXIVBOT_MODEL` overrides
the model, `ARXIVBOT_BASE_URL` points at any other OpenAI-compatible endpoint,
and `ARXIVBOT_CONCURRENCY` (default 6) sets how many calls run at once.

Accepts bare ids, versioned ids, and `arxiv.org/abs/...` URLs. Requests are
throttled to the rate arXiv asks of automated clients.

### Caching

Every download is cached locally so repeated runs cost nothing and do not hit
arXiv again. The cache lives on your own machine, per user — nothing is shared
or uploaded:

| Platform | Location |
|---|---|
| Windows | `%LOCALAPPDATA%\arxivbot\Cache` |
| macOS | `~/Library/Caches/arxivbot` |
| Linux | `$XDG_CACHE_HOME/arxivbot`, else `~/.cache/arxivbot` |

Set `ARXIVBOT_CACHE` to override. Inspect or empty it with:

```bash
arxivbot cache            # where it is, how big, what is in it
arxivbot cache --clear    # delete everything cached
```

Papers average a few MB each and nothing is evicted automatically, so run
`--clear` if it grows beyond what you want to keep.

## Design

```
fetch       arXiv metadata and e-print tarball, cached and rate-limited
segment     unpack, find the root .tex, splice \input, cut into sections
map         one call lists the parts; a second checks it against the
              headings and equations it skipped
fill        in parallel: steps and equations per part, values by sweeping
              every section, training settings
doubt       two checklists of what an implementer needs, build and run
challenge   each supposed gap is searched for across the whole paper; an
              answer turns it into a value with a source
locate      in code: every quote is found in the source or its claim is
              demoted, and a value must appear in the sentence cited for it
```

A reading is about a dozen model calls. `pipeline.py` does the reading,
`typeset.py` lays the paper out with source offsets on every token,
`inquire.py` answers questions and audits code, `verify.py` checks generated
code without a model, `synthesize.py` writes it, `export.py` packs it.

The model layer talks to two HTTP APIs directly, Gemini's and the
OpenAI-compatible one. No part of this project will require a paid account.

## Limitations

- **A found sentence is not an understood one.** A real quote can be attached
  to the wrong part.
- **Not reproducible.** Two readings can name or divide parts differently.
- **Figures are invisible.** What a paper says only in a diagram is missed.
- **The site does not run generated code.** It parses it, checks for undefined
  names and lists numbers nobody can account for. Each file ends in a shape
  test to run yourself; paste an error back and it is mended.
- **No PDF fallback.** A submission without LaTeX is refused, not guessed at.
- **No accounts.** Decisions and generated files live in the browser. There is
  no login, billing or per-user limit, so do not expose a deployment with your
  key on it: use the demo mode below.

## Evaluation

    python eval/run.py breadth      # read 30 papers, resumable
    python eval/recall.py           # score readings against eval/gold.json
    python eval/runs.py             # write 17 parts and run them (needs PyTorch)
    python eval/publish.py          # regenerate the site's accuracy page

| | Previous version | This version |
|---|---|---|
| Values found, of 44 listed by hand in 6 papers | 19 | 42 |
| Parts found, of 28 | 20 | 23 |
| Generated PyTorch files that run as written, of 17 | not measured | 15 |
| ... after pasting the error back once | not measured | 16 |
| Stated claims whose sentence was found, 30 papers | 76% | 97% |

The lists in `eval/gold.json` were fixed before scoring. A file that runs has
passed the shape test it ends in, which shows the pieces fit and not that a
trained model would match the paper.

Twenty gap reports from the previous version were audited by hand and seven
were false: the paper did say. Each gap is now challenged against the whole
paper before it is shown. That audit has not been repeated on this version.

## Deploying

`vercel.json` describes both halves, the Next.js site and the Python API, as
one Vercel project ([Services](https://vercel.com/docs/services), in beta).
From the root of the repository:

    vercel deploy --prod

It opens with the papers in `seed/` already read, and what else it can do
depends on what you give it:

| Set in the Vercel project | What the site does |
|---|---|
| nothing | Read-only. The shipped papers, and code and answers already written |
| `GEMINI_API_KEY` | Reads any paper on arXiv, writes, audits and answers, on your quota |
| a private Blob store | Keeps papers visitors read. Without one they go when the server idles |

Read-only is enforced in the model layer by `LLMConfig.cache_only`, which
raises `CacheMiss` rather than calling the provider, so it does not depend on
every endpoint remembering to behave. `ARXIVBOT_DEMO=1` forces it even with a
key. There are no accounts and no limit per visitor yet, so on a public site
with a key, anyone can use up your quota.

To change what ships, read the papers and pack them again:

    python eval/seed_demo.py --warm-all

None of this needs Vercel. The API is an ordinary FastAPI app and runs
anywhere Python does. Combining two papers never calls a model.

Also worth setting in public: `ALLOWED_ORIGINS`, which defaults to `*`.

## Contributing

Issues and PRs welcome. The ingestion layer is the easiest place to help —
LaTeX in the wild is endlessly creative, and papers that segment badly are
useful bug reports. Please include the arXiv id.

## License

MIT — see [LICENSE](LICENSE).
