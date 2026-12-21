"""Keep each requested model parsed and current with its file.

The file is the only source of truth: a cached model is reused only while the file's modification time and content
hash both match the last parse. A model is replaced as a whole, so a query always sees one complete version.
"""

from __future__ import annotations

import hashlib
import threading
from collections.abc import Callable
from dataclasses import dataclass

from archimate_mcp.archi_reader import read_model
from archimate_mcp.model import Model
from archimate_mcp.path_policy import PathPolicy


class ModelUnavailable(ValueError):
    """The model file cannot be read, for example because it does not exist."""


@dataclass(frozen=True)
class _Parsed:
    mtime_ns: int
    digest: bytes
    model: Model


class ModelStore:
    def __init__(self, policy: PathPolicy, reader: Callable[[bytes], Model] = read_model) -> None:
        self._policy = policy
        self._reader = reader
        self._parsed: dict[str, _Parsed] = {}
        self._lock = threading.Lock()

    def get(self, given: str) -> Model:
        """Return the current model at an absolute path, as given in the request.

        Raises PathRejected before reading anything when the path policy refuses the path, ModelUnavailable when the
        file cannot be read, and ReaderError when it is not a readable Archi model.
        """
        path = self._policy.check(given)
        with self._lock:
            try:
                # Take the modification time before reading, so a change during the read shows up next time.
                mtime_ns = path.stat().st_mtime_ns
                data = path.read_bytes()
            except OSError as exc:
                self._parsed.pop(given, None)
                raise ModelUnavailable(f"model file cannot be read: {given!r} ({exc.strerror})") from None
            digest = hashlib.sha256(data).digest()

            last = self._parsed.get(given)
            if last is not None and last.mtime_ns == mtime_ns and last.digest == digest:
                return last.model

            self._parsed.pop(given, None)
            model = self._reader(data)
            self._parsed[given] = _Parsed(mtime_ns, digest, model)
            return model
