"""Warm the caches a read-only deployment will serve from.

A demo in ARXIVBOT_DEMO mode answers only from the spec store and the model
cache, so whatever is not seeded here does not exist to a visitor. Run this
once, with a working key and no demo flag, before deploying.

    python eval/seed_demo.py           # every paper below
    python eval/seed_demo.py 1706.03762

It is resumable and cheap to repeat: a part already in the cache costs
nothing, so a run interrupted by a quota limit can simply be run again.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from arxivbot import store  # noqa: E402
from arxivbot.llm import LLMConfig, LLMError  # noqa: E402
from arxivbot.select import pick  # noqa: E402
from arxivbot.synthesize import generate  # noqa: E402

# Papers a visitor is likely to know. Every part of each is written once, on its
# own, because one ticked part is the request the site makes most.
DEMO = ("1706.03762", "1512.03385", "2010.11929", "2106.09685")


def warm(spec, part: str, config: LLMConfig) -> str:
    """Ask exactly what the site asks, or the cache is warm for nobody.

    Mirrors `write_code` in api/index.py: same selection, same request text.
    """
    try:
        produced = "".join(generate(spec, pick(spec, [part]), [], part, config=config))
    except LLMError as exc:
        return f"failed: {str(exc)[:70]}"
    return f"{len(produced)} chars"


def main() -> None:
    config = LLMConfig.from_env()
    config.timeout = 300
    if not config.api_key:
        raise SystemExit("no API key: set GEMINI_API_KEY in .env")

    for arxiv_id in sys.argv[1:] or DEMO:
        hit = store.get(arxiv_id)
        if hit is None:
            print(f"{arxiv_id}: not read yet - run: arxivbot spec {arxiv_id}")
            continue
        print(arxiv_id, hit.spec.title, flush=True)
        for component in hit.spec.components:
            print(f"  {component.name:36} {warm(hit.spec, component.name, config)}", flush=True)


if __name__ == "__main__":
    main()
