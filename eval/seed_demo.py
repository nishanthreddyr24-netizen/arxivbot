"""Pack the papers a new deployment starts out with, into `seed/`.

A serverless host begins with an empty disk. What is in `seed/` ships with the
code, so the site opens with papers in it, and with ARXIVBOT_DEMO set (or no
key) that is all it will ever answer from.

    python eval/seed_demo.py           # every paper in eval/results.json
    python eval/seed_demo.py --warm-all   # and the code and answers for each
    python eval/seed_demo.py --no-model   # readings only, no model calls

The readings themselves cost nothing to pack. For the few papers in WARM, the
code for each part and the questions the page suggests are asked for as well,
which takes a key. It is cheap to repeat: whatever is already in the cache is
not asked for twice, so a run cut short by a quota can simply be run again.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from arxivbot import storage, store  # noqa: E402
from arxivbot.ingest import build_document, load  # noqa: E402
from arxivbot.inquire import ask, audit  # noqa: E402
from arxivbot.llm import LLMConfig, LLMError, QuotaSpent  # noqa: E402
from arxivbot.select import pick  # noqa: E402
from arxivbot.synthesize import generate  # noqa: E402

SEED = ROOT / "seed"

# Papers a visitor is likely to know. Every part of each is written once, on its
# own, because one ticked part is the request the site makes most.
WARM = ("1706.03762", "1512.03385", "2010.11929", "2106.09685")

# The ones the Ask panel offers, word for word.
QUESTIONS = (
    "What do I need to reproduce the main result?",
    "What data was it trained on, and how was it prepared?",
    "Which choices did the ablations show to matter?",
)


class Watched(storage.Store):
    """Remembers which model replies were used, so those can be packed."""

    def __init__(self, inner: storage.Store) -> None:
        self.inner = inner
        self.used: set[str] = set()

    def get(self, bucket: str, key: str) -> bytes | None:
        found = self.inner.get(bucket, key)
        if bucket == storage.LLM and found is not None:
            self.used.add(key)
        return found

    def put(self, bucket: str, key: str, value: bytes) -> None:
        self.inner.put(bucket, key, value)
        if bucket == storage.LLM:
            self.used.add(key)

    def keys(self, bucket: str) -> list[str]:
        return self.inner.keys(bucket)

    def delete(self, bucket: str, key: str) -> None:
        self.inner.delete(bucket, key)


def warm(spec, part: str, config: LLMConfig) -> str:
    """Ask exactly what the site asks, or the cache is warm for nobody.

    Mirrors `write_code` in api/index.py: same selection, same request text.
    """
    try:
        produced = "".join(generate(spec, pick(spec, [part]), [], part, config=config))
    except QuotaSpent:
        raise
    except LLMError as exc:
        return f"failed: {str(exc)[:70]}"
    return f"{len(produced)} chars"


def warm_all(arxiv_id: str, config: LLMConfig) -> None:
    hit = store.get_local(arxiv_id)
    if hit is None:
        print(f"{arxiv_id}: not read yet - run: arxivbot spec {arxiv_id}")
        return
    print(arxiv_id, hit.spec.title, flush=True)
    for component in hit.spec.components:
        print(f"  {component.name:36} {warm(hit.spec, component.name, config)}", flush=True)
    doc = build_document(*load(hit.spec.arxiv_id))
    for question in QUESTIONS:
        try:
            found = f"{len(ask(doc, question, history=[], config=config)['points'])} points"
        except QuotaSpent:
            raise
        except LLMError as exc:
            found = f"failed: {str(exc)[:70]}"
        print(f"  {question[:36]:36} {found}", flush=True)
    # The file the Audit tab offers to try, kept where the page reads it from.
    example = json.loads((ROOT / "site" / "lib" / "example.json").read_text(encoding="utf-8"))
    if example["paper"] == arxiv_id:
        counts = audit(hit.spec, example["code"], parts=[], config=config)["counts"]
        print(f"  {'the example audit':36} {counts}", flush=True)


def pack(papers: list[str], replies: set[str]) -> None:
    """Rewrite `seed/` to hold exactly this."""
    for bucket in (storage.SPEC, storage.META, storage.LLM):
        shutil.rmtree(SEED / bucket, ignore_errors=True)
        (SEED / bucket).mkdir(parents=True)

    def ship(bucket: str, key: str) -> None:
        if (value := storage.store().get(bucket, key)) is not None:
            (SEED / bucket / key).write_bytes(value)

    for arxiv_id in papers:
        if (hit := store.get_local(arxiv_id)) is None:
            print(f"{arxiv_id}: no reading, left out")
            continue
        ship(storage.SPEC, f"{hit.spec.arxiv_id}.json".replace("/", "_"))
        ship(storage.META, hit.spec.arxiv_id.replace("/", "_"))
    for key in replies:
        ship(storage.LLM, key)
    files = [f for f in SEED.rglob("*") if f.is_file()]
    print(f"seed/: {len(files)} files, {sum(f.stat().st_size for f in files) / 1e6:.1f} MB")


def main() -> None:
    watched = Watched(storage.store())
    storage.use(watched)
    results = json.loads((ROOT / "eval" / "results.json").read_text(encoding="utf-8"))
    papers = list(results["breadth"])
    if "--no-model" not in sys.argv:
        config = LLMConfig.from_env()
        if not config.api_key:
            raise SystemExit("no API key: set GEMINI_API_KEY in .env, or pass --no-model")
        try:
            # The best known first, in case the quota runs out.
            rest = [p for p in papers if p not in WARM] if "--warm-all" in sys.argv else []
            for arxiv_id in (*WARM, *rest):
                warm_all(arxiv_id, config)
        except QuotaSpent as exc:
            print(f"stopped: {exc}\npacking what there is; run it again later for the rest")
    pack(papers, watched.used)


if __name__ == "__main__":
    main()
