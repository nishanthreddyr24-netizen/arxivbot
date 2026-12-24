"""The HTTP edge: what the browser is told when the request is wrong.

A 500 says the server broke. For `not-a-real-id` nothing broke - the string
was never an arXiv id - and four endpoints were answering 500 anyway, so the
page showed "request failed (500)" and the reader had no way to know the typo
was theirs to fix.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "api"))

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def client():
    import index

    return TestClient(index.app)


# Every endpoint that takes a paper identifier.
ID_ROUTES = [
    ("/api/paper", {"id": "not-a-real-id"}),
    ("/api/spec", {"id": "not-a-real-id"}),
    ("/api/components", {"id": "not-a-real-id"}),
    ("/api/ask", {"id": "not-a-real-id", "q": "anything"}),
    ("/api/generate", {"id": "not-a-real-id", "q": "anything"}),
    (
        "/api/merge",
        {"host": "not-a-real-id", "donor": "1512.03385", "component": "x"},
    ),
]


@pytest.mark.parametrize("route,params", ID_ROUTES)
def test_an_unparseable_id_is_the_callers_mistake(client, route, params):
    """4xx, never 5xx: the id is wrong, not the server."""
    response = client.get(route, params=params)
    assert 400 <= response.status_code < 500, (
        f"{route} answered {response.status_code} for an id that is not an "
        f"arXiv id, which tells the reader the server is broken"
    )


def test_the_reason_is_in_the_body(client):
    """"request failed (500)" taught nobody anything; the id should be named."""
    response = client.get("/api/components", params={"id": "not-a-real-id"})
    assert response.status_code == 400
    assert "not-a-real-id" in str(response.json()["detail"])


def test_starting_an_extraction_on_a_bad_id_is_also_a_400(client):
    response = client.post("/api/extract", json={"paper": "not-a-real-id"})
    assert response.status_code == 400


def test_a_well_formed_id_with_nothing_stored_is_a_404(client):
    """A 400 must not swallow the different case of 'valid, but unknown'."""
    response = client.get("/api/components", params={"id": "9999.99999"})
    assert response.status_code == 404


POST_ROUTES = [
    ("/api/generate", {"parts": ["x"]}),
    ("/api/verify", {"code": "x = 1"}),
    ("/api/audit", {"code": "x = 1  # long enough to read"}),
    ("/api/export", {}),
    ("/api/question", {"question": "what is it?"}),
]


@pytest.mark.parametrize("route,body", POST_ROUTES)
def test_a_paper_nobody_has_read_is_a_404(client, route, body):
    response = client.post(route, json={"id": "1706.03762", **body})
    assert response.status_code == 404


@pytest.mark.parametrize("route,body", POST_ROUTES)
def test_a_mistyped_id_is_a_400_on_every_post(client, route, body):
    assert client.post(route, json={"id": "nope", **body}).status_code == 400


def test_a_reading_reports_what_it_has_found_so_far(client):
    import index

    job = index.Job(paper="1")
    job.heard("stage", {"stage": "fill"})
    job.heard("parts", {"parts": [{"name": "A", "role": "r"}, {"name": "B", "role": "r"}]})
    job.heard("filled", {"names": ["B"]})
    job.heard("swept", {"found": 7})
    job.heard("challenged", {"question": "q?", "stands": False})
    seen = client.get("/api/job", params={"id": index._track(job)}).json()
    assert [p["done"] for p in seen["parts"]] == [False, True]
    assert (seen["stage"], seen["values"], seen["gaps"][0]["stands"]) == ("fill", 7, False)


def test_a_second_reader_joins_the_reading_under_way(client, monkeypatch):
    import index

    monkeypatch.setenv("GEMINI_API_KEY", "unused")
    monkeypatch.setattr(index, "_work", lambda job, request: None)
    monkeypatch.setattr(index, "JOBS", {})
    monkeypatch.setattr(index, "_already_read", lambda ident: None)
    first = client.post("/api/extract", json={"paper": "1706.03762"}).json()["job"]
    again = client.post("/api/extract", json={"paper": "arxiv.org/abs/1706.03762"}).json()["job"]
    assert first == again


def test_the_demo_never_spends(client, monkeypatch):
    import index

    monkeypatch.setattr(index, "DEMO", True)
    monkeypatch.setattr(index, "_already_read", lambda ident: None)
    assert client.post("/api/extract", json={"paper": "1706.03762"}).status_code == 403
    assert index.model_config().cache_only


def test_evidence_positions_run_from_first_to_last():
    from api.index import _evidence_at

    class Spec:
        def model_dump(self, mode):
            return {
                "components": [{"provenance": {"char_start": 500}}, {"provenance": {"char_start": 1000}}],
                "training": {"provenance": {"char_start": 250}, "note": None},
            }

    assert _evidence_at(Spec()) == [0.25, 0.5, 1.0]


def test_evidence_positions_of_a_paper_with_none():
    from api.index import _evidence_at

    class Spec:
        def model_dump(self, mode):
            return {"components": []}

    assert _evidence_at(Spec()) == []


def _lines(response):
    import json

    return [json.loads(line) for line in response.text.strip().split("\n")]


def test_a_reading_is_reported_down_the_request_that_started_it(client, monkeypatch):
    """Two requests can reach two machines, and the second knows of no job."""
    import index

    def work(job, request):
        job.title = "T"
        job.heard("swept", {"found": 3})
        job.state = job.stage = "done"

    monkeypatch.setenv("GEMINI_API_KEY", "unused")
    monkeypatch.setattr(index, "_work", work)
    monkeypatch.setattr(index, "_already_read", lambda ident: None)
    last = _lines(client.post("/api/read", json={"paper": "1706.03762"}))[-1]
    assert (last["state"], last["title"], last["values"]) == ("done", "T", 3)


def test_a_reading_that_fails_says_so_on_its_last_line(client, monkeypatch):
    import index

    def work(job, request):
        job.state, job.error = "error", "no source"

    monkeypatch.setenv("GEMINI_API_KEY", "unused")
    monkeypatch.setattr(index, "_work", work)
    monkeypatch.setattr(index, "_already_read", lambda ident: None)
    assert _lines(client.post("/api/read", json={"paper": "1706.03762"}))[-1]["error"] == "no source"


def test_a_refusal_to_read_is_a_status_and_not_a_line(client, monkeypatch):
    import index

    monkeypatch.setattr(index, "DEMO", True)
    monkeypatch.setattr(index, "_already_read", lambda ident: None)
    assert client.post("/api/read", json={"paper": "1706.03762"}).status_code == 403
    assert client.post("/api/read", json={"paper": "nope"}).status_code == 400
