"""In-memory representation of one parsed ArchiMate model.

Independent of the file format and of the transport: nothing here reads files or knows about Archi XML or MCP.
Every object is immutable, so a parsed model can be shared between requests without being changed.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal

Kind = Literal["element", "relationship", "view"]


class Properties(Mapping[str, tuple[str, ...]]):
    """Properties as a map from a key to a non-empty tuple of values.

    Every entry is kept, including repeated identical key-value pairs and empty values. The order of keys, and of
    values under one key, is not significant: two property sets are equal when they hold the same pairs.
    """

    __slots__ = ("_data",)

    def __init__(self, data: Mapping[str, tuple[str, ...]] | None = None) -> None:
        self._data: Mapping[str, tuple[str, ...]] = MappingProxyType(dict(data or {}))

    @classmethod
    def from_pairs(cls, pairs: Iterable[tuple[str, str]]) -> Properties:
        grouped: dict[str, list[str]] = {}
        for key, value in pairs:
            grouped.setdefault(key, []).append(value)
        return cls({key: tuple(values) for key, values in grouped.items()})

    def __getitem__(self, key: str) -> tuple[str, ...]:
        return self._data[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)

    def _pairs(self) -> Counter[tuple[str, str]]:
        return Counter((key, value) for key, values in self._data.items() for value in values)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Properties):
            return NotImplemented
        return self._pairs() == other._pairs()

    def __hash__(self) -> int:
        return hash(frozenset(self._pairs().items()))

    def __repr__(self) -> str:
        return f"Properties({dict(self._data)!r})"


@dataclass(frozen=True)
class Specialization:
    """A specialization (an Archi profile). It belongs to one type, so it is identified by its name and type."""

    name: str
    concept_type: str


@dataclass(frozen=True)
class Element:
    id: str
    type: str
    name: str = ""
    documentation: str = ""
    specialization: Specialization | None = None
    container: str = ""
    location: tuple[str, ...] = ()
    properties: Properties = field(default_factory=Properties)

    @property
    def placeholder(self) -> bool:
        """True when the element does not stand for one specific individual: its trimmed name starts with `*`."""
        return self.name.strip().startswith("*")


@dataclass(frozen=True)
class Relationship:
    """A modeled relationship. Its source and target are each the id of an element or of another relationship."""

    id: str
    type: str
    source: str
    target: str
    name: str = ""
    documentation: str = ""
    specialization: Specialization | None = None
    container: str = ""
    location: tuple[str, ...] = ()
    properties: Properties = field(default_factory=Properties)
    access_type: str | None = None
    influence_strength: str | None = None
    directed: bool = False


@dataclass(frozen=True)
class View:
    """A view, represented only by the elements and relationships that appear in it."""

    id: str
    name: str = ""
    documentation: str = ""
    container: str = ""
    location: tuple[str, ...] = ()
    element_ids: frozenset[str] = frozenset()
    relationship_ids: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Model:
    """One parsed model. Build it with `Model.build`, which checks that every reference resolves."""

    elements: Mapping[str, Element]
    relationships: Mapping[str, Relationship]
    views: Mapping[str, View]
    specializations: tuple[Specialization, ...]

    @classmethod
    def build(
        cls,
        elements: Iterable[Element] = (),
        relationships: Iterable[Relationship] = (),
        views: Iterable[View] = (),
        specializations: Iterable[Specialization] = (),
    ) -> Model:
        by_kind: dict[Kind, dict[str, object]] = {"element": {}, "relationship": {}, "view": {}}
        seen: set[str] = set()
        for kind, items in (("element", elements), ("relationship", relationships), ("view", views)):
            for item in items:
                if item.id in seen:
                    raise ValueError(f"duplicate id {item.id!r}")
                seen.add(item.id)
                by_kind[kind][item.id] = item

        concepts = by_kind["element"].keys() | by_kind["relationship"].keys()
        for rel in by_kind["relationship"].values():
            for end in (rel.source, rel.target):
                if end not in concepts:
                    raise ValueError(f"relationship {rel.id!r} refers to unknown id {end!r}")
        for view in by_kind["view"].values():
            for member in view.element_ids - by_kind["element"].keys():
                raise ValueError(f"view {view.id!r} refers to unknown element {member!r}")
            for member in view.relationship_ids - by_kind["relationship"].keys():
                raise ValueError(f"view {view.id!r} refers to unknown relationship {member!r}")

        return cls(
            elements=MappingProxyType(by_kind["element"]),
            relationships=MappingProxyType(by_kind["relationship"]),
            views=MappingProxyType(by_kind["view"]),
            specializations=tuple(dict.fromkeys(specializations)),
        )

    def kind_of(self, id_: str) -> Kind | None:
        """Whether an id names an element, a relationship, or a view; None when the model does not have it."""
        if id_ in self.elements:
            return "element"
        if id_ in self.relationships:
            return "relationship"
        if id_ in self.views:
            return "view"
        return None
