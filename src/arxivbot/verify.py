"""What can be said about generated code without asking a model.

The spec records what a paper states. The code is written by something that
may or may not have listened. This compares the two, statically and
repeatably: does the file parse, does every name in it exist, which lines
carry a value the paper states, and which numbers are in the code with no
source at all. The last is the useful one. A constant nobody can account for
is precisely how a reimplementation goes quietly wrong.

Nothing here runs the code. It came from a model, and a check that executes
its subject is not a check anyone should be running on their own machine.
"""

from __future__ import annotations

import ast
import builtins
import re
from dataclasses import asdict, dataclass, field

from arxivbot.spec import Confidence, Hyperparameter, ImplementationSpec

GAP = "TODO(paper-silent)"
CHOICE = "CHOICE"

# Numbers every program contains and no paper needs to justify.
_ORDINARY = {0.0, 1.0, 2.0, -1.0, 0.5, 3.0, -2.0}


@dataclass(slots=True)
class Traced:
    line: int
    name: str
    value: str
    section: str
    quote: str


@dataclass(slots=True)
class Loose:
    line: int
    value: str
    text: str


@dataclass(slots=True)
class Verdict:
    parses: bool
    error: str | None = None
    error_line: int | None = None
    undefined: list[dict] = field(default_factory=list)
    traced: list[Traced] = field(default_factory=list)
    loose: list[Loose] = field(default_factory=list)
    gaps: list[int] = field(default_factory=list)
    choices: list[int] = field(default_factory=list)
    unused: list[dict] = field(default_factory=list)
    """Values the paper states for the parts asked about that the code omits."""

    def as_dict(self) -> dict:
        return asdict(self)


def strip_fences(code: str) -> str:
    """The code without the markdown the model wraps it in."""
    return "\n".join(l for l in code.split("\n") if not re.match(r"^\s*```", l))


# ---------------------------------------------------------------- numbers ---

_POWER = re.compile(
    r"(?:(\d+(?:\.\d+)?)\s*(?:\\times|\\cdot|\*|x|\u00d7)\s*)?10\s*\^\s*\{?\s*(-?\d+)\s*\}?"
)
_RAISED = re.compile(r"(?<![\w.])(\d{1,4})\s*\^\s*(?:\{\s*(\d{1,2})\s*\}|(\d{1,2}))")
_PLAIN = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?(?![\w]*\})")


def numbers(value: str) -> set[float]:
    """The numbers in a value as a paper writes it: 3e-4, 10^{-9}, 32{,}000."""
    text = value.replace("{,}", "").replace("$", "").replace("\\,", "").replace("\u2212", "-")
    found: set[float] = set()

    def power(match: re.Match[str]) -> str:
        found.add(float(match.group(1) or 1) * 10 ** int(match.group(2)))
        return " "

    def raised(match: re.Match[str]) -> str:
        found.add(float(int(match.group(1)) ** int(match.group(2) or match.group(3))))
        return " "

    text = _RAISED.sub(raised, _POWER.sub(power, text))
    for match in _PLAIN.finditer(text):
        try:
            number = float(match.group(0).replace(",", ""))
        except ValueError:
            continue
        found.add(number)
        if text[match.end() : match.end() + 2].lstrip("\\").startswith("%"):
            found.add(number / 100)
    return found


def _same(a: float, b: float) -> bool:
    return a == b or abs(a - b) <= 1e-9 * max(abs(a), abs(b))


def _literals(tree: ast.AST) -> list[tuple[int, float, str]]:
    """Each number in the code: its line, its value, and how it is written."""

    def number(node: ast.AST) -> bool:
        return isinstance(node, ast.Constant) and type(node.value) in (int, float)

    found: list[tuple[int, float, str]] = []
    parts: set[int] = set()
    for node in ast.walk(tree):  # parents come first
        if (
            isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow)
            and number(node.left) and number(node.right)
            and abs(node.left.value) <= 1e4 and 0 <= node.right.value <= 64
        ):
            parts |= {id(node.left), id(node.right)}
            value = float(node.left.value**node.right.value)
            found.append((node.lineno, value, ast.unparse(node)))
        elif number(node) and id(node) not in parts:
            found.append((node.lineno, float(node.value), repr(node.value)))
    return found


# ------------------------------------------------------------------ names ---


def _undefined(tree: ast.Module) -> list[dict]:
    """Names read but bound nowhere in the file.

    Scope is ignored on purpose: a name bound anywhere counts as bound. That
    misses some errors and invents none, and a checker that cries wolf over
    working code is one people stop reading.
    """
    bound = set(dir(builtins)) | {"__file__", "__name__", "__doc__"}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(node.name)
        elif isinstance(node, ast.arg):
            bound.add(node.arg)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if alias.name == "*":
                    return []
                bound.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            bound.add(node.id)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bound.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            bound.update(node.names)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            bound.add(node.name)
    out, seen = [], set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id not in bound and node.id not in seen:
            seen.add(node.id)
            out.append({"name": node.id, "line": node.lineno})
    return sorted(out, key=lambda row: row["line"])


# ------------------------------------------------------------------ check ---


def _wanted(spec: ImplementationSpec, names: list[str]) -> list[Hyperparameter]:
    """Values that bear on the parts the code implements."""
    chosen = {n.lower() for n in names}
    out = [
        hp
        for c in spec.components
        if not chosen or c.name.lower() in chosen
        for hp in c.hyperparameters
    ]
    return out + list(spec.hyperparameters) + (
        list(spec.training.hyperparameters) if spec.training else []
    )


