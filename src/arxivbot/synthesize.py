"""Turning a selected part of a spec into code.

The division of labour here is the point. The honest parts of the output are
built from the spec by this module and cannot be argued away by a model: the
deviation banner, the values with their sections, and the list of what the
paper left open. The model is asked only to write the code beneath them, and
:mod:`arxivbot.verify` then checks what it wrote.

A model told "mention the gaps" will sometimes decide the code looks tidier
without them. A header assembled from the spec has no opinion.
"""

from __future__ import annotations

from dataclasses import dataclass

from arxivbot.deviation import Deviation, Stance
from arxivbot.llm import LLMConfig, stream
from arxivbot.select import Selection
from arxivbot.spec import (
    Component,
    Confidence,
    Hyperparameter,
    ImplementationSpec,
    Severity,
    Unknown,
)
from arxivbot.verify import VARIANT

FRAMEWORKS = {
    "pytorch": "PyTorch",
    "jax": "JAX with Flax linen",
    "numpy": "plain NumPy",
}

SYSTEM = """You implement parts of machine learning papers as working code.

You are given what a paper states about the parts requested, what it leaves
unsaid, and which of those open questions the reader has already settled.

Rules:
- Write a complete module that runs as it stands: all imports, no `pass`, no
  `...`, no NotImplementedError. Every name you use must be defined or
  imported in the file.

- Put every stated value the module uses in one config dataclass at the top,
  one field each and no field it does not use, with a trailing comment naming the section it comes from. Read
  them from the config everywhere else, so no value appears twice.

- Follow the steps and equations given, in their order. Where a line realises
  an equation, say which in a short comment.

- `# TODO(paper-silent):` is reserved for the questions listed under STILL
  OPEN. Write exactly one for each, at the line where the choice bites,
  restating the question briefly and saying what the line does for now. Use
  the usual choice given so that the code still runs. If nothing in this code
  depends on a question, leave its marker out: the header above the file lists
  every open question already. Invent no others: these
  markers are the reader's list of decisions, and one on something the paper
  does specify makes the whole list untrustworthy.

- `# CHOICE:` is reserved for the questions listed under SETTLED BY THE
  READER. Implement the choice given and write exactly one marker for each,
  at the line that carries it.

- Any other number you introduce that the paper did not give needs an
  ordinary comment saying why it is there. Prefer not introducing one.

- Cite sections by the titles given, copied exactly, never by number.

- Parts listed as NOT INCLUDED are real and were simply not requested. Never
  describe one as unspecified or missing from the paper. If the code needs
  one to run, take it as a constructor argument.

- Annotate tensor shapes through every forward pass, in the paper's own
  dimension names.

- Finish with an `if __name__ == "__main__":` block that builds the part at a
  small size, runs it once on random input and asserts the output shape.

- Plain, readable code. Output one ```python block and nothing else."""


@dataclass(frozen=True, slots=True)
class Decision:
    """An open question, and what the reader chose to do about it."""

    question: str
    choice: str
    why: str = ""


def _shape(names: list[str]) -> str:
    return " x ".join(names) if names else "?"


def _main(values: list[Hyperparameter]) -> list[Hyperparameter]:
    """Without the rows of an ablation table, which nobody asked to build."""
    return [hp for hp in values if not VARIANT.search(hp.applies_to or "")]


def _describe(component: Component) -> str:
    lines = [f"PART: {component.name}", f"  role: {component.role}"]
    if component.depends_on:
        lines.append(f"  built from: {', '.join(component.depends_on)}")
    for tensor in component.inputs:
        lines.append(f"  input  {tensor.name}: {_shape(tensor.shape)}")
    for tensor in component.outputs:
        lines.append(f"  output {tensor.name}: {_shape(tensor.shape)}")
    for index, step in enumerate(component.procedure, 1):
        lines.append(f"  step {index}: {step.text}")
    for equation in component.equations:
        lines.append(f"  equation: {equation.latex}")
        if equation.description:
            lines.append(f"    ({equation.description})")
    lines.extend(_value(hp) for hp in _main(component.hyperparameters))
    return "\n".join(lines)


