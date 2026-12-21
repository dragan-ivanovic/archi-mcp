"""Find elements that probably stand for the same thing, so that a modeler can review them.

Two non-placeholder elements are probable duplicates when they have the same type and the same normalized name.
Duplicates are only computed on request; no other operation looks for them.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from archimate_mcp.model import Element, Model

_COPY_SUFFIX = re.compile(r"\s*\(copy(?:\s+\d+)?\)\s*$")


@dataclass(frozen=True)
class DuplicateGroup:
    type: str
    normalized_name: str
    elements: tuple[Element, ...]


def normalize(name: str) -> str:
    """Apply NFKC, drop invisible format characters, casefold, drop every trailing (copy) or (copy N), drop accents,
    and turn each run of non-alphanumeric characters into one space."""
    text = unicodedata.normalize("NFKC", name)
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    text = text.casefold()
    while (shorter := _COPY_SUFFIX.sub("", text)) != text:
        text = shorter
    text = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    return " ".join("".join(c if c.isalnum() else " " for c in text).split())


def probable_duplicates(model: Model) -> list[DuplicateGroup]:
    """Groups of two or more elements, ordered by normalized name, then type; elements by name, then id."""
    buckets: dict[tuple[str, str], list[Element]] = {}
    for element in model.elements.values():
        if element.placeholder:
            continue
        key = normalize(element.name)
        if key:
            buckets.setdefault((element.type, key), []).append(element)
    groups = [
        DuplicateGroup(type_, key, tuple(sorted(members, key=lambda e: (e.name, e.id))))
        for (type_, key), members in buckets.items()
        if len(members) > 1
    ]
    return sorted(groups, key=lambda g: (g.normalized_name, g.type))
