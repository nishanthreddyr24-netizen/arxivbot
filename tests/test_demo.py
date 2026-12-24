"""Read-only mode: the deployment that cannot spend the operator's quota.

The guarantee is worth testing precisely because it is about something NOT
happening. A demo that quietly falls back to calling the provider would be
indistinguishable from a working one until the bill arrived.
"""

from __future__ import annotations

import pytest

from arxivbot.llm import CacheMiss, LLMConfig, complete, stream


def cache_only() -> LLMConfig:
    config = LLMConfig(provider="gemini", api_key="not-a-real-key")
    config.cache_only = True
    return config


# A prompt no run has produced, so it cannot be in anyone's cache.
NOVEL = "an unseen prompt reserved for tests: 9f3c1a7e-cache-only"


def test_a_completion_refuses_rather_than_calls_out():
    with pytest.raises(CacheMiss):
        complete(NOVEL, config=cache_only())


def test_a_stream_refuses_rather_than_calls_out():
    with pytest.raises(CacheMiss):
        list(stream(NOVEL + " streamed", config=cache_only()))


def test_cache_miss_is_an_llm_error_so_callers_already_handle_it():
    """Existing except LLMError blocks must not start leaking this."""
    from arxivbot.llm import LLMError

    assert issubclass(CacheMiss, LLMError)


def test_cache_only_is_off_by_default():
    """A flag that defends the quota must never be the thing you forgot."""
    assert LLMConfig().cache_only is False


def test_a_cached_reply_is_still_served(monkeypatch):
    """Read-only is not the same as broken: what is paid for still works."""
    import arxivbot.llm as llm

    monkeypatch.setattr(llm, "_cached", lambda key: "a remembered answer")
    assert llm.complete(NOVEL, config=cache_only()) == "a remembered answer"


def test_the_seeder_asks_the_model_exactly_what_the_site_asks(monkeypatch):
    """A single different word misses the cache, and the demo has no code in it."""
    import importlib.util
    import sys
    from pathlib import Path

    from fastapi.testclient import TestClient

    from arxivbot import store, synthesize
    from arxivbot.spec import Component, Extractor, ImplementationSpec

    root = Path(__file__).resolve().parent.parent

    def load(name, path):
        found = importlib.util.spec_from_file_location(name, root / path)
        module = importlib.util.module_from_spec(found)
        monkeypatch.setitem(sys.modules, name, module)
        found.loader.exec_module(module)
        return module

    asked = []
    monkeypatch.setattr(
        synthesize, "stream", lambda body, **k: asked.append((body, k["system"])) or iter(["x = 1"])
    )
    spec = ImplementationSpec(
        arxiv_id="1706.03762v7", title="T",
        extractor=Extractor(model="t", arxivbot_version="0"),
        components=[Component(name="Attention", role="mixes")],
    )
    store.put(spec)
    load("seed_demo", "eval/seed_demo.py").warm(spec, "Attention", LLMConfig(api_key="k"))
    client = TestClient(load("api_index", "api/index.py").app)
    client.post("/api/generate", json={"id": "1706.03762", "parts": ["Attention"]})
    assert len(asked) == 2
    assert asked[0] == asked[1]


def test_a_cached_reply_needs_no_key(monkeypatch):
    """A public copy has no key at all, and must still answer from its cache."""
    import arxivbot.llm as llm

    config = LLMConfig(provider="gemini", api_key="")
    config.cache_only = True
    monkeypatch.setattr(llm, "_cached", lambda key: "remembered")
    assert llm.complete(NOVEL, config=config) == "remembered"
    assert "".join(llm.stream(NOVEL, config=config)) == "remembered"
    monkeypatch.setattr(llm, "_cached", lambda key: None)
    with pytest.raises(CacheMiss):
        llm.complete(NOVEL, config=config)