def _value(hp) -> str:
    mark = "stated" if hp.confidence is Confidence.STATED else hp.confidence.value
    where = f", {hp.provenance.section.rstrip(':')}" if hp.provenance else ""
    symbol = f" ({hp.symbol})" if hp.symbol and hp.symbol != hp.name else ""
    # Carry the condition through. A default argument silently drops the "for
    # the base model" a paper attached to the number.
    scope = f" (holds for: {hp.applies_to})" if hp.applies_to else ""
    return f"  {hp.name}{symbol} = {hp.value}{scope}  [{mark}{where}]"


def _split(
    unknowns: list[Unknown], decisions: list[Decision]
) -> tuple[list[Unknown], list[tuple[Unknown, Decision]]]:
    """The gaps still open, and the ones the reader has closed."""
    made = {d.question.strip().lower(): d for d in decisions if d.choice.strip()}
    still, settled = [], []
    for unknown in unknowns:
        decision = made.get(unknown.question.strip().lower())
        if decision:
            settled.append((unknown, decision))
        else:
            still.append(unknown)
    return still, settled


def header(
    spec: ImplementationSpec,
    selection: Selection,
    deviations: list[Deviation],
    decisions: list[Decision] | None = None,
) -> str:
    """The part of the output that is derived, not generated."""
    lines: list[str] = []

    for deviation in deviations:
        if deviation.stance is Stance.DEVIATES:
            source = f" ({deviation.source})" if deviation.source else ""
            lines += [
                f"# !! DEVIATION - {deviation.axis}",
                f"#    you asked for : {deviation.requested}",
                f"#    paper states  : {deviation.paper_says}{source}",
                "#    This code implements your choice, not the paper's.",
                "#",
            ]
    for deviation in deviations:
        if deviation.stance is Stance.RESOLVES_UNKNOWN:
            lines.append(
                f"# {deviation.axis}: {deviation.requested} - your choice; "
                "the paper does not specify this."
            )

    lines += [
        f"# {spec.title}",
        f"# arXiv:{spec.arxiv_id}",
        f"# Components: {', '.join(selection.names())}",
    ]

    still, settled = _split(selection.unknowns, decisions or [])
    if settled:
        lines += ["#", "# Decided by you, where the paper is silent:"]
        lines += [f"#   {u.question}\n#       {d.choice}" for u, d in settled]
    if still:
        lines += ["#", "# Not specified by the paper, and still open:"]
        order = {Severity.BLOCKING: 0, Severity.SIGNIFICANT: 1, Severity.MINOR: 2}
        for unknown in sorted(still, key=lambda u: order[u.severity]):
            lines.append(f"#   [{unknown.severity.value}] {unknown.question}")
    return "\n".join(lines)


