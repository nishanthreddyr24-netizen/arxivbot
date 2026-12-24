"""Evidence: what the model is asked to show, and how it is checked.

The passes that read a paper are in :mod:`arxivbot.pipeline`. This is the part
they all rely on.

**Quotes are verified, not trusted.** The model returns the sentence it is
relying on, and this module finds that sentence in the source itself to derive
the character offsets. A quote that cannot be found did not come from the
paper, and the claim resting on it is demoted rather than recorded as fact.
That check costs nothing and catches the failure mode that matters most here.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from functools import lru_cache

from pydantic import BaseModel, Field

from arxivbot.ingest.latex import Document
from arxivbot.spec import Modality, NormPosition, Ordering, Regime, Severity

SYSTEM = """You extract implementation details from machine learning papers.

Rules you must follow:
- Report only what the paper says. Never invent a value the paper does not give.
- When you mark something as stated, quote the sentence from the paper verbatim.
  The quote is checked against the source; a quote that cannot be found is
  discarded along with the claim it supports.
- If the paper does not specify something, say so. Omissions are the most
  valuable thing you can report - do not paper over them with what is typical.
- Use the paper's own names for things.
- The text is LaTeX. Ignore markup; read the content."""


# Shortest quote accepted as provenance, measured after markup is stripped.
MIN_QUOTE_CHARS = 12


# ------------------------------------------------------- call-level models ----
# Deliberately small and flat. Each is one narrow question, and none of them
# asks the model for a character offset - those are computed here.


class RawTensor(BaseModel):
    name: str
    shape: list[str] = Field(
        default_factory=list, description="Symbolic dimensions, e.g. batch, seq, d_model"
    )
    description: str | None = None


class RawEquation(BaseModel):
    latex: str = Field(description="The equation in LaTeX, as the paper writes it")
    description: str = Field(description="What it computes, one sentence")
    quote: str | None = Field(
        default=None, description="Verbatim sentence from the paper introducing it"
    )


class RawAssumptions(BaseModel):
    """The assumption axes, as the model must answer them.

    Deliberately separate from :class:`Assumptions`: the stored model gives
    every axis a default so old specs still load, and those same defaults let
    the model skip the question entirely.
    """

    modality: Modality = Field(
        default=Modality.UNSPECIFIED,
        description="What this component expects to be handed",
    )
    ordering: Ordering = Field(
        default=Ordering.UNSPECIFIED,
        description="Whether reordering the input changes the output",
    )
    regime: Regime = Field(
        default=Regime.UNSPECIFIED,
        description="The training setting it was designed inside",
    )
    norm_position: NormPosition = Field(
        default=NormPosition.UNSPECIFIED,
        description="Normalisation relative to the residual branch",
    )

    # Pydantic defaults keep the fallback path constructible, but the schema
    # sent to the model lists every axis as required, so it cannot skip them.
    model_config = {"json_schema_extra": {"required": ["modality", "ordering", "regime", "norm_position"]}}


class RawUnknown(BaseModel):
    question: str = Field(description="What the paper fails to specify")
    why_it_matters: str = Field(description="What a wrong choice here would do")
    severity: Severity
    conventional_default: str | None = Field(
        default=None, description="What the literature usually does, if anything"
    )
    applies_to: str | None = None
    phase: str | None = None


# ------------------------------------------------------------- provenance ----


_COMMAND_RE = re.compile(r"\\[a-zA-Z]+\*?")

# Markup a reader does not see, and so does not reproduce when quoting.
_MARKUP = frozenset("${}~^_&")

# Commands whose argument is invisible in the rendered paper too. A citation
# sits in the middle of a sentence, and leaving its key behind turns
# "dropout \citep{srivastava14a} to the output" into text no quote can match.
_DROP_ARGUMENT = frozenset(
    """cite citep citet citealp citealt citeyear nocite label ref eqref cref
    autoref pageref footnote url href""".split()
)


@lru_cache(maxsize=8)
def _strip_markup(text: str) -> tuple[str, tuple[int, ...]]:
    """Reduce LaTeX to readable characters, keeping a map back to the source.

    ``map[i]`` is the offset in ``text`` that produced normalised character
    ``i``, which is what lets a match in the stripped text be reported as a
    span in the original.
    """
    chars: list[str] = []
    offsets: list[int] = []
    i, n = 0, len(text)

    while i < n:
        char = text[i]
        if char == "\\":
            if match := _COMMAND_RE.match(text, i):
                i = match.end()  # \textbf, \frac, ... carry no read text
                if match.group(0).lstrip("\\").rstrip("*") in _DROP_ARGUMENT:
                    j = i
                    while j < n and text[j] in " \t":
                        j += 1
                    if j < n and text[j] == "[":  # optional \citep[see]{...}
                        depth = 1
                        j += 1
                        while j < n and depth:
                            depth += {"[": 1, "]": -1}.get(text[j], 0)
                            j += 1
                    if j < n and text[j] == "{":
                        depth = 1
                        j += 1
                        while j < n and depth:
                            depth += {"{": 1, "}": -1}.get(text[j], 0)
                            j += 1
                        i = j
            else:
                i += 1
            continue
        if char in _MARKUP:
            i += 1
            continue
        if char.isspace():
            # Dropped entirely, not collapsed. LaTeX spaces where it likes and
            # maths carries none at all: the source writes `$d_{model}=512$`
            # while a reader quotes "d_model = 512". Comparing without any
            # whitespace is what makes those the same string.
            i += 1
            continue
        chars.append(char.lower())
        offsets.append(i)
        i += 1

    return "".join(chars), tuple(offsets)


def locate(tex: str, quote: str | None) -> tuple[int, int] | None:
    """Find ``quote`` in the source, seeing through LaTeX markup.

    A model reads ``$d_k = 64$`` and quotes it as "d_k = 64", which no literal
    search will find. Both sides are stripped of markup, case and whitespace
    before comparison, and the match is mapped back to real offsets.

    This is the check that separates a claim grounded in the paper from one
    the model made up, so it must not reject quotes that are genuinely there:
    a false rejection demotes a correct claim and makes the output look less
    trustworthy than it is.
    """
    if not quote or not quote.strip():
        return None

    needle, _ = _strip_markup(quote)
    needle = needle.strip()
    if not needle:
        return None

    # A short quote proves nothing: "h=8" occurs in thousands of papers, so
    # finding it says only that the string is common, not that this paper
    # backs the claim. The floor applies before the exact-match path too -
    # guarding only the fuzzy path let trivial quotes through by coincidence.
    #
    # A table row is the exception. `dim & $4096$ \\` is nine characters once
    # stripped and is still an exact address: it has a label, a value and a
    # column separator, and it must appear as written. Rejecting those threw
    # out the hyperparameter table of every paper that has one.
    if len(needle) < MIN_QUOTE_CHARS:
        return _table_row(tex, quote)

    if (index := tex.find(quote)) != -1:
        return index, index + len(quote)

    haystack, offsets = _strip_markup(tex)
    if not offsets:
        return None

    position = haystack.find(needle)
    if position == -1:
        return None

    end = min(position + len(needle) - 1, len(offsets) - 1)
    return offsets[position], offsets[end] + 1


_ROW_BREAK = re.compile(r"\\\\|\\(?:hline|toprule|midrule|bottomrule|cline)")


def _table_row(tex: str, quote: str) -> tuple[int, int] | None:
    """A whole row of a table: a label and its value, and nothing else.

    Quoted either as LaTeX or as it reads on the page - "dim 4096" - so the
    match is made with the markup off and then held to a stricter standard
    than a sentence is. What was matched has to be one complete row, starting
    where a row starts and ending where it ends. "h=8" in a sentence is still
    a coincidence, and is still refused.
    """
    needle, _ = _strip_markup(quote)
    if len(needle) < 3 or not re.search(r"[a-z]", needle) or not re.search(r"\d", needle):
        return None
    haystack, offsets = _strip_markup(tex)
    at = haystack.find(needle)
    while at != -1:
        start, end = offsets[at], offsets[at + len(needle) - 1] + 1
        tail = tex[end : end + 40].lstrip(" \t\n$}")
        head = _ROW_BREAK.split(tex[max(0, start - 200) : start])
        starts_row = len(head) > 1 and not _strip_markup(head[-1])[0]
        if "&" in tex[start:end] and tail.startswith("\\\\") and starts_row:
            return start, end
        at = haystack.find(needle, at + 1)
    return None


@dataclass(slots=True)
class Report:
    """What happened during an extraction, for the user and for debugging."""

    calls: int = 0
    verified_quotes: int = 0
    rejected_quotes: int = 0
    demoted: list[str] = field(default_factory=list)
    """Claims marked stated whose quote was not found in the paper."""

    recovered: list[str] = field(default_factory=list)
    """Components the first pass missed and the second pass found."""

    rejected: list[str] = field(default_factory=list)
    """Proposals consolidation judged not to be implementable units."""

    refuted_gaps: list[str] = field(default_factory=list)
    """Gaps withdrawn because the answer was found elsewhere in the paper."""

    gaps_read: bool = True
    """False when the gap pass could not run at all.

    Without this an empty `unknowns` is ambiguous: it means either that the
    paper specifies everything or that the provider refused the call. A
    corpus run hit a quota mid-way and recorded "0 gaps" for both, which is
    the project's cardinal failure - a failure that looks like a result."""

    gaps_unchecked: int = 0
    """Gaps proposed but never challenged, and so never published."""

    warnings: list[str] = field(default_factory=list)

    @property
    def quote_accuracy(self) -> float | None:
        total = self.verified_quotes + self.rejected_quotes
        return self.verified_quotes / total if total else None


