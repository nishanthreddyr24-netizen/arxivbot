"""Reading a paper into a spec, with every call that can run at once doing so.

Three rounds, each a set of narrow questions asked in parallel:

1. *Map.* One call over the whole paper names the parts of the method.
2. *Fill.* One call per part for its interface, equations and steps, and one
   per stretch of the paper for every concrete setting written there.
3. *Doubt.* One call proposes what the paper leaves open, then each proposal
   is challenged separately against the passages most likely to answer it.

The settings sweep is what the earlier design lacked. Values were asked for
component by component, over sections whose *titles* matched the component's
name, so the Transformer came back without its head count, its feed-forward
width or its attention at all: the sentences were in the paper and never put
in front of the model. Here every section is read for values whatever it is
called, and a value finds its component afterwards.

The rules about evidence are unchanged and live in :mod:`arxivbot.extract`:
the model supplies a quote, this code finds it in the source or does not.
"""

from __future__ import annotations

import os
import re
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from enum import Enum

from pydantic import BaseModel, Field

from arxivbot import __version__
from arxivbot.extract import (
    SYSTEM,
    RawAssumptions,
    RawEquation,
    RawTensor,
    RawUnknown,
    Report,
    _canonical,
    _gap_terms,
    _passages,
    _section_at,
    _strip_markup,
    locate,
    official_repo,
)
from arxivbot.ingest.latex import ALGORITHM_ENVS, EQUATION_ENVS, Document, Section, extract_environments
from arxivbot.llm import LLMConfig, LLMError, QuotaSpent, complete_json
from arxivbot.spec import (
    Assumptions,
    Component,
    Confidence,
    Equation,
    Extractor,
    Hyperparameter,
    ImplementationSpec,
    Provenance,
    Severity,
    Step,
    TensorSpec,
    TrainingSpec,
    Unknown,
)

Listener = Callable[[str, dict], None]

MAP_CHARS = 140_000
"""The whole paper goes in once, to be mapped. About 35k tokens."""

DETAIL_CHARS = 26_000
SWEEP_CHARS = 22_000
MAX_SWEEPS = 7
MAX_GAPS = 12

# How many parts one call describes, and how many gaps one call checks. A free
# Gemini key allows about fifteen requests a minute. One question per call was
# thirty-one of them, so every paper stopped half way for the clock to turn.
PARTS_PER_CALL = 3
GAPS_PER_CALL = 4


def _groups(items: list, size: int) -> list[list]:
    return [items[i : i + size] for i in range(0, len(items), size)]


def _concurrency() -> int:
    try:
        return max(1, int(os.environ.get("ARXIVBOT_CONCURRENCY", "6")))
    except ValueError:
        return 6


# ------------------------------------------------------- what is asked for ---


class Kind(str, Enum):
    MODULE = "module"
    LOSS = "loss"
    SCHEDULE = "schedule"
    PROCEDURE = "procedure"
    DATA = "data"


class MappedPart(BaseModel):
    name: str = Field(description="The paper's own name for it")
    kind: Kind = Field(
        description="module: a layer or block. loss: an objective. schedule: a "
        "value that changes over steps. procedure: an algorithm such as "
        "sampling or a training loop. data: tokenisation, patching, augmentation"
    )
    role: str = Field(description="What it does, in one plain sentence")
    quote: str | None = Field(
        default=None,
        description="The sentence that introduces or defines it, copied verbatim",
    )
    depends_on: list[str] = Field(
        default_factory=list,
        description="Names from this same list that it is built out of",
    )


class PaperMap(BaseModel):
    parts: list[MappedPart]


_SIGNS = re.compile("[\u221a\u2211\u220f\u222b\u2202\u2207]")


def _step(text: str, source: Provenance | None) -> Step:
    """A step in the model's words, unless it garbled the maths.

    Asked for prose, a model turns ``\\sqrt{d_k}`` into a symbol of its own
    choosing, and has been seen picking a summation sign. When the words hold
    a sign the source does not, the source is the better wording.
    """
    if source and any(sign not in source.quote for sign in _SIGNS.findall(text)):
        text = source.quote
    return Step(text=text, provenance=source)


class RawStep(BaseModel):
    text: str = Field(description="One operation, as an instruction")
    quote: str | None = Field(
        default=None, description="The verbatim text it comes from"
    )


class PartDetail(BaseModel):
    name: str = Field(default="", description="The part this describes, copied exactly")
    inputs: list[RawTensor] = Field(default_factory=list)
    outputs: list[RawTensor] = Field(default_factory=list)
    equations: list[RawEquation] = Field(default_factory=list)
    steps: list[RawStep] = Field(default_factory=list)
    assumptions: RawAssumptions


