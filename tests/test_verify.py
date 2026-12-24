"""Checks on generated code, none of which ask a model anything."""

from __future__ import annotations

import io
import zipfile

import pytest

from arxivbot.export import bundle, config_yaml
from arxivbot.spec import (
    Component, Confidence, Extractor, Hyperparameter, ImplementationSpec, Provenance, Severity,
    Unknown,
)
from arxivbot.synthesize import Decision, header, prompt
from arxivbot.select import pick
from arxivbot.verify import numbers, verify


def where(quote: str) -> Provenance:
    return Provenance(section="Method", quote=quote, char_start=0, char_end=len(quote))


def value(name, val, quote="q", scope=None, symbol=None) -> Hyperparameter:
    return Hyperparameter(
        name=name, value=val, symbol=symbol, applies_to=scope,
        confidence=Confidence.STATED, provenance=where(quote),
    )


@pytest.fixture
def spec() -> ImplementationSpec:
    return ImplementationSpec(
        arxiv_id="1706.03762", title="A Paper",
        extractor=Extractor(model="test", arxivbot_version="0"),
        components=[
            Component(
                name="Attention", role="attends", provenance=where("we attend"),
                hyperparameters=[
                    value("number of heads", "1", scope="Table 2 row 1"),
                    value("number of heads", "8", symbol="h"),
                    value("learning rate", "10^{-4}"),
                    value("warmup steps", "4000"),
                ],
            )
        ],
        unknowns=[
            Unknown(question="Is there a bias?", why_it_matters="shapes",
                    severity=Severity.MINOR, applies_to="Attention"),
            Unknown(question="Is clipping used?", why_it_matters="stability",
                    severity=Severity.MINOR, phase="run"),
            Unknown(question="What is the layer norm epsilon?", why_it_matters="nan",
                    severity=Severity.MINOR, phase="build"),
        ],
    )


@pytest.mark.parametrize(
    "text,expected",
    [("8", 8), ("3e-4", 3e-4), ("$10^{-9}$", 1e-9), ("32{,}000", 32000),
     ("5 \\times 10^{-5}", 5e-5), ("0.1", 0.1), ("10\\%", 0.1)],
)
def test_numbers_are_read_the_way_papers_write_them(text, expected):
    assert any(abs(n - expected) < 1e-15 for n in numbers(text))


CODE = '''import torch
heads: int = 8  # Method
learning_rate = 1e-4
x = torch.zeros(1, 1)
eps = 1e-6
# TODO(paper-silent): Is there a bias?
bias = False
y = undefined_thing
'''


def test_values_are_traced_and_strays_reported(spec):
    out = verify(CODE, spec, ["Attention"])
    assert out.parses
    assert {(t.line, t.value) for t in out.traced} == {(2, "8"), (3, "10^{-4}")}
    assert [l.line for l in out.loose] == [5]
    assert out.gaps == [6]
    assert [u["name"] for u in out.undefined] == ["undefined_thing"]
    assert [u["name"] for u in out.unused] == ["warmup steps"]


def test_a_bare_one_is_not_credited_to_an_ablation_row(spec):
    assert not verify("heads = 8\nx = f(1, dim=1)\nf = x", spec, ["Attention"]).traced[1:]


def test_code_that_does_not_parse_says_where(spec):
    out = verify("a = 1\ndef f(:\n", spec)
    assert not out.parses and out.error_line == 2


def test_fences_do_not_shift_line_numbers(spec):
    assert verify("```python\nheads = 8\n```", spec).traced[0].line == 1


def test_a_decision_leaves_the_open_list_and_reaches_the_prompt(spec):
    chosen = pick(spec, ["Attention"])
    made = [Decision("Is there a bias?", "no bias")]
    text = prompt(spec, chosen, [], "Attention", decisions=made)
    assert "do this: no bias" in text
    assert "Write no TODO(paper-silent) markers" in text
    assert "Decided by you" in header(spec, chosen, [], made)


def test_gaps_about_other_things_stay_out_of_a_request(spec):
    asked = [u.question for u in pick(spec, ["Attention"]).unknowns]
    assert asked == ["Is there a bias?"]


def test_the_export_holds_what_it_says(spec):
    name, data = bundle(
        spec, {"Attention": "```python\nx = 1\n```", "attention": "x = 2"},
        [Decision("Is there a bias?", "no bias", "smaller")],
    )
    archive = zipfile.ZipFile(io.BytesIO(data))
    files = {n.split("/", 1)[1]: archive.read(n).decode() for n in archive.namelist()}
    assert name == "a_paper.zip"
    assert files["attention.py"] == "x = 1\n" and files["attention_2.py"] == "x = 2\n"
    assert "no bias" in files["DECISIONS.md"] and "smaller" in files["DECISIONS.md"]
    assert ImplementationSpec.model_validate_json(files["spec.json"]).title == "A Paper"


def test_a_file_name_cannot_leave_the_archive(spec):
    _, data = bundle(spec, {"../../etc/passwd": "x = 1"}, [])
    assert all(".." not in n for n in zipfile.ZipFile(io.BytesIO(data)).namelist())


def test_config_keeps_ablation_rows_apart(spec):
    text = config_yaml(spec)
    main, variants = text.split("attention_variants:")
    assert "number_of_heads: 8" in main and "number_of_heads: 1" in variants
    assert "learning_rate: 0.0001" in main


def test_a_power_is_one_number_and_not_its_base():
    from arxivbot.verify import numbers

    assert numbers("$2^{24}$") == {2.0**24}
    assert numbers("10^{-9}") == {1e-9}
    assert numbers("2^{16} tokens, 4 GPUs") == {65536.0, 4.0}


def test_no_decision_is_credited_to_a_reader_who_made_none(monkeypatch):
    from arxivbot import synthesize
    from arxivbot.select import Selection

    monkeypatch.setattr(synthesize, "stream", lambda *a, **k: iter(["x = 1\n  # CHO", "ICE: zeros\ny = 2"]))
    monkeypatch.setattr(synthesize, "header", lambda *a, **k: "# head")
    monkeypatch.setattr(synthesize, "prompt", lambda *a, **k: "")
    out = "".join(synthesize.generate(None, Selection(""), [], ""))
    assert "CHOICE" not in out
    assert out.endswith("x = 1\n  # TODO(paper-silent): zeros\ny = 2")


def test_a_power_written_in_code_is_read_as_the_number_it_makes():
    from arxivbot.verify import _literals
    import ast

    found = _literals(ast.parse("a = 2**24\nb = -3\nc = 10 ** x"))
    assert {n for _, n, _ in found} == {2.0**24, 3.0, 10.0}


def test_a_failed_file_goes_back_with_its_error_and_without_its_header(monkeypatch):
    from arxivbot import synthesize
    from arxivbot.select import Selection

    asked = []
    monkeypatch.setattr(synthesize, "stream", lambda body, **k: asked.append(body) or iter(["y"]))
    monkeypatch.setattr(synthesize, "header", lambda *a, **k: "# head")
    monkeypatch.setattr(synthesize, "prompt", lambda *a, **k: "THE PAPER")
    broken = synthesize.Broken("# head\n#\n\nimport torch\nx = 1", "RuntimeError: shapes")
    "".join(synthesize.generate(None, Selection(""), [], "", broken=broken))
    assert asked[0].startswith("THE PAPER")
    assert "# head" not in asked[0]
    assert "import torch" in asked[0] and "RuntimeError: shapes" in asked[0]