_REPO_RE = re.compile(
    r"https?://(?:www\.)?(?:github\.com|gitlab\.com|bitbucket\.org)/"
    r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",
)


def official_repo(doc: Document) -> str | None:
    """The implementation URL the paper prints, found by reading it.

    A model asked for this will sometimes supply the repository the paper
    *ought* to have. A regular expression can only return a string that is
    actually in the source.
    """
    for match in _REPO_RE.finditer(doc.tex):
        url = match.group(0).rstrip(".,);")
        if not url.endswith((".sty", ".cls")):
            return url
    return None


def _canonical(name: str) -> str:
    """A name reduced to what two spellings of the same thing share.

    Runs disagree on wording - Embeddings, Embeddings and Softmax, Softmax -
    and three names for one component is three components as far as anything
    downstream can tell.
    """
    text = re.sub(r"[^a-z0-9 ]+", " ", name.lower())
    words = [w for w in text.split() if w not in _NAME_NOISE]
    return " ".join(sorted(w.rstrip("s") for w in words))


_NAME_NOISE = frozenset(
    "the a an of and or for to in on with its module layer block component "
    "mechanism function networks network".split()
)


# --------------------------------------------------------- gap refutation ----

# Words that carry no retrieval signal. Most are the scaffolding of a question
# about absence - "what exact value is specified" - and matching on them pulls
# back the whole paper.
_GAP_STOP = frozenset(
    """a an the is are was were be been being of for to in on by with and or
    not does do did what which how when where many much any their its it this
    that from at as if then than used use using specified stated state states
    paper authors report reported given unclear unspecified whether exact
    specific precise other each both such during across between within same
    different""".split()
)

