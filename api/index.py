"""The pipeline behind an HTTP API, shaped to run as a Vercel Function.

Vercel detects FastAPI from the dependencies and loads the module-level `app`,
so the same file runs locally under uvicorn and in production as a function.

Two constraints come from the host and are visible throughout:

*No lasting filesystem.* Everything the pipeline caches goes through
:mod:`arxivbot.storage`. A new instance starts out with the papers shipped in
`seed/`, and keeps what it reads for as long as it lives. For something that
lasts, connect a Vercel Blob store, or set ARXIVBOT_STORE=sqlite with
ARXIVBOT_STORE_PATH on a mounted volume.

*Two requests may reach two machines.* Reading a new paper takes a minute or
more. A job that one request starts and the next asks about would be unknown
to whichever instance answers, so `/api/read` does the work and reports it
down the same connection.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

# Importable both as a Vercel function and from a checkout.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from fastapi import FastAPI, HTTPException, Query, Request  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.middleware.gzip import GZipMiddleware  # noqa: E402
from fastapi.responses import JSONResponse, Response, StreamingResponse  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from arxivbot import store  # noqa: E402
from arxivbot.deviation import banner as deviation_banner  # noqa: E402
from arxivbot.deviation import check as deviation_check  # noqa: E402
from arxivbot.export import bundle  # noqa: E402
from arxivbot.ingest import build_document, load  # noqa: E402
from arxivbot.ingest.fetch import (  # noqa: E402
    BadId,
    FetchError,
    fetch_metadata,
    parse_id,
    search,
)
from arxivbot.ingest.latex import Document, UnpackError  # noqa: E402
from arxivbot.inquire import MAX_CODE  # noqa: E402
from arxivbot.inquire import ask as ask_paper  # noqa: E402
from arxivbot.inquire import audit as audit_code  # noqa: E402
from arxivbot.llm import CacheMiss, LLMConfig, LLMError, QuotaSpent  # noqa: E402
from arxivbot.pipeline import read  # noqa: E402
from arxivbot.select import Selection, did_you_mean, pick, select, suggest  # noqa: E402
from arxivbot.spec import ImplementationSpec  # noqa: E402
from arxivbot.synthesize import FRAMEWORKS, Broken, Decision, generate  # noqa: E402
from arxivbot.typeset import typeset  # noqa: E402
from arxivbot.verify import verify  # noqa: E402

app = FastAPI(title="arxivbot", docs_url="/api/docs", openapi_url="/api/openapi.json")

# A deployment that must not spend the operator's quota. Extraction is
# limited to papers already in the store and every other model call to replies
# already cached, so a public demo costs nothing and cannot be drained.
# Enforced in the model layer by `cache_only`, not by asking endpoints to
# behave. A Vercel deployment with no key is one too: it has nothing to spend.
HOSTED = bool(os.environ.get("VERCEL"))
DEMO = os.environ.get("ARXIVBOT_DEMO", "").lower() in ("1", "true", "yes", "on") or (
    HOSTED and not LLMConfig.from_env().api_key
)
if HOSTED:
    os.environ.setdefault("ARXIVBOT_SEED", str(Path(__file__).resolve().parent.parent / "seed"))
    if os.environ.get("BLOB_STORE_ID") or os.environ.get("BLOB_READ_WRITE_TOKEN"):
        os.environ.setdefault("ARXIVBOT_STORE", "blob")

app.add_middleware(GZipMiddleware, minimum_size=2000)
# The frontend may be served from a different origin than the function.
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("ALLOWED_ORIGINS", "*").split(","),
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
    expose_headers=["X-Project-Name"],
)


def model_config() -> LLMConfig:
    """The model to use here, tied to its cache when this is a demo."""
    config = LLMConfig.from_env()
    config.cache_only = DEMO
    return config


# ---------------------------------------------------------------- failures ---


@app.exception_handler(BadId)
def _unparseable_id(request: Request, exc: BadId) -> JSONResponse:
    """A typo in the id is the caller's mistake, so say so with a 400.

    Registered once rather than wrapped around each endpoint, so an endpoint
    added later cannot forget it and answer 500 for a mistyped id.
    """
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(CacheMiss)
def _not_in_the_demo(request: Request, exc: CacheMiss) -> JSONResponse:
    return JSONResponse(
        status_code=403,
        content={
            "detail": "This is a read-only demo and has not answered that before. "
            "Run it yourself with a free API key to ask anything."
        },
    )


@app.exception_handler(QuotaSpent)
def _allowance_used_up(request: Request, exc: QuotaSpent) -> JSONResponse:
    return JSONResponse(status_code=429, content={"detail": str(exc)})


@app.exception_handler(LLMError)
def _model_failed(request: Request, exc: LLMError) -> JSONResponse:
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@app.exception_handler(FetchError)
def _arxiv_failed(request: Request, exc: FetchError) -> JSONResponse:
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@app.exception_handler(UnpackError)
def _no_source(request: Request, exc: UnpackError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


def stored(arxiv_id: str) -> ImplementationSpec:
    """A paper that has been read here. Local only: a miss is an answer, and
    looking further would put a request to arXiv inside every one of these."""
    parse_id(arxiv_id)
    hit = store.get_local(arxiv_id)
    if hit is None:
        raise HTTPException(status_code=404, detail="This paper has not been read yet.")
    return hit.spec


@lru_cache(maxsize=16)
def _document(arxiv_id: str) -> Document:
    return build_document(*load(arxiv_id))


def document(arxiv_id: str) -> Document:
    """The paper's source, by the exact version its spec was read from."""
    return _document(parse_id(arxiv_id))


