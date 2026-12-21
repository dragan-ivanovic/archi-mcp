"""Turn the bytes of an Archi `.archimate` file into a model.

The reader never opens files: it parses bytes it is given. DTDs are refused outright, so neither external entities
nor entity expansion can take effect.
"""

from __future__ import annotations

import sys
from xml.etree.ElementTree import Element as XmlNode
from xml.etree.ElementTree import ParseError

import defusedxml.ElementTree as SafeTree
from defusedxml import DefusedXmlException

from archimate_mcp.model import Element, Model, Properties, Relationship, Specialization, View

XSI_TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"
VIEW_TYPE = "ArchimateDiagramModel"
SKETCH_TYPE = "SketchModel"

# Archi stores the access type as a code (IAccessRelationship). A missing attribute is left as no access type.
ACCESS_TYPES = {"0": "write", "1": "read", "2": "unspecified", "3": "read_write"}


class ReaderError(ValueError):
    """The file is not a readable Archi model."""


def read_model(data: bytes) -> Model:
    try:
        root = SafeTree.fromstring(data, forbid_dtd=True)
    except (DefusedXmlException, ParseError) as exc:
        raise ReaderError(f"model file rejected: {type(exc).__name__}") from None

    profiles = {
        p.get("id", ""): Specialization(p.get("name", ""), p.get("conceptType", ""))
        for p in root.findall("profile")
    }
    elements: list[Element] = []
    relationships: list[Relationship] = []
    views: list[View] = []

    for top in root.findall("folder"):
        container = top.get("name", "")
        for node, location in _walk(top, ()):
            kind = _type(node)
            common = {
                "id": node.get("id", ""),
                "name": node.get("name", ""),
                "documentation": _documentation(node),
                "container": container,
                "location": location,
            }
            if kind == VIEW_TYPE:
                element_ids, relationship_ids = _view_members(node)
                views.append(View(**common, element_ids=element_ids, relationship_ids=relationship_ids))
                continue
            if kind == SKETCH_TYPE or ":" in kind:
                continue  # Sketch and canvas views hold no ArchiMate concepts.
            detail = {
                "type": kind,
                "specialization": _specialization(node, profiles),
                "properties": _properties(node),
            }
            if kind.endswith("Relationship"):
                access = node.get("accessType")
                relationships.append(
                    Relationship(
                        **common,
                        **detail,
                        source=node.get("source", ""),
                        target=node.get("target", ""),
                        access_type=ACCESS_TYPES.get(access, access) if access is not None else None,
                        influence_strength=node.get("strength"),
                        directed=node.get("directed") == "true",
                    )
                )
            else:
                elements.append(Element(**common, **detail))

    try:
        return Model.build(elements, relationships, views, profiles.values())
    except ValueError as exc:
        raise ReaderError(f"model file rejected: {exc}") from None


def _walk(folder: XmlNode, location: tuple[str, ...]):
    """Yield every concept and view in a level 1 folder, with the sub-folder names below that folder."""
    for child in folder:
        if child.tag == "folder":
            yield from _walk(child, (*location, child.get("name", "")))
        elif child.tag == "element":
            yield child, location


def _type(node: XmlNode) -> str:
    value = node.get(XSI_TYPE, "")
    return value.split(":", 1)[1] if value.startswith("archimate:") else value


def _documentation(node: XmlNode) -> str:
    doc = node.find("documentation")
    return doc.text or "" if doc is not None else ""


def _properties(node: XmlNode) -> Properties:
    return Properties.from_pairs((p.get("key", ""), p.get("value", "")) for p in node.findall("property"))


def _specialization(node: XmlNode, profiles: dict[str, Specialization]) -> Specialization | None:
    ids = node.get("profiles", "").split()
    if not ids:
        return None
    unknown = [i for i in ids if i not in profiles]
    if unknown:
        raise ReaderError(f"model file rejected: {node.get('id')!r} uses undefined profile {unknown[0]!r}")
    if len(ids) > 1:
        print(
            f"warning: {node.get('id')!r} lists {len(ids)} profiles; only the first, "
            f"{profiles[ids[0]].name!r}, is used",
            file=sys.stderr,
        )
    return profiles[ids[0]]


def _view_members(view: XmlNode) -> tuple[frozenset[str], frozenset[str]]:
    """Collect the concepts drawn anywhere in a view, however deeply nested in groups or other elements."""
    element_ids = {n.get("archimateElement") for n in view.iter("child")} - {None}
    relationship_ids = {n.get("archimateRelationship") for n in view.iter("sourceConnection")} - {None}
    return frozenset(element_ids), frozenset(relationship_ids)
