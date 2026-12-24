"""Quote verification is the hallucination check, so it gets tested hard.

Nothing here calls a model. These cover the deterministic half of extraction:
finding a claimed quote in the source, and demoting claims when it is absent.
"""

from __future__ import annotations

import pytest

from arxivbot.extract import Report, locate
from arxivbot.ingest.fetch import PaperMeta
from arxivbot.ingest.latex import Document, segment
from arxivbot.pipeline import RawSetting, _setting, supports
from arxivbot.spec import Confidence

SOURCE = r"""
\section{Model Architecture}
In this work we employ $h=8$ parallel attention layers, or heads. For each of
these we use $d_k=d_v=d_{\text{model}}/h=64$. We apply dropout
\citep{JMLR:v15:srivastava14a} to the output of each sub-layer, before it is
added to the sub-layer input. The inner-layer has dimensionality $d_{ff}=2048$.
"""


class TestFindingRealQuotes:
    """A quote the model copied correctly must be found, or correct claims
    get demoted and the output looks less trustworthy than it is."""

    @pytest.mark.parametrize(
        "quote",
        [
            "we employ h = 8 parallel attention layers",
            "we employ $h=8$ parallel attention layers",  # verbatim LaTeX
            "We apply dropout to the output of each sub-layer",  # citation elided
            "the inner-layer has dimensionality d_ff = 2048",
            "WE EMPLOY H = 8 PARALLEL ATTENTION LAYERS",  # case differs
        ],
    )
    def test_quote_is_located(self, quote):
        assert locate(SOURCE, quote) is not None

    def test_span_points_at_the_real_text(self):
        start, end = locate(SOURCE, "the inner-layer has dimensionality d_ff = 2048")
        assert "inner-layer" in SOURCE[start:end]
        assert "2048" in SOURCE[start:end]

    def test_line_wrapped_quote_is_located(self):
        # LaTeX wraps wherever it likes; the model quotes one flowing sentence.
        assert locate(SOURCE, "before it is added to the sub-layer input") is not None


class TestRejectingInventedQuotes:
    @pytest.mark.parametrize(
        "quote",
        [
            "we used a batch size of 9999 and a magic constant",
            "weights are initialised with orthogonal initialisation",
            "We apply dropout to the input of each sub-layer",  # output -> input
            "we employ h = 16 parallel attention layers",  # 8 -> 16
        ],
    )
    def test_quote_is_rejected(self, quote):
        assert locate(SOURCE, quote) is None

    @pytest.mark.parametrize("quote", ["", "   ", None, "the"])
    def test_empty_or_trivial_quotes_are_rejected(self, quote):
        assert locate(SOURCE, quote) is None

    def test_short_quotes_are_rejected(self):
        # Without whitespace, a few characters would match almost anything.
        assert locate(SOURCE, "h=8") is None


def doc_of(tex: str) -> Document:
    meta = PaperMeta(arxiv_id="0000.00000", title="T", authors=[], abstract="")
    return Document(meta=meta, tex=tex, sections=segment(tex))


def setting(name: str, value: str, quote: str) -> RawSetting:
    return RawSetting(name=name, value=value, quote=quote, phase="architecture")


class TestDemotion:
    def test_unverifiable_claim_is_demoted(self):
        report = Report()
        hp = _setting(
            setting("warmup_steps", "4000", "we warmed up over the first 4000 steps"),
            doc_of(SOURCE),
            report,
        )
        # The quote is not in SOURCE, so the claim about the paper is dropped
        # and the value is kept.
        assert hp.confidence is Confidence.GUESS
        assert hp.provenance is None
        assert hp.value == "4000"
        assert report.demoted == ["warmup_steps"]

    def test_verifiable_claim_survives(self):
        report = Report()
        hp = _setting(
            setting("heads", "8", "we employ h = 8 parallel attention layers"),
            doc_of(SOURCE),
            report,
        )
        assert hp.confidence is Confidence.STATED
        assert hp.provenance.section == "Model Architecture"
        assert report.quote_accuracy == 1.0

    def test_a_real_sentence_cited_for_the_wrong_number_is_not_stated(self):
        """The sentence exists; it just does not say sixteen."""
        hp = _setting(
            setting("heads", "16", "we employ h = 8 parallel attention layers"),
            doc_of(SOURCE),
            Report(),
        )
        assert hp.confidence is Confidence.DERIVED

    def test_the_stored_quote_is_the_papers_text(self):
        hp = _setting(
            setting("d_ff", "2048", "the inner-layer has dimensionality d_ff = 2048"),
            doc_of(SOURCE),
            Report(),
        )
        assert "$d_{ff}=2048" in hp.provenance.quote

    def test_accuracy_is_none_when_nothing_was_checked(self):
        assert Report().quote_accuracy is None