class PartDetails(BaseModel):
    items: list[PartDetail] = Field(default_factory=list)


class Phase(str, Enum):
    ARCHITECTURE = "architecture"
    TRAINING = "training"
    DATA = "data"
    INFERENCE = "inference"


class RawSetting(BaseModel):
    name: str = Field(description="What the value sets, e.g. 'number of heads'")
    symbol: str | None = Field(
        default=None, description="The paper's symbol for it, e.g. 'h' or 'd_ff'"
    )
    value: str = Field(description="The value exactly as written")
    quote: str = Field(
        description="The verbatim sentence, equation or table row that gives the value"
    )
    part: str | None = Field(
        default=None,
        description="The one listed part it configures, name copied exactly; "
        "null when it configures training or the whole model",
    )
    phase: Phase
    condition: str | None = Field(
        default=None,
        description="When it holds only for one model size, dataset or experiment, which",
    )


class Settings(BaseModel):
    items: list[RawSetting] = Field(default_factory=list)


class TrainingSummary(BaseModel):
    objective: str | None = Field(default=None, description="The loss minimised")
    optimizer: str | None = None
    schedule: str | None = Field(default=None, description="Learning rate schedule")
    datasets: list[str] = Field(default_factory=list)
    hardware: str | None = None


# ---------------------------------------------------------- choosing text ---


def _pieces(doc: Document) -> list[tuple[str, str]]:
    """Every section's own text, in order, with its title. No bibliography."""
    if not doc.sections:
        return [(doc.meta.title, doc.tex)]
    return [(s.title, s.body) for s in doc.sections if s.body.strip()]


def _whole(doc: Document, limit: int) -> str:
    out, used = [], 0
    for title, body in _pieces(doc):
        text = f"## {title}\n{body}"
        if used + len(text) > limit:
            out.append(text[: max(0, limit - used)])
            break
        out.append(text)
        used += len(text)
    return "\n\n".join(out)


_SETUP = re.compile(r"background|preliminar|notation|problem (?:statement|setup)", re.I)


def _method(doc: Document) -> list[Section]:
    """The method, with the background section when it does the defining.

    DDPM writes its forward and reverse processes under "Background" and then
    never restates them. A background that contains display equations is part
    of the method whatever it is called.
    """
    method = doc.methodology() or doc.sections[:6]
    extra = [
        s
        for s in doc.sections
        if s.level == 1
        and s not in method
        and _SETUP.search(s.title)
        and re.search(r"\\begin\{(?:equation|align|gather)|\\\[|\$\$", doc.content(s))
    ]
    return sorted([*extra, *method], key=lambda s: s.start)


_WORD = re.compile(r"[a-z][a-z0-9]{2,}")


def _about(doc: Document, subjects: list[tuple[str, str]], limit: int) -> str:
    """The sections that talk about these things, whatever they are titled.

    Scored on the words of each name, where a hit in a heading counts for
    several in the text. Each subject gets its share of the room before any
    gets more, and the result is in the paper's own order, so that a
    definition still comes before its use.
    """
    pieces = _pieces(doc)
    ranked: list[list[int]] = []
    every: set[str] = set()
    for name, role in subjects:
        words = set(_WORD.findall(name.lower())) or {name.lower()}
        every |= words
        hints = set(_WORD.findall(role.lower())) - words
        scored = []
        for index, (title, body) in enumerate(pieces):
            low, head = body.lower(), title.lower()
            score = sum(8 for w in words if w[:6] in head)
            score += sum(min(low.count(w), 6) for w in words)
            score += sum(0.3 for w in hints if w in low)
            if name.lower() in low:
                score += 6
            if score >= 1:
                scored.append((score, index))
        ranked.append([i for _, i in sorted(scored, key=lambda row: (-row[0], row[1]))])

    chosen: dict[int, str] = {}
    used = 0
    for turn in range(max((len(r) for r in ranked), default=0)):
        for order in ranked:
            if turn >= len(order) or order[turn] in chosen or limit - used < 400:
                continue
            title, body = pieces[order[turn]]
            body = body[: min(limit - used, 9_000)]
            chosen[order[turn]] = f"## {title}\n{body}"
            used += len(body)
    if not chosen:
        return _whole(doc, limit)

    text = [chosen[i] for i in sorted(chosen)]
    for env in extract_environments(doc.tex, ALGORITHM_ENVS[:4]):
        body = env.body[:3000]
        if every & set(_WORD.findall(body.lower())) and used + len(body) < limit:
            text.append(f"## Algorithm\n{body}")
            used += len(body)
    return "\n\n".join(text)


# A section that only surveys other people's work holds other people's values.
_ELSEWHERE = re.compile(
    r"related work|prior work|acknowledg|broader impact|conclusion|references", re.I
)