# -------------------------------------------------------------------- jobs ---


@dataclass
class Job:
    """A paper being read, and everything found in it so far."""

    paper: str = ""
    state: str = "running"
    stage: str = "fetch"
    title: str = ""
    arxiv_id: str = ""
    parts: list[dict] = field(default_factory=list)
    values: int = 0
    sweeps: int = 0
    gaps: list[dict] = field(default_factory=list)
    error: str | None = None
    payload: dict | None = None
    started: float = field(default_factory=time.time)

    def heard(self, event: str, what: dict) -> None:
        """Progress from the pipeline, in the order it happens."""
        if event == "stage":
            self.stage = what["stage"]
        elif event == "parts":
            self.parts = [{**p, "done": False} for p in what["parts"]]
        elif event == "filled":
            for part in self.parts:
                if part["name"] in what["names"]:
                    part["done"] = True
        elif event == "swept":
            self.values += what["found"]
            self.sweeps += 1
        elif event == "challenged":
            self.gaps.append({"question": what["question"], "stands": what["stands"]})


UNBUFFERED = {
    # no-transform: a proxy that compressed this would also buffer it.
    "Cache-Control": "no-cache, no-transform",
    "X-Accel-Buffering": "no",
    "Content-Encoding": "identity",
}

# In-process only. A function instance may be recycled between polls, so a
# lost job is a normal outcome: the client re-POSTs and the store means the
# work already done is not repeated.
JOBS: dict[str, Job] = {}
_jobs = threading.Lock()
JOB_TTL = 3600
MAX_RUNNING = int(os.environ.get("ARXIVBOT_MAX_JOBS", "4"))


class ExtractRequest(BaseModel):
    paper: str
    refresh: bool = False
    max_components: int = Field(12, ge=1, le=20)


def _spec_payload(spec: ImplementationSpec, report=None, cached: bool = False) -> dict:
    from arxivbot.spec import SCHEMA_VERSION

    return {
        "spec": json.loads(spec.to_json()),
        "counts": spec.confidence_breakdown(),
        "cached": cached,
        "stale": spec.extractor.schema_version != SCHEMA_VERSION,
        "report": {
            "calls": getattr(report, "calls", 0),
            "quote_accuracy": getattr(report, "quote_accuracy", None),
            "refuted": getattr(report, "refuted_gaps", []),
            "gaps_read": getattr(report, "gaps_read", True),
            "warnings": getattr(report, "warnings", []),
        },
    }


def _work(job: Job, request: ExtractRequest) -> None:
    try:
        meta, raw = load(request.paper, refresh=request.refresh)
        job.title, job.arxiv_id = meta.title, meta.arxiv_id
        doc = build_document(meta, raw)
        config = LLMConfig.from_env()
        spec, report = read(
            doc, config=config, max_components=request.max_components, listen=job.heard
        )
        store.put(spec)
        job.payload = _spec_payload(spec, report)
        job.stage = job.state = "done"
    except (FetchError, UnpackError, LLMError, ValueError) as exc:
        job.state, job.error = "error", str(exc)
    except Exception as exc:  # noqa: BLE001 - the browser should see anything
        job.state, job.error = "error", f"{type(exc).__name__}: {exc}"


