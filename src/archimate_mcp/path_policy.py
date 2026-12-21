"""Decide which files may be read as models.

The policy only looks at paths: it resolves symlinks and `..` segments but never opens a file, so a rejected request
reads nothing. Paths follow the conventions of the operating system, through pathlib: on Windows, drive letters,
backslashes, network paths, and case-insensitive comparison.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

MODEL_SUFFIX = ".archimate"


class PathRejected(ValueError):
    """A request named a path that may not be read as a model."""


class ConfigurationError(ValueError):
    """The allowed directories given at startup are unusable. The server exits with a non-zero status."""


@dataclass(frozen=True)
class PathPolicy:
    allowed_dirs: tuple[Path, ...]

    @classmethod
    def from_allowed_dirs(
        cls, dirs: Sequence[str], cwd: Path | None = None, log: TextIO | None = None
    ) -> PathPolicy:
        """Build the policy from the `--allowed-dir` values, resolving each and logging it in its absolute form."""
        if not dirs:
            raise ConfigurationError("no --allowed-dir given")
        base = cwd if cwd is not None else Path.cwd()
        out = log if log is not None else sys.stderr
        resolved = []
        for given in dirs:
            path = Path(given)
            if not path.is_absolute():
                path = base / path
            try:
                path = path.resolve(strict=True)
            except (FileNotFoundError, RuntimeError) as exc:
                raise ConfigurationError(f"allowed directory cannot be resolved: {given} ({path})") from exc
            if not path.is_dir():
                raise ConfigurationError(f"allowed directory is not a directory: {given} ({path})")
            print(f"allowed directory: {path}", file=out)
            resolved.append(path)
        return cls(tuple(resolved))

    def check(self, given: str) -> Path:
        """Return the resolved path of a model the request may read, or raise PathRejected."""
        path = Path(given)
        if not path.is_absolute():
            raise PathRejected(f"model path must be absolute: {given}")
        if not _is_model(path):
            raise PathRejected(f"only {MODEL_SUFFIX} files are models: {given}")
        resolved = path.resolve(strict=False)
        if not any(resolved.is_relative_to(allowed) for allowed in self.allowed_dirs):
            raise PathRejected(f"model path is outside every allowed directory: {given}")
        if not _is_model(resolved):
            raise PathRejected(f"model path links to a file that is not {MODEL_SUFFIX}: {given}")
        return resolved


def _is_model(path: Path) -> bool:
    return path.suffix.lower() == MODEL_SUFFIX
