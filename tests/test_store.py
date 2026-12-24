"""Lookup is exact-key by design, so the keys had better be right."""

from __future__ import annotations

import pytest

from arxivbot import store
from arxivbot.spec import Component, Extractor, ImplementationSpec


def make_spec(arxiv_id: str, title: str = "T") -> ImplementationSpec:
    # Carries one component because the store refuses to save a spec without
    # any: an empty extraction is a failed run, not a fact about a paper.
    return ImplementationSpec(
        arxiv_id=arxiv_id,
        title=title,
        extractor=Extractor(model="test/model", arxivbot_version="0.1.0"),
        components=[Component(name="encoder", role="the encoder")],
    )


class TestKeys:
    def test_key_is_the_identifier(self):
        assert store._key("1706.03762v7") == "1706.03762v7"

    def test_url_style_ids_reduce_to_the_identifier(self):
        assert store._key("https://arxiv.org/abs/1706.03762v7") == "1706.03762v7"

    def test_old_style_ids_are_path_safe(self):
        # cs.CL/0108005 must not become a subdirectory.
        assert "/" not in store._key("cs.CL/0108005")

    @pytest.mark.parametrize(
        "arxiv_id,expected",
        [("1706.03762v7", True), ("1706.03762", False), ("cs.CL/0108005", False)],
    )
    def test_version_detection(self, arxiv_id, expected):
        assert store.has_version(arxiv_id) is expected


class TestUnversionedLookup:
    """Nobody types version numbers, so an unversioned id must still match."""

    def test_unversioned_id_finds_the_stored_version(self):
        store.put(make_spec("1706.03762v7"))
        hit = store.get_local("1706.03762")
        assert hit is not None
        assert hit.spec.arxiv_id == "1706.03762v7"

    def test_url_finds_the_stored_version(self):
        store.put(make_spec("1706.03762v7"))
        hit = store.get_local("https://arxiv.org/abs/1706.03762")
        assert hit is not None

    def test_newest_version_wins(self):
        store.put(make_spec("1706.03762v2", title="old"))
        store.put(make_spec("1706.03762v11", title="new"))
        hit = store.get_local("1706.03762")
        # v11 > v2 numerically, not alphabetically.
        assert hit.spec.title == "new"

    def test_explicit_version_does_not_fall_back(self):
        store.put(make_spec("1706.03762v7"))
        assert store.get_local("1706.03762v3") is None

    def test_missing_paper_is_a_miss(self):
        assert store.get_local("9999.99999") is None


class TestRoundTrip:
    def test_put_then_get(self):
        store.put(make_spec("2006.11239v2", title="DDPM"))
        hit = store.get_local("2006.11239v2")
        assert hit.spec.title == "DDPM"
        assert hit.source == "local"
        assert hit.stale is False

    def test_stale_schema_is_flagged_not_rejected(self):
        spec = make_spec("1234.56789v1")
        spec.extractor.schema_version = "0.0-ancient"
        store.put(spec)
        hit = store.get_local("1234.56789v1")
        assert hit is not None and hit.stale is True

    def test_corrupt_entry_is_a_miss_not_a_crash(self):
        from arxivbot.storage import SPEC, store as backend

        name = store.put(make_spec("1111.11111v1"))
        backend().put_text(SPEC, name, "{not json")
        assert store.get_local("1111.11111v1") is None


class TestSharedIndex:
    def test_shared_lookup_degrades_to_none(self, monkeypatch):
        # Unreachable host: the shared index is an optimisation, never a
        # dependency, so this must not raise.
        monkeypatch.setenv("ARXIVBOT_SPEC_INDEX", "http://127.0.0.1:1/specs")
        assert store.get_shared("1706.03762v7") is None

    def test_get_prefers_local_without_touching_the_network(self, monkeypatch):
        store.put(make_spec("1706.03762v7"))

        def explode(*args, **kwargs):
            raise AssertionError("network was used despite a local hit")

        monkeypatch.setattr(store.httpx, "get", explode)
        monkeypatch.setattr(store, "fetch_metadata", explode)
        assert store.get("1706.03762").source == "local"


class TestContribution:
    def test_export_writes_the_index_layout(self, tmp_path):
        store.put(make_spec("1706.03762v7"))
        out = store.export_for_contribution("1706.03762v7", tmp_path / "repo")
        assert out.parent.name == "specs"
        assert out.name == "1706.03762v7.json"

    def test_export_without_a_local_spec_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            store.export_for_contribution("0000.00000v1", tmp_path / "repo")


def test_an_empty_spec_is_refused_rather_than_stored(tmp_path, monkeypatch):
    """A failed run must not overwrite a good spec with nothing.

    An empty extraction is what a failure looks like in this pipeline, and
    storing one replaced a spec holding twelve components with nothing. The
    paper then read, to everyone downstream, as one with nothing in it.
    """
    import pytest

    from arxivbot import store
    from arxivbot.spec import Component, Extractor, ImplementationSpec
    from arxivbot.storage import DiskStore
    import arxivbot.storage as storage

    monkeypatch.setattr(storage, "_store", DiskStore(tmp_path))

    def spec_with(*names: str) -> ImplementationSpec:
        return ImplementationSpec(
            arxiv_id="1706.03762v7",
            title="Attention Is All You Need",
            extractor=Extractor(model="test", arxivbot_version="0"),
            components=[Component(name=n, role="r") for n in names],
        )

    store.put(spec_with("encoder", "decoder"))
    assert len(store.get("1706.03762v7", use_shared=False).spec.components) == 2

    with pytest.raises(store.EmptySpec):
        store.put(spec_with())

    # The good one survived.
    assert len(store.get("1706.03762v7", use_shared=False).spec.components) == 2