def holds_readings() -> bool:
    """Whether what is read here is really being kept, not just asked to be."""
    from arxivbot.storage import BlobStore
    from arxivbot.storage import store as backend

    live = backend()
    return isinstance(getattr(live, "front", live), BlobStore)


@app.get("/api/health")
def health() -> dict:
    config = LLMConfig.from_env()
    return {
        "ok": True,
        "model": config.identity if config.api_key else None,
        "key": bool(config.api_key),
        "store": "blob" if holds_readings() else os.environ.get("ARXIVBOT_STORE", "disk"),
        "demo": DEMO,
        "frameworks": list(FRAMEWORKS),
    }


def _card(meta) -> dict:
    return {
        "arxiv_id": meta.arxiv_id,
        "title": meta.title,
        "authors": meta.authors,
        "categories": meta.categories,
        "abstract": meta.abstract,
        "published": meta.published,
        "pdf_url": meta.pdf_url,
    }


@app.get("/api/paper")
def paper(id: str = Query(..., description="arXiv id or URL")) -> dict:
    """Title, authors and categories. Cheap, and enough to render a header."""
    return _card(fetch_metadata(id))


@app.get("/api/search")
def find(q: str = Query(..., min_length=2, max_length=300)) -> dict:
    """Papers for what someone typed: an id, a link, a title or a topic."""
    try:
        return {"papers": [_card(fetch_metadata(q))], "exact": True}
    except BadId:
        return {"papers": [_card(m) for m in search(q)], "exact": False}