def _stretches(doc: Document, report: Report) -> list[str]:
    """The paper cut into sweep-sized runs of whole sections."""
    runs: list[str] = []
    current, used = [], 0
    for title, body in _pieces(doc):
        if _ELSEWHERE.search(title):
            continue
        # A section longer than one sweep is cut, not skipped.
        for at in range(0, len(body), SWEEP_CHARS):
            text = f"## {title}\n{body[at : at + SWEEP_CHARS]}"
            if current and used + len(text) > SWEEP_CHARS:
                runs.append("\n\n".join(current))
                current, used = [], 0
            current.append(text)
            used += len(text)
    if current:
        runs.append("\n\n".join(current))

    # Prose with no digits in it states no values.
    runs = [r for r in runs if len(re.findall(r"\d", r)) > 3]
    if len(runs) > MAX_SWEEPS:
        report.warnings.append(
            f"long paper: values were read from the first {MAX_SWEEPS} of "
            f"{len(runs)} stretches, so late appendices are not covered"
        )
    return runs[:MAX_SWEEPS]


# --------------------------------------------------------------- the calls ---


def _map(doc: Document, config: LLMConfig, limit: int) -> PaperMap:
    prompt = (
        f"Paper: {doc.meta.title}\n\n"
        "Someone is going to reimplement the method this paper proposes. List "
        f"the parts they will write, at most {limit}, most central first.\n\n"
        "A part is something they would write as a class or function of its "
        "own: a layer, a block, a loss, a schedule, a sampling or training "
        "procedure, a preprocessing step.\n"
        "- Name the specific part, not only the assembly it sits in. When a "
        "block is built from an operation the paper defines separately, list "
        "both, and put the inner one in the outer one's depends_on.\n"
        "- Include the unglamorous pieces that wrap or connect the others, "
        "such as a residual connection with its normalisation, when the "
        "method uses them.\n"
        "- Leave out anything that belongs to a method the paper only "
        "compares against, discusses or cites. If this paper's own model does "
        "not contain it, it is not a part.\n"
        "- Leave out symbols, single tensor operations, datasets, metrics and "
        "the finished model as a whole.\n"
        "- One entry per thing. Two names for one thing are one entry.\n\n"
        f"{_whole(doc, MAP_CHARS)}"
    )
    return complete_json(prompt, PaperMap, system=SYSTEM, config=config)


def _end(doc: Document, section: Section) -> int:
    children = doc.children(section)
    return children[-1].end if children else section.end


def _map_more(
    doc: Document, parts: list[MappedPart], config: LLMConfig, limit: int
) -> PaperMap:
    """Walk the method's own headings and ask what the first list skipped.

    One reading of a whole paper names its headline parts and passes over the
    rest. The headings are a checklist the authors wrote: each one is either
    covered by something already listed or it is not, and that is a question
    with an answer.
    """
    sections = _method(doc)
    headings, seen = [], set()
    for section in sections:
        for each in (section, *doc.children(section)):
            if each.title and each.title not in seen:
                seen.add(each.title)
                headings.append(each.title)
    listed = "\n".join(f"  - {p.name}: {p.role}" for p in parts)
    text = "\n\n".join(f"## {s.title}\n{doc.content(s)}" for s in sections)
    equations = [
        " ".join(env.body.split())[:120]
        for s in sections
        for env in extract_environments(doc.tex[s.start : _end(doc, s)], EQUATION_ENVS)
    ][:24]
    prompt = (
        f"Paper: {doc.meta.title}\n\n"
        "These parts of the paper's method are already listed:\n"
        f"{listed}\n\n"
        "The method is written under these headings:\n"
        + "\n".join(f"  - {h}" for h in headings[:40])
        + (
            "\n\nand defines things in these equations:\n"
            + "\n".join(f"  - {e}" for e in equations)
            if equations
            else ""
        )
        + "\n\nGo through the headings and the equations one at a time. Every "
        "equation is computed by some part; if none of the listed parts "
        "computes it, that part is missing. Where it describes something a reimplementer has to write that "
        "is not in the list, add it. Look in particular for: how the input is "
        "turned into what the model consumes, how position or time is encoded, "
        "what wraps each layer (residuals, normalisation), the objective, any "
        "schedule, each direction or stage of a process, how weights are "
        "initialised or combined, and how the model is run at inference.\n\n"
        f"Add at most {limit}. Do not repeat a listed part under another name, "
        "do not add anything the paper only compares against, and do not add "
        "the finished model as a whole. An empty list is a correct answer.\n\n"
        f"{text[:70_000]}"
    )
    return complete_json(prompt, PaperMap, system=SYSTEM, config=config)


