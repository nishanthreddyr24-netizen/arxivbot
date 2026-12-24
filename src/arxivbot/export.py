"""A paper's spec, the reader's decisions and the code, as one project.

Everything here except the code itself is written from the spec, so the
config's comments and the decision log cannot disagree with what was read.
"""

from __future__ import annotations

import io
import json
import re
import zipfile

from arxivbot.spec import Confidence, Hyperparameter, ImplementationSpec
from arxivbot.synthesize import Decision
from arxivbot.verify import VARIANT, numbers, strip_fences


def slug(text: str, fallback: str = "paper") -> str:
    words = re.findall(r"[a-z0-9]+", text.lower())
    out = "_".join(words)[:48].strip("_")
    return out if out and not out[0].isdigit() else f"{fallback}_{out}".strip("_")


def _scalar(value: str | None) -> str:
    """A value for YAML: a number when it is plainly one, a string otherwise."""
    if value is None:
        return "null"
    found = numbers(value)
    bare = re.sub(r"[\s$]", "", value.replace("{,}", ""))
    if len(found) == 1 and re.fullmatch(r"[-\d.,eE^{}\\timescdot*x\u00d7]+", bare):
        number = next(iter(found))
        return str(int(number)) if number == int(number) and abs(number) < 1e15 else repr(number)
    return json.dumps(value, ensure_ascii=False)


def _block(title: str, values: list[Hyperparameter]) -> list[str]:
    main = [hp for hp in values if not VARIANT.search(hp.applies_to or "")]
    rest = [hp for hp in values if VARIANT.search(hp.applies_to or "")]
    # Ablation rows are kept apart: beside the real setting they read as it.
    return _entries(title, main) + _entries(f"{title} variants", rest)


def _entries(title: str, values: list[Hyperparameter]) -> list[str]:
    lines, seen = [], {}
    for hp in values:
        key = slug(hp.name, "value")
        seen[key] = seen.get(key, 0) + 1
        if seen[key] > 1:
            key = f"{key}_{seen[key]}"
        note = {
            Confidence.STATED: "stated",
            Confidence.DERIVED: "follows from the text",
        }.get(hp.confidence, "NOT VERIFIED against the paper")
        where = f", {hp.provenance.section}" if hp.provenance else ""
        scope = f"; for {hp.applies_to}" if hp.applies_to else ""
        lines.append(f"  {key}: {_scalar(hp.value)}  # {note}{where}{scope}")
    return [f"{slug(title, 'part')}:", *lines, ""] if lines else []


def config_yaml(spec: ImplementationSpec) -> str:
    lines = [
        f"# {spec.title}",
        f"# arXiv:{spec.arxiv_id}",
        "# Every value names the section it was read from.",
        "",
    ]
    for component in spec.components:
        lines += _block(component.name, component.hyperparameters)
    lines += _block("model", spec.hyperparameters)
    if spec.training:
        lines += _block("training", spec.training.hyperparameters)
    return "\n".join(lines)


def decisions_md(spec: ImplementationSpec, decisions: list[Decision]) -> str:
    made = {d.question.strip().lower(): d for d in decisions if d.choice.strip()}
    lines = [
        f"# Decisions: {spec.title}",
        "",
        f"What arXiv:{spec.arxiv_id} does not specify, and what was done about it. "
        "Report these alongside any result: two faithful implementations that "
        "differ here are both following the paper.",
        "",
    ]
    for unknown in spec.unknowns:
        decision = made.get(unknown.question.strip().lower())
        lines += [f"## {unknown.question}", "", f"- **Status:** {'decided' if decision else 'open'}"]
        if decision:
            lines.append(f"- **Choice:** {decision.choice}")
            if decision.why:
                lines.append(f"- **Reason:** {decision.why}")
        elif unknown.conventional_default:
            lines.append(f"- **Usual choice:** {unknown.conventional_default}")
        lines.append(f"- **Severity:** {unknown.severity.value}")
        lines.append(f"- **Why it matters:** {unknown.why_it_matters}")
        if unknown.searched:
            lines.append(f"- **Sections searched:** {', '.join(unknown.searched)}")
        lines.append("")
    if not spec.unknowns:
        lines.append("No open questions were recorded.")
    return "\n".join(lines)


def _readme(spec: ImplementationSpec, files: dict[str, str]) -> str:
    listed = "\n".join(f"- `{name}`" for name in files) or "- no code was generated yet"
    return f"""# {spec.title}

An implementation started from [arXiv:{spec.arxiv_id}](https://arxiv.org/abs/{spec.arxiv_id}).

{listed}
- `config.yaml` holds every value read from the paper, with its section
- `DECISIONS.md` lists what the paper leaves open and what was chosen
- `spec.json` is the full record, with the sentence behind each claim

The code was written by a model from the spec and checked statically, not run.
Each file ends in a shape check; running it is the first thing to do:

    python {next(iter(files), 'model.py')}

Lines marked `TODO(paper-silent)` stand in for something the paper does not
say. Lines marked `CHOICE` carry a decision recorded in `DECISIONS.md`.
"""


def bundle(
    spec: ImplementationSpec, files: dict[str, str], decisions: list[Decision]
) -> tuple[str, bytes]:
    """The project as a zip. Returns its name and its bytes."""
    root = slug(spec.title)
    named: dict[str, str] = {}
    for name, code in files.items():
        stem = slug(re.sub(r"\.py$", "", name), "part")
        unique, n = stem, 2
        while f"{unique}.py" in named:
            unique, n = f"{stem}_{n}", n + 1
        named[f"{unique}.py"] = strip_fences(code).strip() + "\n"

    contents = {
        "README.md": _readme(spec, named),
        "DECISIONS.md": decisions_md(spec, decisions),
        "config.yaml": config_yaml(spec),
        "spec.json": spec.to_json(),
        **named,
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in contents.items():
            archive.writestr(f"{root}/{name}", text)
    return f"{root}.zip", out.getvalue()
