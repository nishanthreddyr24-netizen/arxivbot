"""Schema conversion and config resolution. No network: nothing here calls out."""

from __future__ import annotations

import pytest
from pydantic import BaseModel, Field

from arxivbot.llm import LLMConfig, LLMError, _load_dotenv, complete, gemini_schema


class Inner(BaseModel):
    name: str
    count: int


class Outer(BaseModel):
    title: str
    optional: str | None = None
    inner: Inner
    many: list[Inner] = Field(default_factory=list)


class TestSchemaConversion:
    """Pydantic's JSON Schema is not the dialect Gemini accepts."""

    def test_refs_are_inlined(self):
        schema = gemini_schema(Outer)
        assert "$defs" not in schema
        assert "$ref" not in str(schema)

    def test_nested_properties_survive(self):
        # Regression: the keyword allowlist was applied to property *names*,
        # which emptied every nested object and made Gemini reject the schema.
        inner = gemini_schema(Outer)["properties"]["inner"]
        assert set(inner["properties"]) == {"name", "count"}

    def test_properties_inside_arrays_survive(self):
        many = gemini_schema(Outer)["properties"]["many"]
        assert many["type"] == "array"
        assert set(many["items"]["properties"]) == {"name", "count"}

    def test_optional_becomes_nullable(self):
        optional = gemini_schema(Outer)["properties"]["optional"]
        assert optional.get("nullable") is True
        assert optional["type"] == "string"

    def test_required_list_is_preserved(self):
        assert set(gemini_schema(Outer)["required"]) == {"title", "inner"}

    def test_unsupported_keywords_are_dropped(self):
        assert "additionalProperties" not in str(gemini_schema(Outer))

    def test_enums_are_kept(self):
        from arxivbot.spec import Unknown

        schema = gemini_schema(Unknown)
        assert "enum" in str(schema)

    def test_the_real_spec_converts(self):
        # The whole point: ImplementationSpec must be expressible to a model.
        from arxivbot.spec import ImplementationSpec

        schema = gemini_schema(ImplementationSpec)
        assert "$ref" not in str(schema)
        assert "components" in schema["properties"]