def _fill(parts: list[MappedPart], doc: Document, config: LLMConfig) -> PartDetails:
    listed = "\n".join(f"  - {p.name}: {p.role}" for p in parts)
    prompt = (
        f"Paper: {doc.meta.title}\n\n"
        f"Describe each of these parts precisely enough to write it:\n{listed}\n\n"
        "Give one entry per part, with its name copied exactly.\n"
        "- inputs, outputs: tensors with symbolic shapes in the paper's own "
        "dimension names. Leave a shape empty when the paper gives no way to "
        "know it.\n"
        "- equations: the ones that define this part, LaTeX copied exactly as "
        "the paper writes it. Not equations for other parts.\n"
        "- steps: what happens to the input, in order, one operation per "
        "step, each with the verbatim text it comes from. Only operations the "
        "paper describes.\n"
        "- assumptions: no paper writes these down. Infer them from how the "
        "part is used. modality is what it is handed (`any` only for "
        "something shape-agnostic). ordering is whether reordering the input "
        "changes the output. regime is the training setting it was designed "
        "in. norm_position is where normalisation sits relative to the "
        "residual branch, `none` if this part has none.\n\n"
        f"{_about(doc, [(p.name, p.role) for p in parts], DETAIL_CHARS)}"
    )
    return complete_json(prompt, PartDetails, system=SYSTEM, config=config)


def _sweep(text: str, names: list[str], doc: Document, config: LLMConfig) -> Settings:
    listed = "\n".join(f"  {name}" for name in names)
    prompt = (
        f"Paper: {doc.meta.title}\n\n"
        "Below is one stretch of the paper. List every concrete setting in it "
        "that someone reproducing the authors' own method has to copy: sizes, "
        "counts, rates, probabilities, coefficients, schedules, thresholds, "
        "batch sizes, step counts, named choices such as an activation or an "
        "optimiser.\n"
        "- One entry per value. Read tables and equations as well as prose. "
        "Split `a = b = 64` into two entries.\n"
        "- The quote must contain the value and be copied character for "
        "character, LaTeX included.\n"
        "- When a table gives a value per model size, give one entry per size "
        "and put the size in `condition`.\n"
        "- Leave out results, scores, timings, dataset statistics, citations, "
        "and settings of methods the paper only compares against.\n"
        "- An empty list is the right answer for text that sets nothing.\n\n"
        f"Parts of this paper's method:\n{listed}\n\n{text}"
    )
    return complete_json(prompt, Settings, system=SYSTEM, config=config)


def _train(doc: Document, config: LLMConfig) -> TrainingSummary:
    prompt = (
        f"Paper: {doc.meta.title}\n\n"
        "How do the authors train their own model? Give the objective, the "
        "optimiser, the learning rate schedule, the datasets and the hardware, "
        "each as briefly as the paper allows, and null for anything the paper "
        "does not say.\n\n"
        + _about(
            doc,
            [(
                "training optimizer learning rate experiments setup implementation details",
                "batch loss objective dataset epochs steps GPU",
            )],
            40_000,
        )
    )
    return complete_json(prompt, TrainingSummary, system=SYSTEM, config=config)


class Finding(BaseModel):
    question: str = Field(
        description="One full question that names the part and the exact thing "
        "undecided, e.g. 'Do the query, key and value projections in "
        "Multi-Head Attention have bias terms?'. Never the topic's own wording."
    )
    settled_by: str | None = Field(
        default=None,
        description="The verbatim text that settles it. Null if nothing does.",
    )
    why_it_matters: str = Field(description="What a wrong choice does, one sentence")
    severity: Severity
    usual_choice: str | None = Field(
        default=None,
        description="What implementations usually do, short enough to paste into code",
    )
    applies_to: str | None = Field(
        default=None, description="The listed part it concerns, name copied exactly"
    )


class Findings(BaseModel):
    items: list[Finding] = Field(default_factory=list)


# What an implementer ends up deciding, whatever the field. Asked "what does
# this paper leave out?" a model answers "nothing" about as often as not; asked
# about each of these in turn it has to look.
_BUILD = (
    "how weights are initialised",
    "whether linear projections carry a bias",
    "the normalisation used, where it sits, and its epsilon",
    "the activation function, and which variant",
    "where dropout or other regularisation is applied",
    "what is masked or padded, and with what value",
    "what happens at a boundary: the first or last element, step or index",
    "the order of two operations the text does not order",
    "whether parameters are shared or separate",
    "a size, count or scale the text uses without giving",
    "numerical precision or a constant added for stability",
)
_RUN = (
    "the optimiser's coefficients and weight decay",
    "the learning rate, its warmup and its decay",
    "batch size, and how many steps or epochs",
    "gradient clipping or accumulation",
    "how data is preprocessed, tokenised, normalised or augmented",
    "the relative weight of the loss terms and how the loss is reduced",
    "weight averaging, early stopping or how the final checkpoint is chosen",
    "how outputs are produced at inference: sampling, search or thresholds",
)


