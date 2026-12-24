"""Fetch arXiv metadata and LaTeX e-print source, with on-disk caching.

The e-print endpoint returns the author's original submission - real LaTeX,
with intact section boundaries, algorithm environments and hyperparameter
tables. That is dramatically more useful than PDF text extraction, so it is
the primary path here; ``pdf_url`` on the metadata is left for a fallback.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

import httpx

ATOM = "http://www.w3.org/2005/Atom"
ARXIV_NS = "http://arxiv.org/schemas/atom"
API = "http://export.arxiv.org/api/query"
EPRINT = "https://arxiv.org/e-print/{arxiv_id}"
PDF = "https://arxiv.org/pdf/{arxiv_id}"

# arXiv asks automated clients to identify themselves and to stay under
# roughly one request every three seconds.
USER_AGENT = "arxivbot/0.1 (+https://github.com/; contact via repo issues)"
MIN_INTERVAL = 3.0

_ID_PATTERNS = (
    re.compile(r"(?P<id>\d{4}\.\d{4,5}(?:v\d+)?)"),
    re.compile(r"(?P<id>[a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)"),
)

_last_request = 0.0
_gate = threading.Lock()


class FetchError(RuntimeError):
    """Raised when arXiv cannot be reached or returns something unusable."""


@dataclass(slots=True)
class PaperMeta:
    arxiv_id: str
    title: str
    authors: list[str]
    abstract: str
    categories: list[str] = field(default_factory=list)
    published: str = ""
    updated: str = ""
    pdf_url: str = ""
    comment: str | None = None
    doi: str | None = None
    journal_ref: str | None = None

    @property
    def short_id(self) -> str:
        """The identifier without its version suffix."""
        return re.sub(r"v\d+$", "", self.arxiv_id)


class BadId(ValueError):
    """The string given is not an arXiv identifier.

    A named class rather than a bare ValueError so callers at the edge - the
    HTTP API in particular - can answer "that is not an arXiv id" with a 400
    instead of letting it escape as a 500. A typo is the user's mistake to
    see, not the server's to hide.
    """


def parse_id(raw: str) -> str:
    """Pull a bare arXiv identifier out of an id, an abs/pdf URL, or a DOI.

    >>> parse_id("https://arxiv.org/abs/1706.03762v5")
    '1706.03762v5'
    >>> parse_id("cs.CL/0108005")
    'cs.CL/0108005'
    """
    raw = raw.strip()
    for pattern in _ID_PATTERNS:
        if match := pattern.search(raw):
            return match.group("id")
    raise BadId(f"could not parse an arXiv id out of {raw!r}")


def _load_dotenv(path: Path | None = None) -> None:
    """Read a local ``.env`` if present. Existing variables win.

    Lives here rather than beside the model config because `cache_dir` needs
    it as well: a cache path set in `.env` was being ignored by everything
    that ran before the first model call, which quietly meant two caches.
    """
    env = path or Path.cwd() / ".env"
    if not env.is_file():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        os.environ.setdefault(name.strip(), value.strip().strip("\"'"))


def cache_dir(*, create: bool = True) -> Path:
    """Where downloaded sources live, following each platform's convention.

    ``ARXIVBOT_CACHE`` overrides everything. Otherwise:
    Windows ``%LOCALAPPDATA%\\arxivbot\\Cache``, macOS
    ``~/Library/Caches/arxivbot``, and elsewhere ``$XDG_CACHE_HOME/arxivbot``
    falling back to ``~/.cache/arxivbot``.
    """
    _load_dotenv()
    if root := os.environ.get("ARXIVBOT_CACHE"):
        path = Path(root).expanduser()
    elif sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
        path = Path(base) / "arxivbot" / "Cache"
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Caches" / "arxivbot"
    else:
        base = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
        path = Path(base).expanduser() / "arxivbot"

    if create:
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError:
            # A serverless host has a read-only home and a writable temp
            # directory. What lands there lasts as long as the instance does.
            path = Path(tempfile.gettempdir()) / "arxivbot"
            path.mkdir(parents=True, exist_ok=True)
    return path


def cache_entries() -> list[Path]:
    """Every cached e-print archive, newest first."""
    path = cache_dir(create=False)
    if not path.is_dir():
        return []
    return sorted(path.glob("*.eprint"), key=lambda f: -f.stat().st_mtime)


def cache_size() -> int:
    """Total bytes held in the cache."""
    return sum(f.stat().st_size for f in cache_entries())


def _throttle() -> None:
    # Held while waiting: two requests arriving together have to queue, or
    # both read the same clock and go out at once.
    global _last_request
    with _gate:
        elapsed = time.monotonic() - _last_request
        if elapsed < MIN_INTERVAL:
            time.sleep(MIN_INTERVAL - elapsed)
        _last_request = time.monotonic()


def _text(node: ET.Element | None) -> str:
    if node is None or node.text is None:
        return ""
    return " ".join(node.text.split())


def _entry(entry: ET.Element) -> PaperMeta:
    """One result of the arXiv API."""

    def text(name: str, space: str = ATOM) -> str:
        return _text(entry.find(f"{{{space}}}{name}"))

    pdf_url = next(
        (
            link.get("href", "")
            for link in entry.findall(f"{{{ATOM}}}link")
            if link.get("title") == "pdf"
        ),
        "",
    )
    return PaperMeta(
        arxiv_id=text("id").rsplit("/abs/", 1)[-1],
        title=text("title"),
        authors=[
            _text(a.find(f"{{{ATOM}}}name")) for a in entry.findall(f"{{{ATOM}}}author")
        ],
        abstract=text("summary"),
        categories=[c.get("term", "") for c in entry.findall(f"{{{ATOM}}}category")],
        published=text("published"),
        updated=text("updated"),
        pdf_url=pdf_url,
        comment=text("comment", ARXIV_NS) or None,
        doi=text("doi", ARXIV_NS) or None,
        journal_ref=text("journal_ref", ARXIV_NS) or None,
    )


_SEARCH_STOP = frozenset("a an the of for in on with and or to is are by via from".split())


def search(query: str, *, limit: int = 8, timeout: float = 20.0) -> list[PaperMeta]:
    """Find papers by title or topic. People know titles, not identifiers."""
    words = [w for w in re.findall(r"[A-Za-z0-9]+", query) if w.lower() not in _SEARCH_STOP]
    if not words:
        return []
    phrase = " ".join(re.findall(r"[A-Za-z0-9\-]+", query))
    every = " AND ".join(f"all:{w}" for w in words[:8])
    _throttle()
    try:
        response = httpx.get(
            API,
            params={
                "search_query": f'ti:"{phrase}" OR ({every})',
                "max_results": min(limit * 3, 30),
                "sortBy": "relevance",
            },
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
            follow_redirects=True,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise FetchError(f"arXiv search is not answering: {exc}") from exc

    found = [_entry(e) for e in ET.fromstring(response.text).findall(f"{{{ATOM}}}entry")]
    wanted = {w.lower() for w in words}

    def closeness(meta: PaperMeta) -> float:
        # arXiv's own relevance puts papers citing a title above the paper
        # with the title. Overlap with the title itself puts that right.
        title = {w.lower() for w in re.findall(r"[A-Za-z0-9]+", meta.title)} - _SEARCH_STOP
        shared = len(wanted & title)
        return shared / len(wanted) + shared / max(len(title), 1)

    return sorted(found, key=closeness, reverse=True)[:limit]


def fetch_metadata(
    arxiv_id: str, *, timeout: float = 30.0, refresh: bool = False
) -> PaperMeta:
    """Look up title, authors, abstract and categories via the arXiv API.

    Cached like the source is. Without this a paper whose tarball is already
    on disk still cost an API call every single time it was opened, which
    spends the one-request-every-three-seconds budget on an answer we already
    had, and earns a 429 for it during an evaluation run.
    """
    from arxivbot.storage import META as META_BUCKET
    from arxivbot.storage import store

    ident = parse_id(arxiv_id)

    if not refresh:
        cached = store().get_text(META_BUCKET, ident)
        if cached:
            try:
                return PaperMeta(**json.loads(cached))
            except (ValueError, TypeError):
                pass  # a stale shape is not worth failing over; refetch

    _throttle()
    try:
        response = httpx.get(
            API,
            params={"id_list": ident, "max_results": 1},
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
            follow_redirects=True,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise FetchError(f"arXiv API request failed for {ident}: {exc}") from exc

    entry = ET.fromstring(response.text).find(f"{{{ATOM}}}entry")
    if entry is None:
        raise FetchError(f"no arXiv entry found for {ident}")
    meta = _entry(entry)
    # A deleted or nonexistent id still returns an entry, but with this title.
    if meta.title.lower() == "error":
        raise FetchError(f"arXiv reports no such paper: {ident}")
    meta.arxiv_id = meta.arxiv_id or ident
    # Stored under the id as asked for, so the next lookup of the bare id
    # hits without needing to know the version arXiv resolved it to.
    store().put_text(META_BUCKET, ident, json.dumps(asdict(meta)))
    return meta


def fetch_source(arxiv_id: str, *, refresh: bool = False, timeout: float = 60.0) -> bytes:
    """Download the raw e-print submission, caching it under :func:`cache_dir`.

    The bytes are returned untouched - they may be a gzipped tarball, a single
    gzipped ``.tex`` file, or occasionally a bare PDF for submissions that had
    no source. :func:`arxivbot.ingest.latex.unpack` sorts that out.
    """
    # Aliased on import: this module already uses EPRINT for the URL template.
    from arxivbot.storage import EPRINT as EPRINT_BUCKET
    from arxivbot.storage import store

    ident = parse_id(arxiv_id)
    if not refresh:
        if cached := store().get(EPRINT_BUCKET, ident):
            return cached

    _throttle()
    try:
        response = httpx.get(
            EPRINT.format(arxiv_id=ident),
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
            follow_redirects=True,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise FetchError(f"could not download source for {ident}: {exc}") from exc

    if not response.content:
        raise FetchError(f"arXiv returned an empty source archive for {ident}")

    store().put(EPRINT_BUCKET, ident, response.content)
    return response.content


def fetch_pdf(arxiv_id: str, *, timeout: float = 60.0) -> bytes:
    """Download the rendered PDF, cached alongside the source.

    Only the reader needs this - extraction works from the LaTeX. It exists so
    a local page can show the paper next to what was extracted from it, served
    from here rather than framed from arxiv.org.
    """
    # Aliased: this module already uses PDF for the URL template.
    from arxivbot.storage import PDF as PDF_BUCKET
    from arxivbot.storage import store

    ident = parse_id(arxiv_id)
    if cached := store().get(PDF_BUCKET, ident):
        return cached

    _throttle()
    try:
        response = httpx.get(
            PDF.format(arxiv_id=ident),
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
            follow_redirects=True,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise FetchError(f"could not download the PDF for {ident}: {exc}") from exc

    if not response.content.startswith(b"%PDF-"):
        raise FetchError(f"arXiv did not return a PDF for {ident}")

    store().put(PDF_BUCKET, ident, response.content)
    return response.content


def load(arxiv_id: str, *, refresh: bool = False) -> tuple[PaperMeta, bytes]:
    """Fetch metadata and source together - the usual entry point."""
    meta = fetch_metadata(arxiv_id)
    return meta, fetch_source(meta.arxiv_id, refresh=refresh)
