"""The paper as laid out has to keep pointing at the paper as written."""

from __future__ import annotations

import pytest

from arxivbot.ingest.fetch import PaperMeta
from arxivbot.ingest.latex import Document, segment
from arxivbot.typeset import macros, typeset

TEX = r"""
\documentclass{article}
\newcommand{\dmodel}{d_{\text{model}}}
\newcommand{\ours}[1]{\textbf{Net-#1}}
\begin{document}
\begin{abstract}We build \ours{A}.\end{abstract}
\section{Method}\label{sec:m}
We use $h=8$ heads -- see \cite{vas} and Eq.~\ref{eq:a}. It has \emph{two parts}, na\"ive.

\begin{equation}\label{eq:a}
y = \dmodel x

\end{equation}
\begin{itemize}\item first \item second \end{itemize}
\begin{table}\caption{Sizes}\begin{tabular}{lc}\hline a & 1 \\ \multicolumn{2}{c}{both} \\ \hline\end{tabular}\end{table}
\section{Broken \unknown{} thing}
An unclosed { group and $math
\end{document}
"""


@pytest.fixture
def doc() -> Document:
    meta = PaperMeta("1", "T", [], "", [], "", "", "")
    return Document(meta=meta, tex=TEX, sections=segment(TEX), files={"main.tex": TEX})


def tokens(blocks):
    for block in blocks:
        if block["t"] == "p":
            yield from block["c"]
        elif block["t"] == "float":
            yield from block["caption"]
            yield from tokens(block["c"])
        elif block["t"] == "list":
            for item in block["items"]:
                yield from tokens(item)
        elif block["t"] == "table":
            for row in block["rows"]:
                for cell in row:
                    yield from cell["c"]


def test_plain_text_is_exactly_as_long_as_its_source(doc):
    """The page cuts a token at a quote's edge by counting characters."""
    plain = [t for t in tokens(typeset(doc)["blocks"]) if t["t"] == "x"]
    assert plain
    for token in plain:
        source = TEX[token["s"] : token["e"]]
        assert len(token["v"]) == len(source)
        assert token["v"].split() == source.split()


def test_structure_survives(doc):
    out = typeset(doc)
    kinds = [b["t"] for b in out["blocks"]]
    assert {"h", "p", "math", "list", "float"} <= set(kinds)
    assert out["labels"]["sec:m"] == "1"
    assert out["labels"]["eq:a"] == "1"
    table = next(b for b in out["blocks"] if b["t"] == "float")["c"][0]
    assert len(table["rows"]) == 2
    assert table["rows"][1][0]["span"] == 2


def test_display_maths_has_no_blank_line_or_label(doc):
    maths = next(b for b in typeset(doc)["blocks"] if b["t"] == "math")
    assert "\n\n" not in maths["v"]
    assert "\\label" not in maths["v"]


def test_the_papers_own_macros_are_collected_and_expanded(doc):
    found = macros(doc)
    assert found["ours"].args == 1
    text = "".join(str(t["v"]) for t in tokens(typeset(doc)["blocks"]))
    assert "Net-A" in text
    assert "na\u00efve" in text


def test_a_macro_defined_as_itself_does_not_recurse():
    meta = PaperMeta("1", "T", [], "", [], "", "", "")
    tex = r"\newcommand{\a}{\b}\newcommand{\b}{\a}\section{S} x \a y"
    doc = Document(meta=meta, tex=tex, sections=segment(tex), files={})
    assert typeset(doc)["blocks"]


def test_both_bibliography_formats_become_names_and_years():
    from arxivbot.typeset import bibliography

    natbib = r"\bibitem[Ho et~al.(2020)Ho, Jain]{ho} Ho. \bibitem{plain} Someone."
    biblatex = (
        r"\entry{roof}{article}{} \name{author}{3}{}{% {{un=0}{% family={Williams}, given={S}}}%"
        r" {{un=0}{% family={Waterman}}}% } \field{year}{2009} \endentry"
    )
    doc = Document(meta=PaperMeta("1", "T", [], ""), tex="", sections=[],
                   files={"a.bbl": natbib, "b.bbl": biblatex})
    found = bibliography(doc)
    assert found["ho"] == "Ho et al., 2020"
    assert found["roof"] == "Williams et al., 2009"
    assert found["plain"].isdigit()


def test_a_figure_defined_as_a_command_is_laid_out_where_it_is_used():
    tex = (
        r"\newcommand{\cows}{\begin{figure}\caption{\label{fig:cows} Two cows.}\end{figure}}"
        "\n\\begin{document}\nSee Figure \\ref{fig:cows}. \\cows And on.\n\\end{document}"
    )
    doc = Document(meta=PaperMeta("1", "T", [], ""), tex=tex, sections=[], files={"m.tex": tex})
    page = typeset(doc)
    assert [b["t"] for b in page["blocks"]] == ["p", "float", "p"]
    assert page["labels"]["fig:cows"] == "1"
    figure = page["blocks"][1]
    assert tex[figure["s"] :].startswith(r"\begin{figure}")


def test_only_the_version_of_a_sentence_that_was_switched_on_is_shown():
    tex = (
        "\\toggletrue{arxiv}\n\\begin{document}\n"
        r"\iftoggle{arxiv}{Long.}{Short.} \iftoggle{icml}{Camera.}{Draft.}"
        "\n\\end{document}"
    )
    doc = Document(meta=PaperMeta("1", "T", [], ""), tex=tex, sections=[], files={"m.tex": tex})
    said = "".join(t["v"] for b in typeset(doc)["blocks"] for t in b["c"])
    assert said.split() == ["Long.", "Draft."]