def test_the_suite_cannot_write_to_the_real_cache(tmp_path, monkeypatch):
    """The isolation this module used to do for itself, and got wrong.

    Setting ARXIVBOT_CACHE is not enough on its own: the store is memoised in
    a module global, so one built earlier - pointing at the user's real cache
    directory - survives the environment change and keeps being used. That is
    how this suite came to overwrite five specs on a real machine, the
    Transformer's twelve components among them, with a fixture holding one
    component called "encoder".
    """
    from arxivbot import storage
    from arxivbot.ingest.fetch import cache_dir

    # Build a store against some other directory first, exactly as an earlier
    # test module would have.
    elsewhere = tmp_path / "an-earlier-test"
    monkeypatch.setenv("ARXIVBOT_CACHE", str(elsewhere))
    storage.use(None)
    assert storage.store().root == elsewhere

    # Now the environment changes, as conftest does it for every test.
    here = tmp_path / "this-test"
    monkeypatch.setenv("ARXIVBOT_CACHE", str(here))
    assert storage.store().root == elsewhere, "memoised, which is the hazard"

    storage.use(None)  # the half conftest adds, and the half that matters
    store.put(make_spec("1706.03762v7"))
    assert (here / "spec" / "1706.03762v7.json").exists()
    assert not (elsewhere / "spec" / "1706.03762v7.json").exists()
    assert cache_dir() == here


def test_a_seeded_store_serves_what_was_shipped_and_never_writes_to_it(tmp_path):
    from arxivbot.storage import DiskStore, SeededStore

    (tmp_path / "seed" / "spec").mkdir(parents=True)
    shipped = tmp_path / "seed" / "spec" / "a.json"
    shipped.write_text("shipped")
    seeded = SeededStore(DiskStore(tmp_path / "disk"), tmp_path / "seed")
    assert seeded.get_text("spec", "a.json") == "shipped"
    seeded.put_text("spec", "a.json", "newer")
    seeded.put_text("spec", "b.json", "new")
    assert seeded.get_text("spec", "a.json") == "newer"
    assert seeded.keys("spec") == ["a.json", "b.json"]
    assert shipped.read_text() == "shipped"
    assert seeded.get("spec", "missing") is None and seeded.keys("llm") == []


def test_the_cache_moves_to_temp_when_home_cannot_be_written(tmp_path, monkeypatch):
    import tempfile

    from arxivbot.ingest.fetch import cache_dir

    (tmp_path / "file").write_text("in the way")
    monkeypatch.setenv("ARXIVBOT_CACHE", str(tmp_path / "file" / "cache"))
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))
    assert cache_dir() == tmp_path / "tmp" / "arxivbot" and cache_dir().is_dir()


def test_readings_outlive_the_instance_and_nothing_else_leaves_it(tmp_path, monkeypatch):
    """A second instance, with an empty disk, finds what the first one read."""
    import sys
    import types

    from arxivbot.storage import BlobStore, DiskStore

    kept: dict[str, bytes] = {}

    class BlobError(Exception): ...

    class BlobNotFoundError(BlobError): ...

    def get_blob(path, *, access):
        if path not in kept:
            raise BlobNotFoundError(path)
        return types.SimpleNamespace(body=kept[path])

    sync = types.ModuleType("vercel.blob.sync")
    sync.BlobError, sync.BlobNotFoundError, sync.get_blob = BlobError, BlobNotFoundError, get_blob
    sync.put_blob = lambda path, body, **k: kept.__setitem__(path, body)
    sync.query_blobs = lambda prefix: [types.SimpleNamespace(pathname=p) for p in kept if p.startswith(prefix)]
    package, blob = types.ModuleType("vercel"), types.ModuleType("vercel.blob")
    package.blob, blob.sync = blob, sync
    for name, module in (("vercel", package), ("vercel.blob", blob), ("vercel.blob.sync", sync)):
        monkeypatch.setitem(sys.modules, name, module)

    first = BlobStore(DiskStore(tmp_path / "one"))
    first.put_text("spec", "a.json", "read")
    first.put_text("llm", "reply.json", "private to this machine")
    second = BlobStore(DiskStore(tmp_path / "two"))
    assert second.get_text("spec", "a.json") == "read"
    assert second.keys("spec") == ["a.json"]
    assert second.get("llm", "reply.json") is None and second.get("spec", "b.json") is None

    def down(*a, **k):
        raise BlobError("down")

    sync.put_blob = sync.get_blob = down
    first.put_text("spec", "c.json", "still works")
    assert first.get_text("spec", "c.json") == "still works" and second.get("spec", "c.json") is None


def test_a_missing_storage_package_costs_only_the_storage(monkeypatch):
    import sys

    from arxivbot import storage

    monkeypatch.setenv("ARXIVBOT_STORE", "blob")
    monkeypatch.setitem(sys.modules, "vercel.blob", None)
    monkeypatch.setitem(sys.modules, "vercel", None)
    storage.use(None)
    assert isinstance(storage.store(), storage.DiskStore)
