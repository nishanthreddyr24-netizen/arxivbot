"""Does a spec contain what anyone who has read the paper knows is in it?

`gold.json` lists, for six papers, the parts and the values a person
reimplementing them could not do without. This checks a set of specs against
that list. It is a floor and not a benchmark: six well-known papers, chosen by
hand, matched by pattern. Its use is comparison - the same list, before and
after a change to the pipeline.

    python eval/recall.py               # read the six papers now, in parallel
    python eval/recall.py path/to/dir   # score specs already on disk
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

GOLD = json.loads((ROOT / "eval" / "gold.json").read_text(encoding="utf-8"))


def score(spec: dict, gold: dict) -> dict:
    parts = [f"{c['name']} {c['role']}" for c in spec["components"]]
    values = []
    pools = [spec.get("hyperparameters") or []]
    pools += [c.get("hyperparameters") or [] for c in spec["components"]]
    pools.append((spec.get("training") or {}).get("hyperparameters") or [])
    for hp in (h for pool in pools for h in pool):
        # Only what the paper was shown to say. A guess that happens to be
        # right is not a thing the tool can claim credit for.
        if hp["confidence"] in ("stated", "derived"):
            values.append((f"{hp['name']}", hp.get("symbol") or "", str(hp.get("value"))))

    def value_found(name: str, value: str) -> bool:
        return any(
            (re.search(name, n, re.I) or re.search(name, s, re.I))
            and re.search(value, v.replace("$", "").replace("{,}", "").replace(",", ""))
            for n, s, v in values
        )

    names = [c["name"] for c in spec["components"]]
    missing_parts = [p for p in gold["parts"] if not any(re.search(p, n, re.I) for n in names)]
    missing_values = [v for v in gold["values"] if not value_found(*v)]
    return {
        "parts": (len(gold["parts"]) - len(missing_parts), len(gold["parts"])),
        "values": (len(gold["values"]) - len(missing_values), len(gold["values"])),
        "missing": missing_parts + [f"{n} = {v}" for n, v in missing_values],
        "names": names,
        "stated": len(values),
        "gaps": len(spec["unknowns"]),
        "described": len(parts),
    }


def fresh(arxiv_id: str) -> dict:
    from arxivbot.ingest import build_document, load
    from arxivbot.llm import LLMConfig
    from arxivbot.pipeline import read

    began = time.time()
    spec, report = read(build_document(*load(arxiv_id)), config=LLMConfig.from_env())
    out = json.loads(spec.to_json())
    out["_run"] = {
        "seconds": round(time.time() - began, 1),
        "calls": report.calls,
        "quotes": report.quote_accuracy,
        "refuted": report.refuted_gaps,
        "warnings": report.warnings,
    }
    return out


DEADLINE = 55.0
"""Seconds. Finished calls are cached, so a second run carries on from here."""


def show(arxiv_id: str, spec: dict, totals: list[int]) -> None:
    row = score(spec, GOLD[arxiv_id])
    for at, n in enumerate((*row["parts"], *row["values"])):
        totals[at] += n
    lines = [
        f"\n{arxiv_id}  parts {row['parts'][0]}/{row['parts'][1]}  values "
        f"{row['values'][0]}/{row['values'][1]}  sourced values {row['stated']}  gaps {row['gaps']}",
        "    " + ", ".join(row["names"]),
    ]
    if row["missing"]:
        lines.append("    missing: " + " | ".join(row["missing"]))
    if run := spec.get("_run"):
        quotes = f"{run['quotes']:.0%}" if run["quotes"] is not None else "-"
        lines.append(
            f"    {run['seconds']}s, {run['calls']} calls, quotes located {quotes}, "
            f"{len(run['refuted'])} gaps withdrawn after checking"
        )
        lines += [f"    ? [{g['severity'][:4]}] {g['question'][:130]}" for g in spec["unknowns"]]
        lines += [f"    warning: {note[:160]}" for note in run["warnings"]]
    print("\n".join(lines), flush=True)


def main() -> None:
    totals = [0, 0, 0, 0]
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if folder and folder.is_dir():
        for arxiv_id in GOLD:
            if hits := sorted(folder.glob(f"{arxiv_id}*.json")):
                show(arxiv_id, json.loads(hits[-1].read_text(encoding="utf-8")), totals)
        late = []
    else:
        wanted = sys.argv[1:] or list(GOLD)
        pool = ThreadPoolExecutor(3)
        running = {pool.submit(fresh, i): i for i in wanted}
        try:
            for done in as_completed(running, timeout=DEADLINE):
                arxiv_id = running.pop(done)
                if exc := done.exception():
                    print(f"\n{arxiv_id}  FAILED: {exc}", flush=True)
                else:
                    show(arxiv_id, done.result(), totals)
        except TimeoutError:
            pass
        late = list(running.values())

    print(f"\nTOTAL parts {totals[0]}/{totals[1]}  values {totals[2]}/{totals[3]}")
    if late:
        print(f"NOT SCORED, still running at {DEADLINE:.0f}s: {', '.join(late)} - run again")
    sys.stdout.flush()
    os._exit(0)  # do not wait on calls nobody will read


if __name__ == "__main__":
    main()
