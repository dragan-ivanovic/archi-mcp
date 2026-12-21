"""Answer read requests against one model.

Every function takes a parsed model and returns plain JSON-ready values with snake_case fields. Nothing here knows
about MCP: the server turns a QueryError into a tool error.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import Any

from archimate_mcp.model import Element, Model, Relationship, View

DEFAULT_LIMIT = 100
MAX_LIMIT = 1000

# ArchiMate 3.2 types, spelled as Archi names them (taken from Archi's archimate.ecore).
ELEMENT_TYPES = frozenset(
    """
    ApplicationCollaboration ApplicationComponent ApplicationEvent ApplicationFunction ApplicationInteraction
    ApplicationInterface ApplicationProcess ApplicationService Artifact Assessment BusinessActor BusinessCollaboration
    BusinessEvent BusinessFunction BusinessInteraction BusinessInterface BusinessObject BusinessProcess BusinessRole
    BusinessService Capability CommunicationNetwork Constraint Contract CourseOfAction DataObject Deliverable Device
    DistributionNetwork Driver Equipment Facility Gap Goal Grouping ImplementationEvent Junction Location Material
    Meaning Node Outcome Path Plateau Principle Product Representation Requirement Resource Stakeholder SystemSoftware
    TechnologyCollaboration TechnologyEvent TechnologyFunction TechnologyInteraction TechnologyInterface
    TechnologyProcess TechnologyService Value ValueStream WorkPackage
    """.split()
)
RELATIONSHIP_TYPES = frozenset(
    """
    AccessRelationship AggregationRelationship AssignmentRelationship AssociationRelationship CompositionRelationship
    FlowRelationship InfluenceRelationship RealizationRelationship ServingRelationship SpecializationRelationship
    TriggeringRelationship
    """.split()
)
ALL_TYPES = ELEMENT_TYPES | RELATIONSHIP_TYPES

Record = dict[str, Any]
Page = dict[str, Any]


class QueryError(ValueError):
    """A request that cannot be answered as asked: an unknown id, an unknown type, or bad paging values."""


# --- full records


def get_element(model: Model, id_: str) -> Record:
    element = model.elements.get(id_)
    if element is None:
        raise QueryError(f"the model has no element with the id {id_!r}")
    return {**element_summary(element), "documentation": element.documentation, "placeholder": element.placeholder,
            **_folder(element), "properties": _properties(element)}


def get_relationship(model: Model, id_: str) -> Record:
    rel = model.relationships.get(id_)
    if rel is None:
        raise QueryError(f"the model has no relationship with the id {id_!r}")
    record = {**relationship_summary(rel), "source": relationship_end(model, rel.source), "target": relationship_end(model, rel.target),
              "documentation": rel.documentation, **_folder(rel), "properties": _properties(rel)}
    if rel.type == "AccessRelationship":
        record["access_type"] = rel.access_type
    if rel.type == "InfluenceRelationship":
        record["influence_strength"] = rel.influence_strength
    if rel.type == "AssociationRelationship":
        record["directed"] = rel.directed
    return record


def get_view(model: Model, id_: str) -> Record:
    view = model.views.get(id_)
    if view is None:
        raise QueryError(f"the model has no view with the id {id_!r}")
    return {**_view_summary(view), "documentation": view.documentation, **_folder(view)}


# --- finding


def find_elements(
    model: Model,
    *,
    name: str | None = None,
    types: Sequence[str] | None = None,
    specialization: str | None = None,
    container: str | None = None,
    location: Sequence[str] | None = None,
    placeholder: bool | None = None,
    property_key: str | None = None,
    property_value: str | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> Page:
    tests = _common_tests(name, types, specialization, container, location, property_key, property_value)
    if placeholder is not None:
        tests.append(lambda e: e.placeholder is placeholder)
    return _page(_matching(model.elements.values(), tests), element_summary, limit, offset)


def find_relationships(
    model: Model,
    *,
    name: str | None = None,
    types: Sequence[str] | None = None,
    specialization: str | None = None,
    container: str | None = None,
    location: Sequence[str] | None = None,
    property_key: str | None = None,
    property_value: str | None = None,
    source: str | None = None,
    target: str | None = None,
    connected_to: str | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> Page:
    tests = _common_tests(name, types, specialization, container, location, property_key, property_value)
    if source is not None:
        tests.append(lambda r: r.source == source)
    if target is not None:
        tests.append(lambda r: r.target == target)
    if connected_to is not None:
        tests.append(lambda r: connected_to in (r.source, r.target))
    return _page(_matching(model.relationships.values(), tests), relationship_summary, limit, offset)


def find_views(
    model: Model,
    *,
    name: str | None = None,
    container: str | None = None,
    location: Sequence[str] | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> Page:
    tests = _common_tests(name, None, None, container, location, None, None)
    return _page(_matching(model.views.values(), tests), _view_summary, limit, offset)


# --- specializations and views


def list_specializations(
    model: Model, *, types: Sequence[str] | None = None, limit: int | None = None, offset: int = 0
) -> Page:
    wanted = checked_types(types)
    counts: dict[tuple[str, str], int] = {}
    for item in (*model.elements.values(), *model.relationships.values()):
        if item.specialization is not None:
            key = (item.specialization.name, item.specialization.concept_type)
            counts[key] = counts.get(key, 0) + 1
    rows = [
        {"name": s.name, "type": s.concept_type, "count": counts.get((s.name, s.concept_type), 0)}
        for s in model.specializations
        if wanted is None or s.concept_type in wanted
    ]
    rows.sort(key=lambda r: (r["name"], r["type"]))
    return paginate(rows, limit, offset)


def view_contents(model: Model, view_id: str, *, limit: int | None = None, offset: int = 0) -> Page:
    view = model.views.get(view_id)
    if view is None:
        raise QueryError(f"the model has no view with the id {view_id!r}")
    members = [*(model.elements[i] for i in view.element_ids), *(model.relationships[i] for i in view.relationship_ids)]
    return _page(members, _summary, limit, offset)


def views_containing(model: Model, id_: str, *, limit: int | None = None, offset: int = 0) -> Page:
    kind = model.kind_of(id_)
    if kind not in ("element", "relationship"):
        raise QueryError(f"the model has no element or relationship with the id {id_!r}")
    found = [v for v in model.views.values() if id_ in v.element_ids or id_ in v.relationship_ids]
    return _page(found, _view_summary, limit, offset)


# --- helpers


def element_summary(e: Element) -> Record:
    return {"id": e.id, "name": e.name, "type": e.type, "specialization": _spec_name(e)}


def relationship_summary(r: Relationship) -> Record:
    return {"id": r.id, "name": r.name, "type": r.type, "specialization": _spec_name(r),
            "source": r.source, "target": r.target}


def _view_summary(v: View) -> Record:
    return {"id": v.id, "name": v.name}


def _summary(item: Element | Relationship) -> Record:
    return relationship_summary(item) if isinstance(item, Relationship) else element_summary(item)


def _spec_name(item: Element | Relationship) -> str | None:
    return item.specialization.name if item.specialization else None


def _folder(item: Element | Relationship | View) -> Record:
    return {"container": item.container, "location": list(item.location)}


def _properties(item: Element | Relationship) -> Record:
    return {key: list(values) for key, values in item.properties.items()}


def relationship_end(model: Model, id_: str) -> Record:
    """The id, kind, name, and type of the element or relationship at one end of a relationship."""
    item = model.elements.get(id_) or model.relationships[id_]
    kind = "element" if isinstance(item, Element) else "relationship"
    return {"id": id_, "kind": kind, "name": item.name, "type": item.type}


def checked_types(types: Sequence[str] | None) -> frozenset[str] | None:
    """The types as a set, or QueryError listing the valid ArchiMate 3.2 types when one is unknown."""
    if types is None:
        return None
    unknown = [t for t in types if t not in ALL_TYPES]
    if unknown:
        raise QueryError(
            f"unknown ArchiMate 3.2 type {unknown[0]!r}. Element types: {', '.join(sorted(ELEMENT_TYPES))}. "
            f"Relationship types: {', '.join(sorted(RELATIONSHIP_TYPES))}."
        )
    return frozenset(types)


def _common_tests(
    name: str | None,
    types: Sequence[str] | None,
    specialization: str | None,
    container: str | None,
    location: Sequence[str] | None,
    property_key: str | None,
    property_value: str | None,
) -> list[Callable[[Any], bool]]:
    tests: list[Callable[[Any], bool]] = []
    wanted = checked_types(types)
    if name is not None:
        needle = name.casefold()
        tests.append(lambda i: needle in i.name.casefold())
    if wanted is not None:
        tests.append(lambda i: i.type in wanted)
    if specialization is not None:
        tests.append(lambda i: i.specialization is not None and i.specialization.name == specialization)
    if container is not None:
        tests.append(lambda i: i.container == container)
    if location is not None:
        prefix = tuple(location)
        tests.append(lambda i: i.location[: len(prefix)] == prefix)
    if property_key is not None:
        tests.append(
            lambda i: property_key in i.properties
            and (property_value is None or property_value in i.properties[property_key])
        )
    return tests


def _matching(items: Iterable[Any], tests: list[Callable[[Any], bool]]) -> list[Any]:
    return [i for i in items if all(t(i) for t in tests)]


def _page(items: list[Any], summarize: Callable[[Any], Record], limit: int | None, offset: int) -> Page:
    ordered = sorted(items, key=lambda i: (i.name, i.id))
    limit, offset = _bounds(limit, offset)
    return {"items": [summarize(i) for i in ordered[offset : offset + limit]], "total": len(ordered),
            "limit": limit, "offset": offset}


def paginate(rows: list[Record], limit: int | None, offset: int) -> Page:
    """Return one page of rows that are already in order, with the total count."""
    limit, offset = _bounds(limit, offset)
    return {"items": rows[offset : offset + limit], "total": len(rows), "limit": limit, "offset": offset}


def _bounds(limit: int | None, offset: int) -> tuple[int, int]:
    limit = DEFAULT_LIMIT if limit is None else limit
    if not 1 <= limit <= MAX_LIMIT:
        raise QueryError(f"limit must be between 1 and {MAX_LIMIT}, not {limit}")
    if offset < 0:
        raise QueryError(f"offset must not be negative, not {offset}")
    return limit, offset