def _doubt(
    checks: tuple[str, ...], known: str, text: str, doc: Document, config: LLMConfig
) -> Findings:
    listed = "\n".join(f"  - {c}" for c in checks)
    prompt = (
        f"Paper: {doc.meta.title}\n\n"
        "Someone is writing this method from scratch with only this paper. "
        "Below are the kinds of decision that usually have to be made. Go "
        "through them one at a time against the parts listed. For each that "
        "this method really requires, ask whether the text settles it.\n\n"
        f"Topics to check:\n{listed}\n\n"
        "Report the decisions an implementer has to make, at most 10, and for "
        "each:\n"
        "- settled_by: copy the text that settles it, or null when nothing in "
        "the paper does. Be strict in both directions. Naming a thing is not "
        "specifying it: 'we use normalisation' does not say which.\n"
        "- severity: blocking if no code can be written without choosing, "
        "significant if results would plausibly change, minor otherwise. "
        "Blocking is rare.\n"
        "Skip a decision that does not arise for this method. Ask about one "
        "thing at a time, concretely enough that one line of code answers it. "
        "Do not ask about baselines, metrics or hardware.\n\n"
        f"Already extracted from the paper:\n{known}\n\n{text}"
    )
    return complete_json(prompt, Findings, system=SYSTEM, config=config)


class Check(BaseModel):
    number: int = Field(description="The question's number")
    answered: bool = Field(
        description="True only if a passage states the answer outright"
    )
    answer: str | None = Field(default=None, description="As briefly as it can be put")
    quote: str | None = Field(
        default=None, description="The verbatim text stating it, copied exactly"
    )


class Checks(BaseModel):
    items: list[Check] = Field(default_factory=list)


def _challenge(
    gaps: list[RawUnknown], doc: Document, config: LLMConfig
) -> list[tuple[tuple[str, Provenance] | None, list[str], bool]]:
    """Look, anywhere in the paper, for the answers these gaps say are absent.

    Saying a paper omits what it states plainly is the worst thing this tool
    can do: an audit of twenty gaps once found seven like that. So a gap is
    proposed by one call and has to survive another that sees only the
    passages most likely to refute it.

    Returns, per gap: the answer and its source if there is one, the sections
    that were searched, and whether the check was actually carried out.
    """
    blocks, searched = [], []
    for number, gap in enumerate(gaps, 1):
        found = _passages(doc, _gap_terms(gap.question, gap.applies_to))[:5]
        searched.append(list(dict.fromkeys(title for title, _ in found)))
        text = "\n\n".join(f"[{title}]\n{body}" for title, body in found)
        blocks.append(f"=== {number}. {gap.question}\n\n{text or '(no passage mentions it)'}")

    prompt = (
        f"Paper: {doc.meta.title}\n\n"
        "Someone claims this paper never answers the questions below. Under "
        "each are the passages most likely to prove them wrong.\n\n"
        "Give one entry per question. `answered` is true if a passage states "
        "the answer outright; then copy the text that states it, verbatim. "
        "That may be a sentence, a table row or a line of an equation. If a "
        "question asks several things, true when the main one is stated.\n"
        "A passage that only discusses the topic, cites another paper for it, "
        "or says it of a different part of the model is not an answer. Do not "
        "infer, and do not fill in what papers usually do.\n\n"
        + "\n\n".join(blocks)
    )
    checks = complete_json(prompt, Checks, system=SYSTEM, config=config)
    verdicts = {c.number: c for c in checks.items}

    out = []
    for number, _ in enumerate(gaps, 1):
        verdict, answer = verdicts.get(number), None
        if verdict and verdict.answered and verdict.answer:
            # The rule every other claim lives under. No locatable quote, no
            # evidence, and the gap stands.
            if source := _cite(doc, verdict.quote):
                answer = (verdict.answer, source)
        out.append((answer, searched[number - 1], verdict is not None))
    return out


def _known(
    components: list[Component],
    training: TrainingSpec | None,
    general: list[Hyperparameter],
) -> str:
    def values(hps: list[Hyperparameter]) -> str:
        return ", ".join(f"{h.name}={h.value}" for h in hps[:25] if h.value)

    lines = [f"- {c.name}: {values(c.hyperparameters)}" for c in components]
    if general:
        lines.append(f"- whole model: {values(general)}")
    if training:
        lines.append(
            f"- training: objective={training.objective}, optimiser="
            f"{training.optimizer}, schedule={training.schedule}, "
            f"{values(training.hyperparameters)}"
        )
    return "\n".join(lines)