class TestConfig:
    @pytest.fixture(autouse=True)
    def no_real_dotenv(self, tmp_path, monkeypatch):
        """Run from an empty directory.

        ``from_env`` reads ``.env`` from the working directory, so without
        this the developer's own key leaks into the test run - and into the
        failure output, which is how secrets end up in CI logs.
        """
        monkeypatch.chdir(tmp_path)
        for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY"):
            monkeypatch.delenv(name, raising=False)

    def test_env_key_is_picked_up(self, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        assert LLMConfig.from_env().api_key == "test-key"

    def test_google_key_is_a_fallback(self, monkeypatch):
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        monkeypatch.setenv("GOOGLE_API_KEY", "other-key")
        assert LLMConfig.from_env().api_key == "other-key"

    def test_model_is_overridable(self, monkeypatch):
        monkeypatch.setenv("ARXIVBOT_MODEL", "some-other-model")
        assert LLMConfig.from_env().model == "some-other-model"

    def test_identity_records_provider_and_model(self):
        config = LLMConfig(provider="gemini", model="gemini-3.6-flash")
        assert config.identity == "gemini/gemini-3.6-flash"


class TestDotenv:
    def test_values_are_loaded(self, tmp_path, monkeypatch):
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        env = tmp_path / ".env"
        env.write_text("GEMINI_API_KEY=from-file\n", encoding="utf-8")
        _load_dotenv(env)
        import os

        assert os.environ["GEMINI_API_KEY"] == "from-file"

    def test_real_environment_wins(self, tmp_path, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "from-env")
        env = tmp_path / ".env"
        env.write_text("GEMINI_API_KEY=from-file\n", encoding="utf-8")
        _load_dotenv(env)
        import os

        assert os.environ["GEMINI_API_KEY"] == "from-env"

    def test_quotes_and_comments_are_handled(self, tmp_path, monkeypatch):
        monkeypatch.delenv("ARXIVBOT_MODEL", raising=False)
        env = tmp_path / ".env"
        env.write_text('# a comment\nARXIVBOT_MODEL="quoted-model"\n', encoding="utf-8")
        _load_dotenv(env)
        import os

        assert os.environ["ARXIVBOT_MODEL"] == "quoted-model"


class TestGuards:
    def test_missing_key_explains_itself(self):
        config = LLMConfig(api_key="")
        with pytest.raises(LLMError, match="aistudio.google.com"):
            complete("hello", config=config)

    def test_unknown_provider_is_rejected(self):
        config = LLMConfig(provider="hotdog", api_key="x", use_cache=False)
        with pytest.raises(LLMError, match="unknown provider"):
            complete("hello", config=config)


class TestOpenAICompatible:
    """Every provider but Gemini goes through one code path. Nobody here has
    a key for them all, so the wire format is checked instead."""

    def _answer(self, monkeypatch, replies):
        import httpx

        import arxivbot.llm as llm

        sent = []

        def post(url, **kwargs):
            sent.append((url, kwargs))
            status, body = replies[min(len(sent), len(replies)) - 1]
            return httpx.Response(status, json=body, request=httpx.Request("POST", url))

        monkeypatch.setattr(llm.httpx, "post", post)
        monkeypatch.setattr(llm.time, "sleep", lambda _: None)
        return sent

    def _config(self, monkeypatch, name="XAI_API_KEY"):
        from arxivbot.llm import LLMConfig

        for key in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "XAI_API_KEY", "OPENAI_API_KEY",
                    "GROQ_API_KEY", "OPENROUTER_API_KEY", "ARXIVBOT_PROVIDER", "ARXIVBOT_MODEL",
                    "ARXIVBOT_BASE_URL", "ARXIVBOT_API_KEY"):
            monkeypatch.setenv(key, "")
        monkeypatch.setenv(name, "secret")
        return LLMConfig.from_env()

    def test_a_grok_key_is_enough_to_select_grok(self, monkeypatch):
        assert self._config(monkeypatch).provider == "xai"

    def test_a_reply_is_read_and_the_key_is_a_bearer_token(self, monkeypatch):
        from arxivbot.llm import complete

        ok = {"choices": [{"message": {"content": "hello"}, "finish_reason": "stop"}]}
        sent = self._answer(monkeypatch, [(200, ok)])
        assert complete("hi", config=self._config(monkeypatch)) == "hello"
        url, kwargs = sent[0]
        assert url == "https://api.x.ai/v1/chat/completions"
        assert kwargs["headers"]["Authorization"] == "Bearer secret"

    def test_an_account_without_credit_is_explained_and_not_retried(self, monkeypatch):
        from arxivbot.llm import LLMError, complete

        sent = self._answer(monkeypatch, [(403, {"error": "no credits"})])
        with pytest.raises(LLMError) as caught:
            complete("hi there", config=self._config(monkeypatch))
        assert "credits" in str(caught.value) and "secret" not in str(caught.value)
        assert len(sent) == 1

    DAILY = {"error": {"message": "limit: 500", "details": [
        {"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"},
        {"retryDelay": "6020s"}]}}

    def test_a_spent_daily_allowance_stops_at_once_and_says_when(self, monkeypatch):
        from arxivbot.llm import QuotaSpent, complete

        sent = self._answer(monkeypatch, [(429, self.DAILY)])
        with pytest.raises(QuotaSpent) as caught:
            complete("spent", config=self._config(monkeypatch))
        assert "1.7 hours" in str(caught.value)
        assert len(sent) == 1

    def test_a_momentary_rate_limit_is_waited_out(self, monkeypatch):
        from arxivbot.llm import complete

        ok = {"choices": [{"message": {"content": "fine"}, "finish_reason": "stop"}]}
        brief = {"error": {"details": [{"retryDelay": "7s"}]}}
        sent = self._answer(monkeypatch, [(429, brief), (200, ok)])
        assert complete("brief", config=self._config(monkeypatch)) == "fine"
        assert len(sent) == 2


def test_a_stream_that_stalls_before_its_first_word_is_started_again(monkeypatch):
    import contextlib

    from arxivbot import llm

    tries = []

    @contextlib.contextmanager
    def answer(method, url, *, timeout, **kwargs):
        tries.append(timeout)
        if len(tries) == 1:
            raise llm.httpx.ReadTimeout("quiet")

        class Reply:
            status_code = 200

            def iter_lines(self):
                yield 'data: {"candidates":[{"content":{"parts":[{"text":"hello"}]}}]}'

        yield Reply()

    monkeypatch.setattr(llm.httpx, "stream", answer)
    config = llm.LLMConfig(api_key="k", use_cache=False)
    assert "".join(llm.stream("stall", config=config)) == "hello"
    assert tries[0] < tries[1]


def test_a_reply_that_never_ends_is_asked_for_again_with_some_chance_in_it(monkeypatch):
    """Word for word, the same question gets the same loop back every time."""
    from pydantic import BaseModel

    import arxivbot.llm as llm

    class Reply(BaseModel):
        text: str

    asked = []

    def complete(prompt, *, system, schema, config):
        asked.append(config.temperature)
        return '{"text": "\\\\tilde\\\\tilde\\\\tilde' if len(asked) == 1 else '{"text": "fine"}'

    monkeypatch.setattr(llm, "complete", complete)
    config = llm.LLMConfig(api_key="k")
    assert llm.complete_json("q", Reply, config=config).text == "fine"
    assert asked[0] == 0 < asked[1] and config.temperature == 0

    monkeypatch.setattr(llm, "complete", lambda *a, **k: "not json")
    with pytest.raises(llm.LLMError, match="Reply validation failed"):
        llm.complete_json("q", Reply, config=config)