def prompt(
    spec: ImplementationSpec,
    selection: Selection,
    deviations: list[Deviation],
    request: str,
    *,
    decisions: list[Decision] | None = None,
    framework: str = "pytorch",
    notes: list[str] | None = None,
) -> str:
    parts = [
        f"PAPER: {spec.title} (arXiv:{spec.arxiv_id})",
        f"REQUEST: {request}",
        f"WRITE IT IN: {FRAMEWORKS.get(framework, FRAMEWORKS['pytorch'])}",
        "",
        "WHAT THE PAPER STATES:",
    ]
    parts.extend(_describe(c) for c in selection.components)
    if spec.hyperparameters:
        parts.append("WHOLE MODEL (use only what these parts need):")
        parts.extend(_value(hp) for hp in _main(spec.hyperparameters)[:30])

    running = any(c.kind in ("procedure", "schedule", "loss") for c in selection.components)
    if spec.training and running:
        parts.append(
            f"TRAINING: objective {spec.training.objective}; optimiser "
            f"{spec.training.optimizer}; schedule {spec.training.schedule}"
        )
        parts.extend(_value(hp) for hp in _main(spec.training.hyperparameters)[:30])

    # Name what was left out. Given one component of a pair the paper defines
    # together, a model with no way to know the other exists will describe the
    # hole as an ambiguity in the paper - inventing a gap where there is none.
    chosen = {c.name for c in selection.components}
    omitted = [c.name for c in spec.components if c.name not in chosen]
    if omitted:
        parts += [
            "",
            "COMPONENTS NOT INCLUDED - these exist in the paper and were simply not "
            "requested. Do not call any of them unspecified:",
        ]
        parts.extend(f"  {name}" for name in omitted)

    still, settled = _split(selection.unknowns, decisions or [])
    parts.append("")
    if still:
        parts.append(
            "STILL OPEN - WHAT THE PAPER NEVER STATES. Exactly one "
            "`# TODO(paper-silent):` for each of these that this code depends on, and none besides:"
        )
        for unknown in still:
            parts.append(f"  [{unknown.severity.value}] {unknown.question}")
            if unknown.conventional_default:
                parts.append(f"      usual choice: {unknown.conventional_default}")
    else:
        parts.append("STILL OPEN: nothing. Write no TODO(paper-silent) markers at all.")
    if settled:
        parts += ["", "SETTLED BY THE READER - exactly one `# CHOICE:` for each:"]
        for unknown, decision in settled:
            parts.append(f"  {unknown.question}")
            parts.append(f"      do this: {decision.choice}")

    conflicts = [d for d in deviations if d.stance is Stance.DEVIATES]
    if conflicts:
        parts += ["", "THE REQUEST DEPARTS FROM THE PAPER - implement the request:"]
        parts.extend(
            f"  {d.axis}: use {d.requested}; the paper uses {d.paper_says}" for d in conflicts
        )
    if notes:
        parts += ["", "ALSO REQUIRED:"]
        parts.extend(f"  - {note}" for note in notes)

    # The sections it is allowed to name. Left to itself the model writes
    # section numbers from memory of the paper's layout, and gets them wrong:
    # it put the residual formula in "Section 5.4" when the paper states it
    # under Encoder and Decoder Stacks.
    cited = [
        source.provenance
        for c in selection.components
        for source in (c, *c.hyperparameters, *c.equations, *c.procedure)
        if source.provenance
    ]
    sections = sorted({p.section.rstrip(":") for p in cited})
    if sections:
        parts += ["", "SECTIONS YOU MAY CITE, copied exactly, without numbers:"]
        parts.extend(f"  {title}" for title in sections)

    parts += ["", "Write the module now."]
    return "\n".join(parts)


@dataclass(slots=True)
class Broken:
    """A file that failed, and what it said when it did."""

    code: str
    error: str


def _repair(broken: Broken) -> str:
    """The second half of the prompt when a file came back with an error."""
    lines = broken.code.split("\n")
    # The derived header is written again above the new file.
    first = next((n for n, l in enumerate(lines) if l.strip() and not l.startswith("#")), 0)
    return (
        "\n\nTHIS MODULE WAS WRITTEN FROM THE ABOVE AND FAILS WHEN IT IS RUN:\n"
        + "\n".join(lines[first:])
        + "\n\nTHE ERROR:\n"
        + broken.error.strip()[-4000:]
        + "\n\nFind the cause, which may be earlier than the line named. Write the whole "
        "module again with it fixed. Work through the shape of every tensor up to and "
        "past that line, and in the test at the end. Change nothing else, keep every value "
        "and marker, and do not remove or weaken the test to make it pass."
    )


def generate(
    spec: ImplementationSpec,
    selection: Selection,
    deviations: list[Deviation],
    request: str,
    *,
    config: LLMConfig | None = None,
    decisions: list[Decision] | None = None,
    framework: str = "pytorch",
    notes: list[str] | None = None,
    broken: Broken | None = None,
):
    """Yield the module: the derived header first, then generated code."""
    yield header(spec, selection, deviations, decisions) + "\n\n"
    body = prompt(
        spec, selection, deviations, request,
        decisions=decisions, framework=framework, notes=notes,
    )
    if broken:
        body += _repair(broken)
    pieces = stream(body, system=SYSTEM, config=config)
    _, settled = _split(selection.unknowns, decisions or [])
    if settled or any(d.stance is Stance.RESOLVES_UNKNOWN for d in deviations):
        yield from pieces
    else:
        yield from _undecided(pieces)


def _undecided(pieces):
    """Generated text with no decision credited to a reader who made none.

    The model is told when to write CHOICE and sometimes writes it anyway.
    Whether anything was decided is known here, so it is not left to the model.
    Held back a line at a time, since a marker can arrive in two pieces.
    """
    held = ""
    for piece in pieces:
        held += piece
        done, newline, held = held.rpartition("\n")
        if newline:
            yield (done + newline).replace("# CHOICE:", "# TODO(paper-silent):")
    if held:
        yield held.replace("# CHOICE:", "# TODO(paper-silent):")