def _evidence_at(spec: ImplementationSpec) -> list[float]:
    """Where in the paper the evidence sits, scaled so the last piece is at 1."""
    starts: set[int] = set()

    def walk(node: object) -> None:
        if isinstance(node, dict):
            if isinstance(node.get("char_start"), int):
                starts.add(node["char_start"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(spec.model_dump(mode="json"))
    last = max(starts, default=0) or 1
    return sorted({round(start / last, 3) for start in starts})


@app.get("/api/recent")
def recent(limit: int = Query(24, ge=1, le=100)) -> dict:
    """Papers already read, newest first.

    Read from the same store the pipeline writes to. A second cache in the
    frontend would be a second answer to the same question, free to disagree
    with this one.
    """
    from arxivbot.spec import SCHEMA_VERSION
    from arxivbot.storage import SPEC
    from arxivbot.storage import store as backend

    papers = []
    for name in backend().keys(SPEC):
        raw = backend().get_text(SPEC, name)
        if raw is None:
            continue
        try:
            spec = ImplementationSpec.model_validate_json(raw)
        except ValueError:
            continue
        counts = spec.confidence_breakdown()
        papers.append(
            {
                "arxiv_id": spec.arxiv_id,
                "title": spec.title,
                "components": [c.name for c in spec.components],
                "gaps": len(spec.unknowns),
                "stated": counts["stated"],
                "at": _evidence_at(spec),
                "stale": spec.extractor.schema_version != SCHEMA_VERSION,
                "model": spec.extractor.model,
                "extracted_at": spec.extractor.extracted_at.isoformat(),
            }
        )
    papers.sort(key=lambda p: p["extracted_at"], reverse=True)
    return {"papers": papers[:limit]}


@app.get("/api/spec")
def read_spec(id: str = Query(...)) -> dict:
    return _spec_payload(stored(id), cached=True)


@app.get("/api/source")
def source(response: Response, id: str = Query(...)) -> dict:
    """The paper itself, laid out, with source offsets on every token."""
    laid_out = typeset(document(id))
    if HOSTED and store.has_version(id):
        # A numbered version never changes, and arXiv should be asked for it
        # once and not once a visitor. Vercel drops this at the next deploy.
        response.headers["Vercel-CDN-Cache-Control"] = "max-age=604800"
    return laid_out


def _already_read(ident: str):
    """A reading from here, or a current one from the shared index.

    An older one from the index is passed over when it can be bettered: the
    person asking has not seen this paper yet and should not start with less.
    """
    from arxivbot.spec import SCHEMA_VERSION

    if hit := store.get_local(ident):
        return hit
    hit = store.get(ident)
    old = hit and hit.spec.extractor.schema_version != SCHEMA_VERSION
    return None if old and not DEMO and LLMConfig.from_env().api_key else hit


@app.post("/api/extract")
def start_extract(request: ExtractRequest) -> dict:
    ident = parse_id(request.paper)
    if not request.refresh and (hit := _already_read(ident)):
        job = Job(paper=ident, state="done", stage="done", payload=_spec_payload(hit.spec, cached=True))
        return {"job": _track(job), "cached": True}

    if DEMO:
        raise HTTPException(
            status_code=403,
            detail="This is a read-only demo with a fixed set of papers. Run it "
            "yourself with a free API key to read any paper on arXiv.",
        )
    if not LLMConfig.from_env().api_key:
        raise HTTPException(
            status_code=400,
            detail="No model key is configured on the server. Set GEMINI_API_KEY, "
            "or the key of another supported provider.",
        )

    with _jobs:
        running = [(i, j) for i, j in JOBS.items() if j.state == "running"]
        # Two people opening the same paper, or one person reloading, join the
        # reading already under way instead of paying for a second.
        for job_id, job in running:
            if job.paper == ident:
                return {"job": job_id, "cached": False}
        if len(running) >= MAX_RUNNING:
            raise HTTPException(
                status_code=429,
                detail="Several papers are being read right now. Try again in a minute.",
            )
        job = Job(paper=ident)
        job_id = _track(job, locked=True)
    threading.Thread(target=_work, args=(job, request), daemon=True).start()
    return {"job": job_id, "cached": False}


def _track(job: Job, *, locked: bool = False) -> str:
    def add() -> str:
        old = [i for i, j in JOBS.items() if j.state != "running" and time.time() - j.started > JOB_TTL]
        for each in old:
            del JOBS[each]
        job_id = uuid.uuid4().hex
        JOBS[job_id] = job
        return job_id

    if locked:
        return add()
    with _jobs:
        return add()


@app.post("/api/read")
def read_and_report(request: ExtractRequest) -> StreamingResponse:
    """Read a paper and say what has been found, one JSON object a line.

    Refusals happen before the first line, so they still arrive as a status.
    """
    job = JOBS[start_extract(request)["job"]]

    def body():
        while job.state == "running":
            yield json.dumps(_progress(job)) + "\n"
            time.sleep(0.7)
        yield json.dumps(_progress(job)) + "\n"

    return StreamingResponse(body(), media_type="application/x-ndjson", headers=UNBUFFERED)


@app.get("/api/job")
def read_job(id: str = Query(...)) -> dict:
    job = JOBS.get(id)
    if job is None:
        # An instance was recycled, or the id is wrong. Either way the caller
        # should start again; the store makes that cheap.
        raise HTTPException(status_code=404, detail="unknown job")
    return _progress(job)


def _progress(job: Job) -> dict:
    return {
        "state": job.state,
        "stage": job.stage,
        "error": job.error,
        "title": job.title,
        "arxiv_id": job.arxiv_id,
        "parts": job.parts,
        "values": job.values,
        "gaps": job.gaps,
        "seconds": round(time.time() - job.started, 1),
        **(job.payload or {}),
    }


# ----------------------------------------------------------------- writing ---


class Choice(BaseModel):
    question: str = Field(max_length=600)
    choice: str = Field(max_length=600)
    why: str = Field("", max_length=600)

    def decision(self) -> Decision:
        return Decision(self.question, self.choice, self.why)


class GenerateRequest(BaseModel):
    id: str
    request: str = Field("", max_length=600)
    parts: list[str] = Field(default_factory=list, max_length=20)
    alone: bool = False
    """Leave out what the chosen parts are built from."""
    decisions: list[Choice] = Field(default_factory=list, max_length=40)
    framework: str = "pytorch"
    code: str = Field("", max_length=MAX_CODE)
    error: str = Field("", max_length=20_000)
    """Both together: this file, written earlier, failed like this. Mend it."""


def _stream(chunks) -> StreamingResponse:
    def body():
        try:
            yield from chunks
        except CacheMiss:
            yield (
                "\n\n# This demo only replays code it has written before, and this\n"
                "# request is not among it. Everything above came from the spec\n"
                "# and not from a model, so it still holds.\n"
            )
        except LLMError as exc:
            # Mid-stream, the failure has to arrive as part of the document.
            yield f"\n\n# generation failed: {exc}\n"

    return StreamingResponse(
        body(),
        media_type="text/plain; charset=utf-8",
        headers=UNBUFFERED,
    )


def _select(spec: ImplementationSpec, body: GenerateRequest) -> Selection:
    if body.parts:
        chosen = pick(spec, body.parts, closure=not body.alone)
    else:
        chosen = select(spec, body.request)
    if chosen.empty:
        raise HTTPException(
            status_code=404,
            detail={
                "error": "Nothing in this paper matches that.",
                "did_you_mean": did_you_mean(spec, body.request),
                "available": suggest(spec),
            },
        )
    return chosen


@app.post("/api/generate")
def write_code(body: GenerateRequest) -> StreamingResponse:
    spec = stored(body.id)
    chosen = _select(spec, body)
    wanted = body.request or ", ".join(body.parts)
    deviations = deviation_check(spec, body.request, chosen.components) if body.request else []
    return _stream(
        generate(
            spec, chosen, deviations, wanted,
            config=model_config(),
            decisions=[c.decision() for c in body.decisions],
            framework=body.framework,
            broken=Broken(body.code, body.error) if body.code and body.error.strip() else None,
        )
    )


@app.get("/api/generate")
def write_code_from_link(id: str = Query(...), q: str = Query(...)) -> StreamingResponse:
    """The same thing by GET, so it works from a link or curl."""
    return write_code(GenerateRequest(id=id, request=q))


class VerifyRequest(BaseModel):
    id: str
    code: str = Field(max_length=MAX_CODE)
    parts: list[str] = Field(default_factory=list)


@app.post("/api/verify")
def verify_code(body: VerifyRequest) -> dict:
    """Trace a file's values to the paper. No model, so the same every time."""
    return verify(body.code, stored(body.id), body.parts).as_dict()


class AuditRequest(BaseModel):
    id: str
    code: str = Field(min_length=20, max_length=MAX_CODE)
    parts: list[str] = Field(default_factory=list)


@app.post("/api/audit")
def audit(body: AuditRequest) -> dict:
    """Hold code someone already has against what the paper states."""
    return audit_code(stored(body.id), body.code, parts=body.parts, config=model_config())


class ExportRequest(BaseModel):
    id: str
    files: dict[str, str] = Field(default_factory=dict)
    decisions: list[Choice] = Field(default_factory=list)


@app.post("/api/export")
def export(body: ExportRequest) -> Response:
    if len(body.files) > 30 or sum(map(len, body.files.values())) > 1_000_000:
        raise HTTPException(status_code=413, detail="That is too much to export at once.")
    name, data = bundle(stored(body.id), body.files, [c.decision() for c in body.decisions])
    # Not labelled a zip. Download managers watch for that type and take the
    # response, so the page gets an empty 204 and saves an empty file. The page
    # knows what this is and names the file itself.
    return Response(
        data,
        media_type="application/vnd.arxivbot.project",
        headers={"X-Project-Name": name},
    )


# ------------------------------------------------------------------ asking ---


class Question(BaseModel):
    id: str
    question: str = Field(min_length=3, max_length=800)
    history: list[dict] = Field(default_factory=list, max_length=12)


@app.post("/api/question")
def question(body: Question) -> dict:
    """An answer whose every sentence was found in the paper, or none."""
    return ask_paper(
        document(stored(body.id).arxiv_id),
        body.question,
        history=body.history,
        config=model_config(),
    )


@app.get("/api/ask")
def ask(id: str = Query(...), q: str = Query(...)) -> dict:
    spec = stored(id)
    selection = select(spec, q)
    if selection.empty:
        return {
            "matched": [],
            "did_you_mean": did_you_mean(spec, q),
            "available": suggest(spec),
        }

    deviations = deviation_check(spec, q, selection.components)
    return {
        "banner": deviation_banner(deviations),
        "conflict": any(d.is_conflict for d in deviations),
        "matched": [
            {"name": m.component.name, "role": m.component.role, "reason": m.reason}
            for m in selection.matched
        ],
        "dependencies": [c.name for c in selection.dependencies],
        "unknowns": [
            {"question": u.question, "severity": u.severity.value}
            for u in selection.unknowns
        ],
    }


@app.get("/api/components")
def components_of(id: str = Query(...)) -> dict:
    """The component names of an already-extracted paper, for the merge form.

    A merge needs you to name a component of the donor paper, and guessing
    what a given paper calls its parts is the hard bit. This lets the page
    offer them instead of asking.
    """
    spec = stored(id)
    return {
        "arxiv_id": spec.arxiv_id,
        "title": spec.title,
        "components": [
            {
                "name": c.name,
                "role": c.role,
                "modality": c.assumptions.modality.value,
                "ordering": c.assumptions.ordering.value,
                "regime": c.assumptions.regime.value,
                "norm_position": c.assumptions.norm_position.value,
            }
            for c in spec.components
        ],
    }


def _compose(host: str, donor: str, component: str, replaces: str | None):
    from arxivbot.merge import merge
    from arxivbot.storage import SPEC
    from arxivbot.storage import store as backend

    first, second = stored(host), stored(donor)
    known = []
    for name in backend().keys(SPEC):
        raw = backend().get_text(SPEC, name)
        try:
            known.append(ImplementationSpec.model_validate_json(raw or ""))
        except ValueError:
            continue  # precedents are a nicety, not the answer
    try:
        return first, merge(first, second, component, replaces=replaces, known=known)
    except LookupError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/merge")
def merge_papers(
    host: str = Query(...),
    donor: str = Query(...),
    component: str = Query(...),
    replaces: str | None = Query(None),
) -> dict:
    """Put a donor paper's component into a host paper's architecture.

    Both specs must already exist. The conflicts come out of code comparing
    the two sets of assumptions, not out of a model, so this endpoint costs
    nothing and returns the same answer every time.
    """
    _, hybrid = _compose(host, donor, component, replaces)

    return {
        "host": {"id": hybrid.host_id, "title": hybrid.host_title},
        "donor": {"id": hybrid.donor_id, "title": hybrid.donor_title},
        "donated": hybrid.donated,
        "replaced": hybrid.replaced,
        "buildable": hybrid.buildable,
        "components": [
            {"name": c.name, "donated": c.name == hybrid.donated}
            for c in hybrid.components
        ],
        "conflicts": [
            {
                "axis": c.axis,
                "host": c.host,
                "donor": c.donor,
                "severity": c.severity.value,
                "resolution": c.resolution.value,
                "detail": c.detail,
            }
            for c in hybrid.conflicts
        ],
        "notes": hybrid.notes,
        "precedents": [
            {"id": i, "title": t, "overlap": o} for i, t, o in hybrid.precedents
        ],
        "unknowns": [
            {"question": u.question, "severity": u.severity.value}
            for u in hybrid.unknowns
        ],
    }


class ComposeRequest(BaseModel):
    host: str
    donor: str
    component: str
    replaces: str | None = None
    decisions: list[Choice] = Field(default_factory=list)
    framework: str = "pytorch"


@app.post("/api/merge/generate")
def write_hybrid(body: ComposeRequest) -> StreamingResponse:
    """Code for the donated part, with every conflict bridged where it bites."""
    first, hybrid = _compose(body.host, body.donor, body.component, body.replaces)
    spec = first.model_copy(
        update={
            "title": f"{hybrid.donated} ({hybrid.donor_title}) in {hybrid.host_title}",
            "arxiv_id": f"{hybrid.host_id} + {hybrid.donor_id}",
            "components": hybrid.components,
            "unknowns": hybrid.unknowns,
        }
    )
    # The part itself, and whatever in the host was built on what it replaces.
    gone = (hybrid.replaced or "").lower()
    around = [
        c.name for c in first.components if gone and gone in [d.lower() for d in c.depends_on]
    ]
    chosen = pick(spec, [hybrid.donated, *around[:2]], closure=False)
    notes = [
        f"{c.axis}: the host has {c.host}, the donated part assumes {c.donor}. {c.detail}. "
        f"Write what bridges this and mark it `# BRIDGE({c.axis}):`"
        for c in hybrid.conflicts
    ] + hybrid.notes
    return _stream(
        generate(
            spec, chosen, [],
            f"{hybrid.donated} working inside {hybrid.host_title}"
            + (f" in place of {hybrid.replaced}" if hybrid.replaced else ""),
            config=model_config(),
            decisions=[c.decision() for c in body.decisions],
            framework=body.framework,
            notes=notes,
        )
    )