# ---------------------------------------------------------------- evidence ---


_SEAM = re.compile(
    r"\.\.\.+|\u2026|\\ldots|\$\$\$.*?\$\$\$|~?\\\w*cite\w*\*?(?:\[[^\]]*\])*\{[^}]*\}|%|\[[\d,; ]+\]"
    r"|\n|:\s|(?<=[.;])\s+(?=[A-Z])"
)
_PIECE_WORDS = 6


def _fragments(quote: str | None, prefer: str | None = None) -> list[str]:
    """The parts of a quote that can stand alone, best first.

    A model asked to copy a passage joins two sentences with an ellipsis, or
    rewrites the citation in the middle, and the whole then matches nothing
    even though every word of it is in the paper. Each piece is held to the
    same test as any quote, and is long enough to be an address on its own.
    Only the piece that was found is ever stored or shown.
    """
    found = [p.strip() for p in _SEAM.split(quote or "") if p and len(p.split()) >= _PIECE_WORDS]
    if len(found) == 1 and found[0] == (quote or "").strip():
        return []
    return sorted(
        found, key=lambda p: (bool(prefer) and supports(p, prefer), len(p)), reverse=True
    )


def _cite(
    doc: Document, *candidates: str | None, prefer: str | None = None
) -> Provenance | None:
    """Provenance for the first candidate that is really in the paper.

    The stored quote is the paper's text at the span found, not the model's
    rendering of it. They agree up to markup, and where they differ it is the
    paper that is being quoted.
    """
    whole = ((locate(doc.tex, quote), quote) for quote in candidates)
    pieces = (
        (locate(doc.tex, piece), piece)
        for quote in candidates
        for piece in _fragments(quote, prefer)
    )
    for span, _ in (*whole, *pieces):
        if span is None:
            continue
        found = " ".join(doc.tex[span[0] : span[1]].split())
        return Provenance(
            section=_section_at(doc, span[0]),
            quote=found[:600],
            char_start=span[0],
            char_end=span[1],
        )
    return None


_NUMBER = re.compile(r"\d+(?:\.\d+)?")


_SPELLED = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "single": 1, "half": 0.5,
}


def _figures(text: str) -> set[float]:
    return {float(n) for n in _NUMBER.findall(re.sub(r"(?<=\d)(?:\{,\}|,)(?=\d{3})", "", text))}


def supports(quote: str, value: str) -> bool:
    """Whether a located sentence actually contains the value it is cited for.

    Finding the sentence proves the sentence is real, not that it says what
    was claimed: `heads = 16` cited to a genuine line about eight heads used
    to pass. Every number in the value has to be in the quote; a value with
    no numbers has to share its words.
    """
    said = _strip_markup(quote)[0]
    wanted = _figures(value)
    if wanted:
        # Read from the quote as written: with its spaces gone, "8 & 64" is
        # "864", and an 8 can be found inside a 128.
        return wanted <= _figures(quote) | {
            float(n) for word, n in _SPELLED.items() if re.search(rf"\b{word}\b", quote, re.I)
        }
    words = [w for w in re.findall(r"[a-z0-9]+", value.lower()) if len(w) > 2]
    if not words:
        return _strip_markup(value)[0] in said
    return sum(w in said for w in words) * 2 >= len(words)


def _setting(raw: RawSetting, doc: Document, report: Report) -> Hyperparameter:
    provenance = _cite(doc, raw.quote, prefer=raw.value)
    if provenance is None:
        report.rejected_quotes += 1
        report.demoted.append(raw.name)
        confidence = Confidence.GUESS
    elif supports(provenance.quote, raw.value):
        report.verified_quotes += 1
        confidence = Confidence.STATED
    else:
        # A real sentence that does not contain the value: at best the value
        # follows from it, and it is labelled as that and nothing more.
        report.verified_quotes += 1
        confidence = Confidence.DERIVED
    return Hyperparameter(
        name=raw.name,
        symbol=raw.symbol,
        value=raw.value,
        applies_to=raw.condition,
        confidence=confidence,
        provenance=provenance,
    )


def _plain(value: str | None) -> str:
    return _strip_markup(value or "")[0]


def _dedupe(settings: list[Hyperparameter]) -> list[Hyperparameter]:
    """One entry per fact. Neighbouring sweeps restate the same value."""
    rank = {Confidence.STATED: 0, Confidence.DERIVED: 1}
    kept: list[Hyperparameter] = []
    for hp in sorted(settings, key=lambda h: rank.get(h.confidence, 2)):
        same = next(
            (
                k
                for k in kept
                if _plain(k.value) == _plain(hp.value)
                and (
                    _canonical(k.name) == _canonical(hp.name)
                    or (k.symbol and _plain(k.symbol) == _plain(hp.symbol))
                )
                and _plain(k.applies_to) in ("", _plain(hp.applies_to))
            ),
            None,
        )
        if same is None:
            kept.append(hp)
    # Back into the order the paper gives them in.
    return sorted(
        kept, key=lambda h: h.provenance.char_start if h.provenance else 10**9
    )