_WORDS = re.compile(r"[a-z]+")


def _related(hp: Hyperparameter, text: str) -> bool:
    """Whether a line is talking about this value and not another equal one.

    Four different settings in the Transformer are 0.1. A shared number is
    not enough to say which sentence a line came from, so the line, or the
    comment on it, has to share a word or the symbol with the setting too.
    """
    low = text.lower()
    symbol = re.sub(r"[\\${}\s]|text|mathrm|mathit", "", hp.symbol or "").lower()
    if len(symbol) > 1 and symbol in low.replace(" ", ""):
        return True
    if len(symbol) == 1 and re.search(rf"(?<![a-z]){re.escape(symbol)}(?![a-z])", low):
        return True
    words = [w for w in _WORDS.findall(hp.name.lower()) if len(w) > 3]
    return any(w[:5] in low for w in words)


VARIANT = re.compile(r"\btable\b|\brow\b|variation|variant|ablat", re.I)


def _assigns(text: str, value: float) -> str | None:
    """The name a line gives this number to: `h: int = 8`, or `heads=8`."""
    for match in re.finditer(r"([A-Za-z_]\w*)\s*(?::[^=,()]+)?=\s*(-?[\d.][\d_.eE+-]*)", text):
        try:
            if _same(float(match.group(2)), value):
                return match.group(1)
        except ValueError:
            continue
    return None


def verify(code: str, spec: ImplementationSpec, names: list[str] | None = None) -> Verdict:
    """Compare a generated file with the spec it was generated from."""
    code = strip_fences(code)
    lines = code.split("\n")
    names = names or []
    marks = [i for i, line in enumerate(lines, 1) if GAP in line]
    choices = [i for i, line in enumerate(lines, 1) if re.search(rf"#\s*{CHOICE}\b", line)]

    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return Verdict(
            parses=False, error=exc.msg, error_line=exc.lineno, gaps=marks, choices=choices
        )

    stated = [
        hp
        for hp in _wanted(spec, names)
        if hp.confidence in (Confidence.STATED, Confidence.DERIVED) and hp.provenance
    ]
    # The main configuration before the rows of an ablation table, so that a
    # number found in both is credited to the sentence that matters.
    stated.sort(key=lambda hp: bool(VARIANT.search(hp.applies_to or "")))
    known = [(hp, numbers(hp.value or "")) for hp in stated]
    everything = {n for hp in spec.all_hyperparameters() for n in numbers(hp.value or "")}

    traced: dict[tuple[int, str], Traced] = {}
    loose: dict[tuple[int, str], Loose] = {}
    used: set[int] = set()

    literals = _literals(tree)
    decided = set(marks) | set(choices)
    for line, value, shown in literals:
        text = lines[line - 1] if line <= len(lines) else ""
        above = lines[line - 2] if line >= 2 and lines[line - 2].lstrip().startswith("#") else ""
        # A bare 1 is everywhere. It only means a setting when it is given to
        # something with the setting's name.
        about = f"{text} {above}"
        if value in _ORDINARY:
            about = (_assigns(text, value) or "").replace("_", " ")
        hit = next(
            (
                (at, hp)
                for at, (hp, nums) in enumerate(known)
                if any(_same(value, n) for n in nums) and _related(hp, about)
            ),
            None,
        )
        if hit:
            at, hp = hit
            used.add(at)
            traced.setdefault(
                (line, hp.name),
                Traced(line, hp.name, hp.value or "", hp.provenance.section, hp.provenance.quote),
            )
        elif (
            value not in _ORDINARY
            and not any(_same(value, n) for n in everything)
            # A number under a marked decision is accounted for: by the reader.
            and not any(line - gap in range(0, 4) for gap in decided)
        ):
            loose.setdefault((line, shown), Loose(line, shown, text.strip()[:160]))

    # Named choices - an activation, an optimiser - have no number to find.
    for at, (hp, nums) in enumerate(known):
        word = re.sub(r"[^a-z0-9]", "", (hp.value or "").lower())
        if nums or len(word) < 3 or len(word) > 24:
            continue
        for line, text in enumerate(lines, 1):
            if not text.lstrip().startswith("#") and word in re.sub(r"[^a-z0-9]", "", text.lower()):
                used.add(at)
                traced.setdefault(
                    (line, hp.name),
                    Traced(line, hp.name, hp.value or "", hp.provenance.section, hp.provenance.quote),
                )
                break

    chosen = {n.lower() for n in names}
    own = {id(h) for c in spec.components if c.name.lower() in chosen for h in c.hyperparameters}
    unused = [
        {"name": hp.name, "value": hp.value, "section": hp.provenance.section,
         "applies_to": hp.applies_to}
        for at, (hp, nums) in enumerate(known)
        # `N = 6` read from the paper and left out of the code is worth a line;
        # a value that is only 0 or 1 is not something that can be looked for.
        if id(hp) in own and at not in used and nums and not nums <= _ORDINARY
        and not VARIANT.search(hp.applies_to or "")
        and not any(t.value == hp.value and t.name == hp.name for t in traced.values())
    ]

    return Verdict(
        parses=True,
        undefined=_undefined(tree),
        traced=sorted(traced.values(), key=lambda t: t.line),
        loose=sorted(loose.values(), key=lambda t: t.line),
        gaps=marks,
        choices=choices,
        unused=unused,
    )
