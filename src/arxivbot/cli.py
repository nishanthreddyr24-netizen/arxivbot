"""Command line entry point.

Right now this exposes the ingestion layer only - enough to confirm that a
paper comes back structurally intact before any model is involved.
"""

from __future__ import annotations

import argparse
import json
import sys

from arxivbot.ingest import build_document, load
from arxivbot.ingest.fetch import FetchError
from arxivbot.ingest.latex import ALGORITHM_ENVS, TABLE_ENVS, UnpackError


def _inspect(args: argparse.Namespace) -> int:
    try:
        meta, raw = load(args.arxiv_id, refresh=args.refresh)
        doc = build_document(meta, raw)
    except (FetchError, UnpackError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(f"{meta.title}")
    print(f"  {', '.join(meta.authors[:4])}{' et al.' if len(meta.authors) > 4 else ''}")
    print(f"  {meta.arxiv_id}  [{', '.join(meta.categories[:3])}]")
    print(f"  source: {len(raw):,} bytes -> {len(doc.files)} tex files -> {len(doc.tex):,} chars")
    print()

    print(f"sections ({len(doc.sections)}):")
    for section in doc.sections:
        if section.level > args.depth:
            continue
        indent = "  " * section.level
        size = len(doc.content(section))
        print(f"{indent}{section.title}  ({size:,} chars)")

    algos = doc.environments(*ALGORITHM_ENVS)
    tables = doc.environments(*TABLE_ENVS)
    print(f"\nalgorithm blocks: {len(algos)}   tables: {len(tables)}")

    method = doc.methodology()
    print(f"methodology candidates: {[s.title for s in method]}")
    appendix = doc.appendix()
    print(f"appendix sections: {[s.title for s in appendix][:6]}")

    if args.show:
        wanted = doc.find(args.show)
        if not wanted:
            print(f"\nno section matching {args.show!r}", file=sys.stderr)
            return 1
        section = wanted[0]
        print(f"\n--- {section.title} ---")
        print(doc.content(section)[: args.chars])
    return 0


def _spec(args: argparse.Namespace) -> int:
    from arxivbot import store
    from arxivbot.pipeline import read
    from arxivbot.llm import LLMConfig, LLMError

    if not args.refresh:
        if hit := store.get(args.arxiv_id):
            if args.json:
                print(_as_json(hit.spec, source=hit.source))
                return 0
            print(f"found an existing spec ({hit.source}) - pass --refresh to redo it\n")
            _print_spec(hit.spec, source=hit.source)
            return 0

    try:
        meta, raw = load(args.arxiv_id)
        doc = build_document(meta, raw)
    except (FetchError, UnpackError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    config = LLMConfig.from_env()
    if args.model:
        config.model = args.model

    print(f"{meta.title}")
    print(f"extracting with {config.identity} - this takes a few minutes\n")

    try:
        spec, report = read(doc, config=config, max_components=args.max_components)
    except LLMError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    try:
        path = store.put(spec)
    except store.EmptySpec as exc:
        # Nothing to save, and saying so beats writing an empty spec that
        # would later read as a paper with nothing in it.
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(_as_json(spec, report=report, path=path))
        return 0

    _print_spec(spec)

    print(f"\n{report.calls} model calls")
    if (accuracy := report.quote_accuracy) is not None:
        print(f"quotes verified against the source: {accuracy:.0%}")
    if report.recovered:
        print(f"found only by the second pass: {', '.join(report.recovered)}")
    if report.demoted:
        print(f"claimed as stated but unverifiable: {', '.join(report.demoted[:6])}")
    for warning in report.warnings:
        print(f"warning: {warning}")
    print(f"\nsaved to {path}")
    return 0


def _as_json(spec, *, report=None, path=None, source: str | None = None) -> str:
    """The spec as one JSON object, for another process to consume.

    Both the cached and the freshly extracted paths go through here, so a
    caller cannot tell them apart except by `cached`, and never has to parse
    output meant for a person.
    """
    return json.dumps(
        {
            "spec": json.loads(spec.to_json()),
            "counts": spec.confidence_breakdown(),
            "cached": report is None,
            "source": source,
            "report": {
                "calls": getattr(report, "calls", 0),
                "quote_accuracy": getattr(report, "quote_accuracy", None),
                "recovered": getattr(report, "recovered", []),
                "rejected": getattr(report, "rejected", []),
                "warnings": getattr(report, "warnings", []),
            },
            "path": str(path) if path else None,
        }
    )


def _print_spec(spec, source: str | None = None) -> None:
    if source == "shared":
        print(f"[from the shared index, extracted by {spec.extractor.model}]")
    if spec.summary:
        print(f"{spec.summary}\n")
    if spec.official_repo:
        print(f"official implementation: {spec.official_repo}\n")

    print(f"components ({len(spec.components)}):")
    for component in spec.components:
        print(f"  {component.name}")
        print(f"      {component.role}")
        if component.depends_on:
            print(f"      built from: {', '.join(component.depends_on)}")
        for hp in component.hyperparameters[:4]:
            mark = "*" if hp.confidence.value == "stated" else "?"
            scope = f"  ({hp.applies_to})" if hp.applies_to else ""
            print(f"      {mark} {hp.name} = {hp.value}{scope}")

    counts = spec.confidence_breakdown()
    print(f"\nvalues: {counts['stated']} stated, {counts['conventional']} conventional, "
          f"{counts['guess']} unverified")

    if spec.unknowns:
        print(f"\nthe paper does not specify ({len(spec.unknowns)}):")
        for unknown in sorted(spec.unknowns, key=lambda u: u.severity.value):
            print(f"  [{unknown.severity.value:11}] {unknown.question}")


def _merge(args: argparse.Namespace) -> int:
    from arxivbot import store
    from arxivbot.merge import merge, render

    specs = {}
    for arxiv_id in (args.host, args.donor):
        hit = store.get(arxiv_id)
        if hit is None:
            print(
                f"no spec for {arxiv_id} yet - run: arxivbot spec {arxiv_id}",
                file=sys.stderr,
            )
            return 1
        specs[arxiv_id] = hit.spec

    # Everything else already extracted is the corpus a resemblance is
    # measured against. It is whatever this machine happens to hold, which is
    # why the output ranks rather than rules on novelty.
    known = [
        hit.spec
        for other in store.list_local()
        if other not in (args.host, args.donor)
        if (hit := store.get(other, use_shared=False)) is not None
    ]

    try:
        hybrid = merge(
            specs[args.host],
            specs[args.donor],
            args.component,
            replaces=args.replaces,
            known=known,
        )
    except LookupError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    print(render(hybrid))
    return 0


def _ask(args: argparse.Namespace) -> int:
    from arxivbot import store
    from arxivbot.deviation import banner, check
    from arxivbot.select import select, suggest

    hit = store.get(args.arxiv_id)
    if hit is None:
        print(
            f"no spec for {args.arxiv_id} yet - run: arxivbot spec {args.arxiv_id}",
            file=sys.stderr,
        )
        return 1

    selection = select(hit.spec, args.query)
    if selection.empty:
        print(f"no extracted component matches {args.query!r}.", file=sys.stderr)
        print("the spec found:", ", ".join(suggest(hit.spec)), file=sys.stderr)
        print(
            "if the paper does cover it, the extraction missed it - re-run "
            f"with: arxivbot spec {args.arxiv_id} --refresh --max-components 12",
            file=sys.stderr,
        )
        return 1

    if text := banner(check(hit.spec, args.query, selection.components)):
        print(text + "\n")

    for match in selection.matched:
        print(f"{match.component.name}   ({match.reason})")
        print(f"    {match.component.role}")
        for tensor in match.component.inputs:
            print(f"    in  {tensor.name}: {' x '.join(tensor.shape) or '?'}")
        for tensor in match.component.outputs:
            print(f"    out {tensor.name}: {' x '.join(tensor.shape) or '?'}")
        for equation in match.component.equations:
            print(f"    eq  {equation.latex}")
        for hp in match.component.hyperparameters:
            mark = "*" if hp.confidence.value == "stated" else "?"
            print(f"    {mark}   {hp.name} = {hp.value}")
    for dep in selection.dependencies:
        print(f"\n+ needs {dep.name}: {dep.role}")

    if selection.unknowns:
        print("\nyou will have to decide:")
        for unknown in selection.unknowns:
            print(f"  [{unknown.severity.value}] {unknown.question}")
            if unknown.conventional_default:
                print(f"      usually: {unknown.conventional_default}")
    return 0


def _emit(args: argparse.Namespace) -> int:
    """Stream a skeleton to stdout, unbuffered, for another process to relay.

    Separate from `ask`, which formats for a person. This writes the code and
    nothing else, flushing as it goes so a reader sees tokens arrive rather
    than waiting out the whole generation.
    """
    from arxivbot import store
    from arxivbot.deviation import check
    from arxivbot.select import did_you_mean, select, suggest
    from arxivbot.synthesize import generate

    hit = store.get(args.arxiv_id)
    if hit is None:
        print(f"# no spec for {args.arxiv_id}; extract it first", file=sys.stderr)
        return 1

    selection = select(hit.spec, args.query)
    if selection.empty:
        close = did_you_mean(hit.spec, args.query)
        print("# no component in the extracted spec matches that.", file=sys.stderr)
        print(f"# did you mean: {', '.join(close) or '-'}", file=sys.stderr)
        print(f"# it covers: {', '.join(suggest(hit.spec))}", file=sys.stderr)
        return 2

    deviations = check(hit.spec, args.query, selection.components)
    for chunk in generate(hit.spec, selection, deviations, args.query):
        sys.stdout.write(chunk)
        sys.stdout.flush()
    return 0


def _audit(args: argparse.Namespace) -> int:
    """Exit 1 when the code departs from the paper, so a build can stop on it."""
    from pathlib import Path

    from arxivbot import store
    from arxivbot.inquire import audit

    hit = store.get(args.arxiv_id)
    if hit is None:
        print(f"no spec for {args.arxiv_id}; run `arxivbot spec` first", file=sys.stderr)
        return 2
    try:
        code = Path(args.file).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        print(f"cannot read {args.file}: {exc}", file=sys.stderr)
        return 2

    result = audit(hit.spec, code, parts=args.part)
    for finding in result["findings"]:
        if finding["verdict"] != "contradicts":
            continue
        print(f"{args.file}:{finding['line']}: {finding['note']}")
        print(f"    paper, {finding['provenance']['section']}: {finding['claim']}")
    for choice in result["silent"]:
        print(f"{args.file}:{choice['line']}: your choice, the paper is silent: "
              f"{choice['question']} -> {choice['choice']}")
    counts = result["counts"]
    print(f"\n{counts['contradicts']} contradict, {counts['matches']} match, "
          f"{counts['absent']} not in this file, {counts['unchecked']} not checked")
    # Nothing checked is not a pass.
    if counts["unchecked"] and not counts["matches"] and not counts["contradicts"]:
        return 2
    return 1 if counts["contradicts"] else 0


def _question(args: argparse.Namespace) -> int:
    from arxivbot.inquire import ask

    answer = ask(build_document(*load(args.arxiv_id)), args.question)
    for point in answer["points"]:
        print(f"{point['text']}\n    [{point['provenance']['section']}] {point['provenance']['quote']}")
    if answer["silent_on"]:
        print(f"the paper does not say: {answer['silent_on']}")
    return 0


def _serve(args: argparse.Namespace) -> int:
    from arxivbot.server import serve

    serve(port=args.port, open_browser=not args.no_open, max_components=args.max_components)
    return 0


def _cache(args: argparse.Namespace) -> int:
    from arxivbot.ingest.fetch import cache_dir, cache_entries, cache_size

    entries = cache_entries()
    path = cache_dir(create=False)

    if args.clear:
        for entry in entries:
            entry.unlink()
        print(f"removed {len(entries)} cached papers from {path}")
        return 0

    print(f"{path}")
    print(f"{len(entries)} papers, {cache_size() / 1e6:.1f} MB")
    for entry in entries[: args.limit]:
        print(f"  {entry.stem:<18} {entry.stat().st_size / 1e6:>6.2f} MB")
    if len(entries) > args.limit:
        print(f"  ... and {len(entries) - args.limit} more")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="arxivbot",
        description="Reconstruct implementation scaffolding from arXiv papers.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    inspect = sub.add_parser("inspect", help="fetch a paper and show its structure")
    inspect.add_argument("arxiv_id", help="arXiv id or URL, e.g. 1706.03762")
    inspect.add_argument("--refresh", action="store_true", help="bypass the download cache")
    inspect.add_argument("--depth", type=int, default=2, help="max heading level to print")
    inspect.add_argument("--show", metavar="KEYWORD", help="print the body of a matching section")
    inspect.add_argument("--chars", type=int, default=2000, help="how much of it to print")
    inspect.set_defaults(func=_inspect)

    spec = sub.add_parser("spec", help="extract an implementation spec from a paper")
    spec.add_argument("arxiv_id", help="arXiv id or URL")
    spec.add_argument("--refresh", action="store_true", help="re-extract even if cached")
    spec.add_argument("--model", help="override the model, e.g. gemini-3.6-flash")
    spec.add_argument("--max-components", type=int, default=10)
    spec.add_argument(
        "--json", action="store_true", help="emit the spec as JSON on stdout"
    )
    spec.set_defaults(func=_spec)

    ask = sub.add_parser("ask", help="ask a paper's spec about one part of it")
    ask.add_argument("arxiv_id", help="arXiv id or URL")
    ask.add_argument("query", help="what you want, e.g. 'the attention block'")
    ask.set_defaults(func=_ask)

    check = sub.add_parser("audit", help="check a Python file against what a paper states")
    check.add_argument("arxiv_id", help="arXiv id or URL")
    check.add_argument("file", help="the implementation to check")
    check.add_argument("--part", action="append", default=[], help="check only this part; repeatable")
    check.set_defaults(func=_audit)

    query = sub.add_parser("question", help="ask the paper itself, answered with quotes")
    query.add_argument("arxiv_id", help="arXiv id or URL")
    query.add_argument("question")
    query.set_defaults(func=_question)

    emit = sub.add_parser("emit", help="stream a skeleton to stdout")
    emit.add_argument("arxiv_id", help="arXiv id or URL")
    emit.add_argument("query", help="what you want")
    emit.set_defaults(func=_emit)

    fuse = sub.add_parser(
        "merge", help="put one paper's component into another paper's architecture"
    )
    fuse.add_argument("host", help="arXiv id of the architecture to keep")
    fuse.add_argument("donor", help="arXiv id of the paper to take a part from")
    fuse.add_argument("component", help="the donor component, e.g. 'rotary embedding'")
    fuse.add_argument(
        "--replaces", help="the host component it stands in for; added alongside if omitted"
    )
    fuse.set_defaults(func=_merge)

    web = sub.add_parser("serve", help="open the local web interface")
    web.add_argument("--port", type=int, default=8000)
    web.add_argument("--no-open", action="store_true", help="do not open a browser")
    web.add_argument("--max-components", type=int, default=10)
    web.set_defaults(func=_serve)

    cache = sub.add_parser("cache", help="show or clear the downloaded-paper cache")
    cache.add_argument("--clear", action="store_true", help="delete every cached paper")
    cache.add_argument("--limit", type=int, default=15, help="how many entries to list")
    cache.set_defaults(func=_cache)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
