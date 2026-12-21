"""Checks for src/archimate_mcp/model_store.sdd."""

import io
import os

import pytest

from archimate_mcp.archi_reader import ReaderError, read_model
from archimate_mcp.model_store import ModelStore, ModelUnavailable
from archimate_mcp.path_policy import PathPolicy, PathRejected


def archi(*names: str) -> bytes:
    elements = "".join(
        f'<element xsi:type="archimate:ApplicationService" name="{n}" id="id-{n}"/>' for n in names
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<archimate:model xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
    xmlns:archimate="http://www.archimatetool.com/archimate" name="test" id="m">
  <folder name="Application" id="f" type="application">{elements}</folder>
</archimate:model>
""".encode()


class CountingReader:
    def __init__(self):
        self.calls = 0

    def __call__(self, data: bytes):
        self.calls += 1
        return read_model(data)


@pytest.fixture
def models(tmp_path):
    d = tmp_path / "models"
    d.mkdir()
    return d


@pytest.fixture
def reader():
    return CountingReader()


@pytest.fixture
def store(models, reader):
    return ModelStore(PathPolicy.from_allowed_dirs([str(models)], log=io.StringIO()), reader=reader)


def names(model):
    return {e.name for e in model.elements.values()}


# Scenario: model file changed on disk
def test_model_file_changed_on_disk(store, models):
    path = models / "m.archimate"
    path.write_bytes(archi("Old"))
    assert names(store.get(str(path))) == {"Old"}
    path.write_bytes(archi("New"))
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    assert names(store.get(str(path))) == {"New"}


# Scenario: model file changed with the same modification time
def test_model_file_changed_with_the_same_modification_time(store, models):
    path = models / "m.archimate"
    path.write_bytes(archi("Old"))
    before = path.stat()
    assert names(store.get(str(path))) == {"Old"}
    path.write_bytes(archi("New"))
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert path.stat().st_mtime_ns == before.st_mtime_ns
    assert names(store.get(str(path))) == {"New"}


# Scenario: model file unchanged on disk
def test_model_file_unchanged_on_disk(store, models, reader):
    path = models / "m.archimate"
    path.write_bytes(archi("Same"))
    first = store.get(str(path))
    second = store.get(str(path))
    assert reader.calls == 1
    assert second is first


# Scenario: separate models
def test_separate_models(store, models):
    (models / "a.archimate").write_bytes(archi("Alpha"))
    (models / "b.archimate").write_bytes(archi("Beta"))
    assert names(store.get(str(models / "a.archimate"))) == {"Alpha"}
    assert names(store.get(str(models / "b.archimate"))) == {"Beta"}
    assert names(store.get(str(models / "a.archimate"))) == {"Alpha"}


# Scenario: same file name in different directories
def test_same_file_name_in_different_directories(tmp_path, reader):
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir()
    two.mkdir()
    (one / "model.archimate").write_bytes(archi("One"))
    (two / "model.archimate").write_bytes(archi("Two"))
    store = ModelStore(PathPolicy.from_allowed_dirs([str(one), str(two)], log=io.StringIO()), reader=reader)
    assert names(store.get(str(one / "model.archimate"))) == {"One"}
    assert names(store.get(str(two / "model.archimate"))) == {"Two"}


def test_a_file_is_read_only_after_the_policy_accepts_it(store, tmp_path, reader, monkeypatch):
    outside = tmp_path / "outside.archimate"
    outside.write_bytes(archi("Secret"))
    opened = []
    real_read_bytes = type(outside).read_bytes
    monkeypatch.setattr(type(outside), "read_bytes", lambda self: opened.append(self) or real_read_bytes(self))
    with pytest.raises(PathRejected):
        store.get(str(outside))
    assert opened == [] and reader.calls == 0


def test_missing_file(store, models):
    with pytest.raises(ModelUnavailable, match="missing.archimate"):
        store.get(str(models / "missing.archimate"))


def test_a_file_that_becomes_unreadable_is_not_served_from_the_cache(store, models):
    path = models / "m.archimate"
    path.write_bytes(archi("Good"))
    store.get(str(path))
    path.write_bytes(b"<not xml")
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    with pytest.raises(ReaderError):
        store.get(str(path))