def _match(name: str | None, names: list[str]) -> str | None:
    if not name:
        return None
    wanted = _canonical(name)
    for candidate in names:
        if candidate.strip().lower() == name.strip().lower():
            return candidate
    for candidate in names:
        if wanted and _canonical(candidate) == wanted:
            return candidate
    return None


# ------------------------------------------------------------- entry point ---


def read(
    doc: Document,
    *,
    config: LLMConfig | None = None,
    max_components: int = 12,
    listen: Listener | None = None,
) -> tuple[ImplementationSpec, Report]:
    """Read a paper and build its spec.

    ``listen`` is told what has been found as it is found, so a reader can be
    shown the paper filling in rather than a bar.
    """
    config = config or LLMConfig.from_env()
    report = Report()
    lock = threading.Lock()

    def tell(event: str, **payload) -> None:
        if listen:
            listen(event, payload)

    def attempt(label: str, call, *args):
        """Run one call, and turn a failure into a warning rather than an end."""
        with lock:
            report.calls += 1
        try:
            return call(*args)
        except QuotaSpent:
            # Every later call would fail too. Stopping leaves nothing stored,
            # and the answers so far are cached, so a second go is cheap.
            raise
        except LLMError as exc:
            with lock:
                report.warnings.append(f"{label}: {exc}")
            return None

    # ---- 1. map. Without it there is nothing to fill, so this one may raise.
    tell("stage", stage="map")
    report.calls += 1
    mapped = _map(doc, config, max_components)
    parts: list[MappedPart] = []
    for part in mapped.parts:
        if part.name.strip() and not _match(part.name, [p.name for p in parts]):
            parts.append(part)
    parts = parts[:max_components]
    if room := max_components - len(parts):
        more = attempt("second look", _map_more, doc, parts, config, room)
        for part in more.parts[:room] if more else []:
            if part.name.strip() and not _match(part.name, [p.name for p in parts]):
                parts.append(part)
                report.recovered.append(part.name)
    names = [p.name for p in parts]
    tell("parts", parts=[{"name": p.name, "kind": p.kind.value, "role": p.role} for p in parts])

    # ---- 2. fill
    tell("stage", stage="fill")
    stretches = _stretches(doc, report)
    with ThreadPoolExecutor(_concurrency()) as pool:

        def fill(group: list[MappedPart]) -> dict[str, PartDetail]:
            reply = attempt(
                ", ".join(p.name for p in group), _fill, group, doc, config
            )
            found = {}
            for detail in reply.items if reply else []:
                if owner := _match(detail.name, names):
                    found.setdefault(owner, detail)
            tell("filled", names=[p.name for p in group])
            return found

        def sweep(text: str):
            found = attempt("values", _sweep, text, names, doc, config)
            tell("swept", found=len(found.items) if found else 0)
            return found

        details = pool.map(fill, _groups(parts, PARTS_PER_CALL))
        sweeps = pool.map(sweep, stretches)
        summary = pool.submit(attempt, "training", _train, doc, config)
        detailed = {name: d for group in details for name, d in group.items()}
        sweeps, summary = list(sweeps), summary.result()

    owned: dict[str, list[Hyperparameter]] = {name: [] for name in names}
    for_training: list[Hyperparameter] = []
    general: list[Hyperparameter] = []
    for found in sweeps:
        for raw in found.items if found else []:
            if not raw.value.strip():
                continue
            hp = _setting(raw, doc, report)
            owner = _match(raw.part, names)
            if owner:
                owned[owner].append(hp)
            elif raw.phase in (Phase.TRAINING, Phase.DATA):
                for_training.append(hp)
            else:
                general.append(hp)

    components = []
    for part in parts:
        # No answer means no assumptions were read, not that there are none.
        detail = detailed.get(part.name) or PartDetail(assumptions=RawAssumptions())
        components.append(
            Component(
                name=part.name,
                kind=part.kind.value,
                role=part.role,
                depends_on=[
                    d
                    for d in dict.fromkeys(_match(x, names) for x in part.depends_on)
                    if d and d != part.name
                ],
                assumptions=Assumptions(**detail.assumptions.model_dump()),
                inputs=[TensorSpec(**t.model_dump()) for t in detail.inputs],
                outputs=[TensorSpec(**t.model_dump()) for t in detail.outputs],
                equations=[
                    Equation(
                        latex=e.latex,
                        description=e.description,
                        # An equation is its own best quote.
                        provenance=_cite(doc, e.latex, e.quote),
                        implements=part.name,
                    )
                    for e in detail.equations
                ],
                procedure=[
                    _step(s.text, _cite(doc, s.quote))
                    for s in detail.steps
                ],
                hyperparameters=_dedupe(owned[part.name]),
                provenance=_cite(doc, part.quote),
            )
        )

    training = None
    if summary or for_training:
        training = TrainingSpec(
            **(summary.model_dump() if summary else {}),
            hyperparameters=_dedupe(for_training),
        )
    general = _dedupe(general)

    # ---- 3. doubt
    tell("stage", stage="doubt")
    known = _known(components, training, general)
    build_text = "\n\n".join(
        f"## {m.title}\n{doc.content(m)}" for m in _method(doc)
    )[:60_000]
    run_text = _about(
        doc,
        [(
            "training experiments setup details hyperparameters optimization sampling",
            "batch learning rate data augmentation loss decay epochs steps",
        )],
        45_000,
    )
    with ThreadPoolExecutor(2) as pool:
        asked = [
            pool.submit(attempt, "gaps", _doubt, checks, known, text, doc, config)
            for checks, text in ((_BUILD, build_text), (_RUN, run_text))
        ]
        rounds = [a.result() for a in asked]
    report.gaps_read = all(r is not None for r in rounds)

    order = {Severity.BLOCKING: 0, Severity.SIGNIFICANT: 1, Severity.MINOR: 2}
    proposed = [
        RawUnknown(
            question=f.question,
            why_it_matters=f.why_it_matters,
            # With a usual choice to fall back on, code can be written. That is
            # what blocking means, so the label is not left to the model's mood.
            severity=Severity.SIGNIFICANT
            if f.severity is Severity.BLOCKING and f.usual_choice
            else f.severity,
            conventional_default=f.usual_choice,
            applies_to=f.applies_to,
            phase=phase,
        )
        for phase, r in zip(("build", "run"), rounds, strict=True)
        if r
        for f in r.items
        # Said to be settled, and the text saying so is really there.
        if locate(doc.tex, f.settled_by) is None
    ]
    proposed.sort(key=lambda u: order[u.severity])
    unknowns: list[Unknown] = []
    if proposed:
        candidates = proposed[:MAX_GAPS]
        tell("proposed", count=len(candidates))

        def challenge(group: list[RawUnknown]):
            verdicts = attempt("checking gaps", _challenge, group, doc, config)
            verdicts = verdicts or [(None, [], False)] * len(group)
            for gap, (answer, _, _) in zip(group, verdicts, strict=True):
                tell("challenged", question=gap.question, stands=answer is None)
            return verdicts

        with ThreadPoolExecutor(_concurrency()) as pool:
            verdicts = [
                v
                for group in pool.map(challenge, _groups(candidates, GAPS_PER_CALL))
                for v in group
            ]

        for raw, (answered, searched, checked) in zip(candidates, verdicts, strict=True):
            if not checked:
                # Unchecked, a gap is a guess about the paper. It is dropped
                # and counted rather than published as though it had survived.
                report.gaps_unchecked += 1
                continue
            owner = _match(raw.applies_to, names)
            if answered is None:
                unknowns.append(
                    Unknown(
                        question=raw.question,
                        why_it_matters=raw.why_it_matters,
                        severity=raw.severity,
                        conventional_default=raw.conventional_default,
                        applies_to=owner,
                        phase=raw.phase,
                        searched=searched,
                    )
                )
                continue
            # The challenge turned up something the sweep had missed. It is a
            # quoted fact about the paper, so it is kept as one.
            answer, provenance = answered
            report.refuted_gaps.append(
                f"{raw.question[:90]} - answered in {provenance.section!r}: {answer[:90]}"
            )
            hp = Hyperparameter(
                name=raw.question.rstrip("?"),
                value=answer,
                confidence=Confidence.STATED
                if supports(provenance.quote, answer)
                else Confidence.DERIVED,
                provenance=provenance,
                notes="found while checking a suspected gap",
            )
            target = next((c for c in components if c.name == owner), None)
            (target.hyperparameters if target else general).append(hp)

    return (
        ImplementationSpec(
            arxiv_id=doc.meta.arxiv_id,
            title=doc.meta.title,
            extractor=Extractor(model=config.identity, arxivbot_version=__version__),
            summary=doc.meta.abstract,
            official_repo=official_repo(doc),
            components=components,
            hyperparameters=general,
            training=training,
            unknowns=unknowns,
            gaps_checked=report.gaps_read and not report.gaps_unchecked,
        ),
        report,
    )