# A term found this often is a theme of the paper, not a locator for one fact.
# Terms below it are still weighted down by how common they are, so the cutoff
# only has to catch the hopeless ones.
_TOO_COMMON = 120

# How far apart two matches can be and still describe the same passage.
_CLUSTER = 400
_WINDOW = 500
_MAX_PASSAGES = 6


def _gap_terms(question: str, applies_to: str | None) -> list[str]:
    words = re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", f"{question} {applies_to or ''}")
    terms, seen = [], set()
    for word in words:
        lower = word.lower()
        if lower in _GAP_STOP or lower in seen or len(lower) < 4:
            continue
        seen.add(lower)
        terms.append(lower)
    return terms


def _passages(doc: Document, terms: list[str]) -> list[tuple[str, str]]:
    """Windows from anywhere in the paper where several terms occur together.

    The gap pass only ever sees the method and the appendix, which is why it
    reports hyperparameters as unspecified when they are sitting in the
    experiments section. This searches the whole document, bibliography
    excluded, so a gap can be refuted by the part of the paper that answers it.
    """
    tex = doc.tex

    def in_bibliography(offset: int) -> bool:
        # Skipped, but only the span itself: the appendix usually sits after
        # the reference list, and that is exactly where the hyperparameter
        # tables that refute a gap tend to be.
        return 0 <= doc.bib_start <= offset < doc.bib_end

    hits: list[tuple[int, str]] = []
    weight: dict[str, float] = {}
    for term in terms:
        found = [
            m.start()
            for m in re.finditer(re.escape(term), tex, re.I)
            if not in_bibliography(m.start())
        ]
        # A term in every other paragraph locates nothing.
        if not found or len(found) > _TOO_COMMON:
            continue
        # "activation" appears everywhere in a deep learning paper and
        # "warmup" appears where the answer is. Ranking on the count of
        # distinct terms treats those two alike, which is how a window
        # holding four vague words outranked the one holding the number.
        weight[term] = 1.0 / math.log(2 + len(found))
        hits.extend((offset, term) for offset in found)

    if not hits:
        return []
    hits.sort()

    clusters: list[list[tuple[int, str]]] = [[hits[0]]]
    for hit in hits[1:]:
        if hit[0] - clusters[-1][-1][0] <= _CLUSTER:
            clusters[-1].append(hit)
        else:
            clusters.append([hit])

    # Distinct terms, each worth what it is worth: a window holding one rare
    # term beats one holding three ubiquitous ones.
    clusters.sort(
        key=lambda c: (sum(weight[t] for t in {t for _, t in c}), len(c)),
        reverse=True,
    )

    passages = []
    for cluster in clusters[:_MAX_PASSAGES]:
        start = max(0, cluster[0][0] - _WINDOW)
        end = min(len(tex), cluster[-1][0] + _WINDOW)
        passages.append((_section_at(doc, cluster[0][0]), tex[start:end]))

    titled = _section_titled(doc, terms)
    if titled is not None:
        passages.insert(0, titled)
    return passages


def _section_titled(doc: Document, terms: list[str]) -> tuple[str, str] | None:
    """The section whose heading answers the question, if a paper has one.

    Papers routinely name a section after the very thing a gap asks about -
    LoRA has "Which Weight Matrices in Transformer Should We Apply LoRA to?".
    Offsets alone miss it when the answer sits a paragraph past the nearest
    keyword, and widening the window to reach it would bloat every other
    lookup. A heading is the cheaper and more structural signal.
    """
    wanted = set(terms)
    best, score = None, 0
    for section in doc.sections:
        words = {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", section.title)}
        overlap = len(words & wanted)
        if overlap > score and overlap >= 2:
            best, score = section, overlap
    if best is None:
        return None
    return best.title, doc.content(best)[: _WINDOW * 4]


def _section_at(doc: Document, offset: int) -> str:
    title = ""
    for section in doc.sections:
        if section.start <= offset:
            title = section.title
        else:
            break
    return title or doc.meta.title
