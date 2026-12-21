"""Checks for src/archimate_mcp/path_policy.sdd.

The allowed-directory scenarios live in server.sdd, which checks the exit status; these tests check the
configuration error behind them.
"""

import builtins
import io
import os
import sys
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


def can_link(tmp_path):
    """Ordinary Windows accounts may not create symbolic links."""
    try:
        (tmp_path / "probe-link").symlink_to(tmp_path)
    except OSError:
        return False
    (tmp_path / "probe-link").unlink()
    return True


@pytest.fixture
def links(tmp_path):
    if not can_link(tmp_path):
        pytest.skip("this account cannot create symbolic links")


windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows path conventions")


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


def test_link_with_the_right_extension_to_a_file_with_another(models, links):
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
def test_symlink_leaving_the_allowed_directories(models, tmp_path, links):
    outside = tmp_path / "outside.archimate"
    outside.write_text("<model/>")
    (models / "link.archimate").symlink_to(outside)
    with pytest.raises(PathRejected, match="outside"):
        policy_for(models).check(str(models / "link.archimate"))


def test_symlink_staying_inside_is_accepted(models, links):
    (models / "link.archimate").symlink_to(models / "a.archimate")
    assert policy_for(models).check(str(models / "link.archimate")) == (models / "a.archimate").resolve()


# Scenario: extension in capital letters
def test_extension_in_capital_letters(models):
    (models / "AS-IS.ARCHIMATE").write_text("<model/>")
    assert policy_for(models).check(str(models / "AS-IS.ARCHIMATE")).name.lower() == "as-is.archimate"
    assert policy_for(models).check(str(models / "mixed.ArchiMate")).name == "mixed.ArchiMate"


# Scenario: rejection names the path as given
@pytest.mark.parametrize("name", ["outside.archimate", "with\\backslash.archimate", "with 'quote'.archimate"])
def test_rejection_names_the_path_as_given(models, tmp_path, name):
    given = str(tmp_path / name)
    with pytest.raises(PathRejected) as rejected:
        policy_for(models).check(given)
    assert given in str(rejected.value)


def test_configuration_error_names_the_directory_as_given(tmp_path):
    given = str(tmp_path / "missing")
    with pytest.raises(ConfigurationError) as rejected:
        policy_for(given)
    assert given in str(rejected.value)


# Scenario: Windows path with a drive letter
@windows_only
def test_windows_path_with_a_drive_letter(models):
    assert Path(str(models)).drive
    accepted = policy_for(models).check(str(models) + "\\a.archimate")
    assert accepted == (models / "a.archimate").resolve()
    assert policy_for(models).check(str(models).replace("\\", "/") + "/a.archimate") == accepted


# Scenario: Windows path without a drive
@windows_only
def test_windows_path_without_a_drive(models, no_reads):
    drive, rest = os.path.splitdrive(str(models / "a.archimate"))
    for given in [rest, drive + rest.lstrip("\\")]:
        with pytest.raises(PathRejected, match="absolute"):
            policy_for(models).check(given)


# Scenario: Windows paths in another letter case
@windows_only
def test_windows_paths_in_another_letter_case(models):
    accepted = policy_for(str(models).upper()).check(str(models / "a.archimate").lower())
    assert accepted == (models / "a.archimate").resolve()
