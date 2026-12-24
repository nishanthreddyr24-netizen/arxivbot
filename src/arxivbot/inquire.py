"""Questions about a paper, and questions about code that claims to follow it.

Both are answered the way the spec is built. The model is shown passages and
asked something narrow, it has to copy the text it is relying on, and this
module looks for that text. An answer with nothing behind it is not shown as
an answer.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from enum import Enum

from pydantic import BaseModel, Field

from arxivbot.extract import _gap_terms, _passages
from arxivbot.ingest.latex import Document
from arxivbot.llm import LLMConfig, LLMError, QuotaSpent, complete_json
from arxivbot.pipeline import SYSTEM, _about, _cite, _concurrency, _groups, _whole
from arxivbot.select import pick
from arxivbot.spec import Confidence, ImplementationSpec, Provenance
from arxivbot.verify import VARIANT

# ---------------------------------------------------------------- the paper ---


class Point(BaseModel):
    text: str = Field(description="One statement, in plain words, one or two sentences")
    quote: str | None = Field(
        default=None, description="The verbatim text from the paper it rests on"
    )


class Reply(BaseModel):
    stated: bool = Field(description="False if the paper does not answer the question")
    points: list[Point] = Field(default_factory=list)
    silent_on: str | None = Field(
        default=None,
        description="What part of the question the paper leaves unanswered, if any",
    )
    usual_choice: str | None = Field(
        default=None,
        description="Only when the paper is silent: what implementations usually do",
    )


def ask(
    doc: Document,
    question: str,
    *,
    history: list[dict] | None = None,
    config: LLMConfig | None = None,
) -> dict:
    """Answer from the paper, one checked statement at a time."""
    config = config or LLMConfig.from_env()
    # The whole paper when it fits, which for most it does. Retrieval only has
    # to earn its place on the long ones.
    text = _whole(doc, 60_000)
    if len(doc.tex) > 70_000:
        near = _passages(doc, _gap_terms(question, None))
        text = (
            "\n\n".join(f"## {title}\n{body}" for title, body in near)
            + "\n\n"
            + _about(doc, [(question, "")], 45_000)
        )
    earlier = "".join(
        f"Q: {turn.get('question', '')}\nA: {turn.get('answer', '')}\n"
        for turn in (history or [])[-3:]
    )
    prompt = (
        f"Paper: {doc.meta.title}\n\n"
        "Answer the question from this paper only, for someone implementing "
        "it. Make at most four points, most direct first, each resting on "
        "text you copy verbatim. The quote is checked against the source and "
        "a point whose quote is not there is thrown away.\n"
        "If the paper does not answer it, set stated to false, give no "
        "points, and say in silent_on exactly what is missing. Never answer "
        "from general knowledge as though the paper had said it.\n\n"
        + (f"Earlier in this conversation:\n{earlier}\n" if earlier else "")
        + f"Question: {question}\n\n{text}"
    )
    reply = complete_json(prompt, Reply, system=SYSTEM, config=config)

    points, dropped = [], 0
    for point in reply.points:
        source = _cite(doc, point.quote)
        if source is None:
            dropped += 1
            continue
        points.append({"text": point.text, "provenance": source.model_dump()})
    stated = reply.stated and bool(points)
    return {
        "question": question,
        "stated": stated,
        "points": points,
        "silent_on": reply.silent_on
        or (None if stated else "Nothing in the paper could be found that answers this."),
        "usual_choice": None if stated else reply.usual_choice,
        "dropped": dropped,
    }


# ----------------------------------------------------------------- the code ---


class Standing(str, Enum):
    MATCHES = "matches"
    CONTRADICTS = "contradicts"
    ABSENT = "absent"


class RawFinding(BaseModel):
    number: int = Field(description="The number of the statement being checked")
    lacking: str | None = Field(
        default=None,
        description="Take the statement one operation at a time: every "
        "multiplication, division, scaling, normalisation, activation and "
        "constant. Name any that the code computing this does not perform. "
        "Null when all of them are there",
    )
    verdict: Standing = Field(
        description="matches: the code does what the paper says. contradicts: "
        "the code does something else. absent: this code does not deal with it"
    )
    code: str | None = Field(
        default=None,
        description="The one line of the code that decides it, copied exactly",
    )
    note: str = Field(description="What the code does, in one short sentence")


class RawFindings(BaseModel):
    items: list[RawFinding] = Field(default_factory=list)


class RawGapFinding(BaseModel):
    number: int
    decided: bool = Field(description="Whether this code makes a choice here")
    code: str | None = Field(default=None, description="The line that makes it, copied exactly")
    choice: str | None = Field(default=None, description="What it chose, in a few words")


class RawGapFindings(BaseModel):
    items: list[RawGapFinding] = Field(default_factory=list)


MAX_CODE = 60_000


def _statements(spec: ImplementationSpec) -> list[dict]:
    """Everything the paper was shown to say that code could get wrong."""
    out = []

    def add(owner: str, text: str, provenance: Provenance | None, kind: str) -> None:
        if provenance is not None:
            out.append(
                {"part": owner, "claim": text, "kind": kind,
                 "provenance": provenance.model_dump()}
            )

    for component in spec.components:
        for hp in component.hyperparameters:
            if hp.confidence in (Confidence.STATED, Confidence.DERIVED):
                scope = f" (for {hp.applies_to})" if hp.applies_to else ""
                add(component.name, f"{hp.name} = {hp.value}{scope}", hp.provenance, "value")
        for equation in component.equations:
            add(component.name, f"{equation.description}: {equation.latex}",
                equation.provenance, "equation")
        for step in component.procedure:
            add(component.name, step.text, step.provenance, "step")
    general = [("Whole model", h) for h in spec.hyperparameters]
    if spec.training:
        general += [("Training", h) for h in spec.training.hyperparameters]
    for owner, hp in general:
        if hp.confidence in (Confidence.STATED, Confidence.DERIVED):
            scope = f" (for {hp.applies_to})" if hp.applies_to else ""
            add(owner, f"{hp.name} = {hp.value}{scope}", hp.provenance, "value")
    return out


def _find_line(code: str, wanted: str | None) -> tuple[int, str] | None:
    """The line a finding points at, or None if the code contains no such line."""
    if not wanted:
        return None
    first = next((l for l in wanted.strip().split("\n") if l.strip()), "")
    target = re.sub(r"\s+", "", re.sub(r"^\s*\d+\s*[|:]\s*", "", first))
    if len(target) < 4:
        return None
    for number, line in enumerate(code.split("\n"), 1):
        if target in re.sub(r"\s+", "", line):
            return number, line.strip()
    return None


def audit(
    spec: ImplementationSpec,
    code: str,
    *,
    parts: list[str] | None = None,
    config: LLMConfig | None = None,
) -> dict:
    """Hold existing code against what the paper states.

    A verdict of matches or contradicts has to point at a line, and the line
    has to be in the code. One that points at nothing is reported as absent,
    because "your code is wrong" with no line attached is not a finding.
    """
    config = config or LLMConfig.from_env()
    code = code[:MAX_CODE]
    # A part is only as right as what it is built from: multi-head attention
    # with an unscaled dot product inside it is wrong, not half right.
    chosen = pick(spec, parts) if parts else None
    wanted = {c.name.lower() for c in chosen.components} if chosen else set()
    statements = [
        s
        for s in _statements(spec)
        # Rows of an ablation table describe models this code is not.
        if not (s["kind"] == "value" and VARIANT.search(s["claim"]))
        and (not wanted or s["part"].lower() in wanted)
    ][:72]
    numbered = "\n".join(f"{i:4d} | {l}" for i, l in enumerate(code.split("\n"), 1))

    def check(group: list[dict]) -> list[dict]:
        listed = "\n".join(
            f"{n}. [{s['part']}] {s['claim']}\n   paper: \"{s['provenance']['quote'][:260]}\""
            for n, s in enumerate(group, 1)
        )
        prompt = (
            f"Paper: {spec.title}\n\n"
            "Below are statements this paper makes and a piece of code meant "
            "to implement some of it. Judge every statement against the code, "
            "one entry each.\n"
            "- Comments and docstrings are not evidence. Only what executes "
            "counts, and a comment often describes what the code fails to do.\n"
            "- For an equation or a step, trace the executed expression and "
            "account for every operation before giving a verdict. If the code "
            "computes this and leaves one out, that contradicts the paper: "
            "copy the line where it should have been.\n"
            "- A configurable default counts as the value the code uses.\n"
            "- A mathematically equivalent form matches.\n"
            "- A statement about a different model size, dataset or part than "
            "the code implements is absent, not contradicted.\n"
            "- contradicts is a serious claim. Use it only when a line of the "
            "code plainly does something else, and copy that line.\n\n"
            f"Statements:\n{listed}\n\nCode:\n{numbered}"
        )
        try:
            found = complete_json(prompt, RawFindings, system=SYSTEM, config=config)
        except QuotaSpent:
            raise
        except LLMError as exc:
            return [{**s, "verdict": "unchecked", "note": str(exc)[:160]} for s in group]
        by_number = {f.number: f for f in found.items}
        rows = []
        for n, statement in enumerate(group, 1):
            finding = by_number.get(n)
            if finding is None:
                rows.append({**statement, "verdict": "unchecked", "note": "no answer came back"})
                continue
            at = _find_line(code, finding.code)
            verdict = finding.verdict.value
            lacking = (finding.lacking or "").strip()
            if lacking.lower().rstrip(".") in ("null", "none", "n/a", "nothing"):
                lacking = ""
            if verdict == "matches" and lacking and statement["kind"] != "value":
                verdict = "contradicts"
            if verdict != "absent" and at is None:
                verdict = "absent"
            rows.append(
                {**statement, "verdict": verdict, "note": finding.note,
                 "lacking": lacking or None,
                 "line": at[0] if at else None, "code": at[1] if at else None}
            )
        return rows

    def silent() -> list[dict]:
        gaps = spec.unknowns
        if not gaps:
            return []
        listed = "\n".join(f"{n}. {g.question}" for n, g in enumerate(gaps, 1))
        prompt = (
            f"Paper: {spec.title}\n\n"
            "The paper leaves these questions open. For each, does this code "
            "make a choice, and on which line? A library default left in "
            "place is a choice: point at the call.\n\n"
            f"{listed}\n\nCode:\n{numbered}"
        )
        try:
            found = complete_json(prompt, RawGapFindings, system=SYSTEM, config=config)
        except LLMError:
            return []
        out = []
        for finding in found.items:
            at = _find_line(code, finding.code)
            if finding.decided and at and 0 < finding.number <= len(gaps):
                out.append(
                    {"question": gaps[finding.number - 1].question,
                     "choice": finding.choice, "line": at[0], "code": at[1]}
                )
        return out

    with ThreadPoolExecutor(_concurrency()) as pool:
        choices = pool.submit(silent)
        findings = [r for rows in pool.map(check, _groups(statements, 18)) for r in rows]
        decided = choices.result()

    order = {"contradicts": 0, "matches": 1, "absent": 2, "unchecked": 3}
    findings.sort(key=lambda f: order[f["verdict"]])
    return {
        "findings": findings,
        "silent": decided,
        "counts": {k: sum(f["verdict"] == k for f in findings) for k in order},
    }
