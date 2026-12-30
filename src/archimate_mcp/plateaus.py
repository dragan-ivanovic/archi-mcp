"""Find the members of a plateau.

Explicit members are what the plateau aggregates or is composed of. The Endpoint Membership rule adds, on request,
implicit members: relationships with a source or target that is a member. They touch the plateau; the model does not
say that they exist in the architecture state it stands for.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

from archimate_mcp import queries
from archimate_mcp.model import Model, Relationship

MatchedEnd = Literal["source", "target", "both"]
ImplicitOption = Literal["off", "either", "both"]

MEMBERSHIP_TYPES = frozenset({"AggregationRelationship", "CompositionRelationship"})
IMPLEMENTATION_AND_MIGRATION = frozenset({"Plateau", "Gap", "WorkPackage", "Deliverable", "ImplementationEvent"})


@dataclass(frozen=True)
class ImplicitMember:
    plateau: str
    relationship: str
    matched_end: MatchedEnd


@dataclass(frozen=True)
class _Joined:
    """Relationships that count as one because junctions join them; a relationship at no junction is alone in one."""

    relationships: tuple[str, ...]
    sources: frozenset[str]
    targets: frozenset[str]


def plateau_members(
    model: Model, plateau_id: str, *, implicit: ImplicitOption = "off", limit: int | None = None, offset: int = 0
) -> queries.Page:
    """One page of summaries of a plateau's members, ordered by name, then id, each marked explicit or implicit."""
    if implicit not in ("off", "either", "both"):
        raise queries.QueryError(f"implicit must be off, either, or both, not {implicit!r}")
    if _element_type(model, plateau_id) != "Plateau":
        raise queries.QueryError(f"the model has no plateau with the id {plateau_id!r}")
    matched: dict[str, MatchedEnd | None] = dict.fromkeys(_explicit_members(model)[plateau_id])
    if implicit != "off":
        matched |= {
            m.relationship: m.matched_end
            for m in _implicit_members(plateau_id, frozenset(matched), _joined_at(model))
            if implicit == "either" or m.matched_end == "both"
        }
    items = [model.elements.get(i) or model.relationships[i] for i in matched]
    rows = []
    for item in sorted(items, key=lambda i: (i.name, i.id)):
        is_relationship = isinstance(item, Relationship)
        summary = queries.relationship_summary(item) if is_relationship else queries.element_summary(item)
        end = matched[item.id]
        rows.append({**summary, "membership": "implicit" if end else "explicit", "matched_end": end})
    return queries.paginate(rows, limit, offset)


def all_implicit_members(model: Model) -> Iterator[ImplicitMember]:
    """The implicit members of every plateau in the model."""
    joined_at = _joined_at(model)
    for plateau_id, explicit in _explicit_members(model).items():
        yield from _implicit_members(plateau_id, frozenset(explicit), joined_at)


def _element_type(model: Model, id_: str) -> str | None:
    element = model.elements.get(id_)
    return element.type if element else None


def _explicit_members(model: Model) -> defaultdict[str, set[str]]:
    """The ids of each plateau's explicit members, for the plateaus that have any."""
    members: defaultdict[str, set[str]] = defaultdict(set)
    for rel in model.relationships.values():
        if rel.type in MEMBERSHIP_TYPES and _element_type(model, rel.source) == "Plateau":
            members[rel.source].add(rel.target)
    return members


def _joined_at(model: Model) -> dict[str, list[_Joined]]:
    """The relationships that can be implicit members, joined at junctions, by the id of each source and target."""
    eligible = [
        r for r in model.relationships.values()
        if not {_element_type(model, r.source), _element_type(model, r.target)} & IMPLEMENTATION_AND_MIGRATION
    ]
    at_junction: defaultdict[str, list[Relationship]] = defaultdict(list)
    for rel in eligible:
        for end in {rel.source, rel.target}:
            if _element_type(model, end) == "Junction":
                at_junction[end].append(rel)

    index: defaultdict[str, list[_Joined]] = defaultdict(list)
    seen: set[str] = set()
    for start in eligible:
        if start.id in seen:
            continue
        seen.add(start.id)
        group = [start]
        for rel in group:  # grows while relationships at the same junctions are found
            for end in (rel.source, rel.target):
                for other in at_junction.pop(end, ()):
                    if other.id not in seen:
                        seen.add(other.id)
                        group.append(other)
        joined = _Joined(
            tuple(r.id for r in group),
            frozenset(r.source for r in group if _element_type(model, r.source) != "Junction"),
            frozenset(r.target for r in group if _element_type(model, r.target) != "Junction"),
        )
        for end in joined.sources | joined.targets:
            index[end].append(joined)
    return index


def _implicit_members(
    plateau_id: str, explicit: frozenset[str], joined_at: dict[str, list[_Joined]]
) -> Iterator[ImplicitMember]:
    members = set(explicit)
    touched: dict[_Joined, None] = {}  # a dict keeps the order in which they are found
    queue = list(explicit)
    for member in queue:  # grows, because a relationship can connect to a relationship that becomes a member
        for joined in joined_at.get(member, ()):
            if joined not in touched:
                touched[joined] = None
                new = [r for r in joined.relationships if r not in members]
                members.update(new)
                queue.extend(new)

    # Only now is it known which ends are members. An end is fully in the plateau when it is an explicit member or a
    # relationship matched at both ends, so repeat until no further relationship is matched at both.
    fully_in = set(explicit)
    both: set[_Joined] = set()
    while found := [
        j for j in touched
        if j not in both and not fully_in.isdisjoint(j.sources) and not fully_in.isdisjoint(j.targets)
    ]:
        both.update(found)
        fully_in.update(r for j in found for r in j.relationships)
    for joined in touched:
        end = "both" if joined in both else _single_end(joined, fully_in, members)
        for relationship in joined.relationships:
            if relationship not in explicit:
                yield ImplicitMember(plateau_id, relationship, end)


def _single_end(joined: _Joined, fully_in: set[str], members: set[str]) -> MatchedEnd:
    """The end that is fully in the plateau, or else the one that is a member, the source first."""
    for inside in (fully_in, members):
        if not inside.isdisjoint(joined.sources):
            return "source"
        if not inside.isdisjoint(joined.targets):
            return "target"
    raise AssertionError("only relationships with a member at one end are looked at")
