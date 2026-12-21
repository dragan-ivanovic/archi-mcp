"""Checks for src/archimate_mcp/path_policy.sdd.

The allowed-directory scenarios live in server.sdd, which checks the exit status; these tests check the
configuration error behind them.
"""

import builtins
import io
from pathlib import Path

import pytest

from archimate_mcp.path_policy import ConfigurationError, PathPolicy, PathRejected


@pytest.fixture
def no_reads(monkeypatch):
    """Fail the test if anything opens a file while the policy decides."""

    def refuse(*args, **kwargs):
        raise AssertionError(f"a file was opened: {args[0] if args else kwargs}")

    monkeypatch.setattr(builtins, "open", refuse)
    monkeypatch.setattr(io, "open", refuse)
    monkeypatch.setattr(Path, "open", refuse)


@pytest.fixture
def models(tmp_path):
    d = tmp_path / "models"
    d.mkdir()
    (d / "a.archimate").write_text("<model/>")
    (d / "notes.txt").write_text("")
    return d


def policy_for(*dirs, cwd=None):
    return PathPolicy.from_allowed_dirs([str(d) for d in dirs], cwd=cwd, log=io.StringIO())


def test_model_inside_an_allowed_directory_is_accepted(models):
    assert policy_for(models).check(str(models / "a.archimate")) == (models / "a.archimate").resolve()


# Scenario: relative path
def test_relative_path(models, no_reads):
    with pytest.raises(PathRejected, match="absolute"):
        policy_for(models).check("models/a.archimate")


# Scenario: path outside the allowed directories
def test_path_outside_the_allowed_directories(models, tmp_path):
    outside = tmp_path / "outside.archimate"
    outside.write_text("<model/>")
    policy = policy_for(models)
    with pytest.raises(PathRejected, match="outside"):
        policy.check(str(outside))
    with pytest.raises(PathRejected, match="outside"):
        policy.check(str(models / ".." / "outside.archimate"))


def test_rejection_reads_no_file(models, tmp_path, no_reads):
    with pytest.raises(PathRejected):
        policy_for(models).check(str(tmp_path / "outside.archimate"))


# Configuration behind the server.sdd scenario: several allowed directories
def test_several_allowed_directories(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    policy = policy_for(a, b)
    assert policy.check(str(a / "m.archimate")) == (a / "m.archimate").resolve()
    assert policy.check(str(b / "m.archimate")) == (b / "m.archimate").resolve()


# Configuration behind the server.sdd scenario: no allowed directory
def test_no_allowed_directory():
    with pytest.raises(ConfigurationError, match="--allowed-dir"):
        PathPolicy.from_allowed_dirs([], log=io.StringIO())


# Configuration behind the server.sdd scenario: relative allowed directory
def test_relative_allowed_directory(tmp_path):
    (tmp_path / "models").mkdir()
    log = io.StringIO()
    policy = PathPolicy.from_allowed_dirs(["models"], cwd=tmp_path, log=log)
    expected = (tmp_path / "models").resolve()
    assert policy.allowed_dirs == (expected,)
    assert str(expected) in log.getvalue()


def test_allowed_directories_are_logged_to_stderr(models, capsys):
    PathPolicy.from_allowed_dirs([str(models)])
    assert str(models.resolve()) in capsys.readouterr().err


# Configuration behind the server.sdd scenario: allowed directory that cannot be resolved
def test_allowed_directory_that_cannot_be_resolved(tmp_path):
    with pytest.raises(ConfigurationError, match="missing"):
        policy_for(tmp_path / "missing")


def test_allowed_directory_that_is_a_file(tmp_path):
    f = tmp_path / "file"
    f.write_text("")
    with pytest.raises(ConfigurationError, match="not a directory"):
        policy_for(f)


# Scenario: file with another extension
def test_file_with_another_extension(models, no_reads):
    with pytest.raises(PathRejected, match=".archimate"):
        policy_for(models).check(str(models / "notes.txt"))


def test_link_with_the_right_extension_to_a_file_with_another(models):
    (models / "notes.archimate").symlink_to(models / "notes.txt")
    with pytest.raises(PathRejected, match=".archimate"):
        policy_for(models).check(str(models / "notes.archimate"))


# Scenario: directory whose name starts like an allowed directory
def test_directory_whose_name_starts_like_an_allowed_directory(models, tmp_path):
    private = tmp_path / "models-private"
    private.mkdir()
    with pytest.raises(PathRejected, match="outside"):
        policy_for(models).check(str(private / "a.archimate"))


# Scenario: symlink leaving the allowed directories
def test_symlink_leaving_the_allowed_directories(models, tmp_path):
    outside = tmp_path / "outside.archimate"
    outside.write_text("<model/>")
    (models / "link.archimate").symlink_to(outside)
    with pytest.raises(PathRejected, match="outside"):
        policy_for(models).check(str(models / "link.archimate"))


def test_symlink_staying_inside_is_accepted(models):
    (models / "link.archimate").symlink_to(models / "a.archimate")
    assert policy_for(models).check(str(models / "link.archimate")) == (models / "a.archimate").resolve()
