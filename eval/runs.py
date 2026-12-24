"""Does the generated code run?

    python eval/runs.py

Writes a set of parts fixed in advance, runs each file's own shape test, and
gives any that fail one attempt at repair from the error, as a reader would by
pasting it into the site. Needs PyTorch, and specs for the papers below.

This executes code a model wrote. A file is only run if it imports nothing
beyond the libraries in ALLOWED and calls none of the functions in REFUSED.
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from arxivbot import store  # noqa: E402
from arxivbot.llm import LLMConfig, LLMError  # noqa: E402
from arxivbot.select import pick  # noqa: E402
from arxivbot.synthesize import Broken, generate  # noqa: E402
from arxivbot.verify import strip_fences  # noqa: E402

OUT = ROOT / "eval" / "runs.json"
# The first few parts of each paper, in the order the reading lists them.
PAPERS = {
    "1706.03762": 4, "1512.03385": 3, "2010.11929": 3, "2104.09864": 1,
    "2106.09685": 1, "2310.06825": 3, "2112.10752": 2, "2006.11239": 2,
}
BUILDS = ("module", "layer", "block", "architecture", "operation")
ALLOWED = {
    "torch", "math", "dataclasses", "typing", "numpy", "__future__",
    "functools", "collections", "itertools", "einops",
}
REFUSED = {"open", "exec", "eval", "compile", "__import__"}


def write(spec, part: str, config: LLMConfig, broken: Broken | None = None) -> str:
    chosen = pick(spec, [part])
    return strip_fences("".join(generate(spec, chosen, [], part, config=config, broken=broken)))


def run(code: str) -> str | None:
    """None if it ran, otherwise what went wrong."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return f"SyntaxError: {exc}"
    imported = {
        name.split(".")[0]
        for node in ast.walk(tree)
        for name in (
            [a.name for a in node.names] if isinstance(node, ast.Import)
            else [node.module or ""] if isinstance(node, ast.ImportFrom)
            else []
        )
    }
    called = {
        n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
    }
    if unsafe := (imported - ALLOWED) | (called & REFUSED):
        return f"not run: uses {', '.join(sorted(unsafe))}"
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "module.py"
        path.write_text(code, encoding="utf-8")
        try:
            done = subprocess.run(
                [sys.executable, "-I", "-B", str(path)],
                capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace",
            )
        except subprocess.TimeoutExpired:
            return "TimeoutError: still running after 60 seconds"
    return None if done.returncode == 0 else done.stderr


def attempt(job) -> dict:
    spec, part, config = job
    row = {"paper": spec.arxiv_id, "part": part, "first": False, "repaired": False, "error": ""}
    code = write(spec, part, config)
    failure = run(code)
    if failure is None:
        return row | {"first": True}
    row["error"] = failure.strip().splitlines()[-1][:200]
    row["repaired"] = run(write(spec, part, config, Broken(code, failure))) is None
    return row


def main() -> None:
    config = LLMConfig.from_env()
    jobs = []
    for ident, count in PAPERS.items():
        hit = store.get_local(ident)
        if hit is None:
            raise SystemExit(f"{ident} has not been read: arxivbot spec {ident}")
        parts = [c for c in hit.spec.components if c.kind in BUILDS] or hit.spec.components
        jobs += [(hit.spec, c.name, config) for c in parts[:count]]
    # Three at a time: each one loads PyTorch.
    with ThreadPoolExecutor(3) as pool:
        try:
            rows = list(pool.map(attempt, jobs))
        except LLMError as exc:
            raise SystemExit(str(exc)) from exc
    for row in rows:
        state = "runs" if row["first"] else "runs after one repair" if row["repaired"] else "fails"
        print(f"{row['paper']:14}{row['part'][:38]:40}{state}  {row['error'][:80]}")
    first = sum(r["first"] for r in rows)
    after = first + sum(r["repaired"] for r in rows)
    print(f"\n{first} of {len(rows)} ran as written, {after} after one repair")
    OUT.write_text(
        json.dumps({"model": config.identity, "total": len(rows), "first": first,
                    "repaired": after, "rows": rows}, indent=1) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
