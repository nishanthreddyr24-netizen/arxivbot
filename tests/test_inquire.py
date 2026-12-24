"""Answers and audits: nothing the model says survives without its evidence."""

from __future__ import annotations

import pytest

import arxivbot.inquire as inquire
from arxivbot.ingest.fetch import PaperMeta
from arxivbot.ingest.latex import Document, segment
from arxivbot.inquire import (
    Point, RawFinding, RawFindings, RawGapFindings, Reply, Standing, ask, audit,
)
from arxivbot.llm import LLMConfig, LLMError
from test_verify import spec  # noqa: F401 - a fixture

TEX = r"\section{Method} We train for exactly twelve epochs with a batch size of 64."
CONFIG = LLMConfig(provider="gemini", api_key="unused")


@pytest.fixture
def doc():
    meta = PaperMeta("1", "T", [], "", [], "", "", "")
    return Document(meta=meta, tex=TEX, sections=segment(TEX), files={})


def answers(monkeypatch, by_schema):
    def fake(prompt, schema, **_):
        found = by_schema[schema]
        if isinstance(found, Exception):
            raise found
        return found

    monkeypatch.setattr(inquire, "complete_json", fake)


def test_a_point_whose_quote_is_not_in_the_paper_is_dropped(doc, monkeypatch):
    answers(monkeypatch, {Reply: Reply(stated=True, points=[
        Point(text="Twelve.", quote="We train for exactly twelve epochs"),
        Point(text="On TPUs.", quote="We trained on a pod of TPU devices"),
    ])})
    out = ask(doc, "How long?", config=CONFIG)
    assert out["stated"] and [p["text"] for p in out["points"]] == ["Twelve."]
    assert out["dropped"] == 1


def test_an_answer_with_no_evidence_left_is_not_an_answer(doc, monkeypatch):
    answers(monkeypatch, {Reply: Reply(stated=True, points=[
        Point(text="On TPUs.", quote="We trained on a pod of TPU devices")])})
    out = ask(doc, "On what?", config=CONFIG)
    assert not out["stated"] and not out["points"] and out["silent_on"]


def finding(number, verdict, code=None, lacking=None):
    return RawFinding(number=number, verdict=verdict, code=code, lacking=lacking, note="n")


def run(spec, monkeypatch, items):  # noqa: F811
    answers(monkeypatch, {RawFindings: RawFindings(items=items), RawGapFindings: RawGapFindings()})
    return audit(spec, "heads = 8\nlr = 0.1\n", config=CONFIG)


def test_an_accusation_has_to_point_at_a_real_line(spec, monkeypatch):  # noqa: F811
    out = run(spec, monkeypatch, [
        finding(1, Standing.MATCHES, "heads = 8"),
        finding(2, Standing.CONTRADICTS, "lr = 0.1"),
        finding(3, Standing.CONTRADICTS, "warmup = 7"),
    ])
    assert out["counts"] == {"contradicts": 1, "matches": 1, "absent": 1, "unchecked": 0}
    assert out["findings"][0]["line"] == 2


def test_ablation_rows_are_not_held_against_the_code(spec, monkeypatch):  # noqa: F811
    out = run(spec, monkeypatch, [])
    assert not any("Table 2" in f["claim"] for f in out["findings"])


def test_a_statement_the_model_skipped_is_unchecked_not_passed(spec, monkeypatch):  # noqa: F811
    assert run(spec, monkeypatch, [])["counts"]["unchecked"] == 3


def test_a_failed_call_is_reported_as_unchecked(spec, monkeypatch):  # noqa: F811
    answers(monkeypatch, {RawFindings: LLMError("no"), RawGapFindings: LLMError("no")})
    out = audit(spec, "heads = 8\n", config=CONFIG)
    assert out["counts"]["unchecked"] == 3 and out["silent"] == []