class TestSupports:
    @pytest.mark.parametrize(
        "quote,value",
        [
            ("dropout of $P_{drop}=0.1$", "0.1"),
            ("a vocabulary of 32{,}000 tokens", "32,000"),
            ("we use the Adam optimizer", "Adam"),
            (r"$\epsilon=10^{-9}$", "10^{-9}"),
        ],
    )
    def test_value_in_quote(self, quote, value):
        assert supports(quote, value)

    @pytest.mark.parametrize(
        "quote,value",
        [("dropout of 0.1", "0.3"), ("we use SGD", "Adam"), ("8 heads", "64")],
    )
    def test_value_not_in_quote(self, quote, value):
        assert not supports(quote, value)


TABLE = r"""
\begin{tabular}{lr}
\toprule
\texttt{dim} & $4096$ \\
\texttt{n\_layers} & $32$ \\
\bottomrule
\end{tabular}
We set dim 4096 in passing, and the model has h=8 heads.
"""


class TestTableRows:
    """Hyperparameter tables are short rows, and short quotes are refused by
    default. A complete row is an address; a fragment is a coincidence."""

    @pytest.mark.parametrize("quote", ["dim 4096", r"\texttt{dim} & $4096$ \\", "n_layers 32"])
    def test_a_whole_row_is_located(self, quote):
        start, end = locate(TABLE, quote)
        assert "&" in TABLE[start:end]

    @pytest.mark.parametrize("quote", ["dim 409", "layers 32", "h=8", "32", "dim 32"])
    def test_a_fragment_is_not(self, quote):
        assert locate(TABLE, quote) is None


class TestPieces:
    """A quote stitched from two real sentences is still evidence, one at a time."""

    TEX = (
        r"\section{Data} We trained on the standard WMT 2014 English-German dataset. "
        r"Sentences were encoded using byte-pair encoding \citep{bpe}, which has a shared "
        r"vocabulary of about 37000 tokens. We use eight heads and a width of 128."
    )

    def _cite(self, quote, **kwargs):
        from arxivbot.ingest.fetch import PaperMeta
        from arxivbot.ingest.latex import Document, segment
        from arxivbot.pipeline import _cite

        meta = PaperMeta("1", "T", [], "")
        doc = Document(meta=meta, tex=self.TEX, sections=segment(self.TEX), files={})
        return _cite(doc, quote, **kwargs)

    def test_an_ellipsis_does_not_lose_the_sentence(self):
        found = self._cite(
            "We trained on the standard WMT 2014 English-German dataset. ... It was made up here entirely."
        )
        assert found.quote == "We trained on the standard WMT 2014 English-German dataset."

    def test_a_rewritten_citation_does_not_lose_the_value(self):
        found = self._cite(
            "Sentences were encoded using byte-pair encoding [38], which has a shared "
            "vocabulary of about 37000 tokens.",
            prefer="37000",
        )
        assert "37000" in found.quote and "Sentences" not in found.quote

    def test_an_invented_quote_is_still_refused(self):
        assert self._cite("We trained for six weeks. On a large pod of accelerators in a barn.") is None

    def test_a_short_piece_is_not_enough(self):
        assert self._cite("We trained on ... a completely different set of sentences than those") is None

    def test_a_number_inside_another_number_does_not_count(self):
        from arxivbot.pipeline import supports

        assert not supports("a width of 128", "8")
        assert supports("We use eight heads", "8")
        assert supports("heads & $8$ & 64", "64")
