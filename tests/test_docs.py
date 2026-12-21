"""Checks for the documentation scenarios in specdd-primer.sdd."""

import re
from pathlib import Path

import pytest

from archimate_mcp import sql_database as sql
from archimate_mcp.model import Element, Model, Properties, Relationship, Specialization, View

DOCS = Path(__file__).parent.parent / "docs"
START, END = "<!-- generated:sql-schema:start -->\n", "<!-- generated:sql-schema:end -->"


def generated_part(text):
    return text[text.index(START) + len(START):text.index(END)]


# Scenario: SQL reference matches the database
def test_sql_reference_matches_the_database():
    text = (DOCS / "sql-reference.md").read_text()
    assert generated_part(text) == sql.schema_markdown(), (
        "docs/sql-reference.md is out of date: replace the generated part with the output of "
        "`python -c 'from archimate_mcp.sql_database import schema_markdown; print(schema_markdown(), end=\"\")'`"
    )


def example_model():
    core = Specialization("Core", "ApplicationComponent")
    elements = [
        Element(id="hub", type="ApplicationComponent", name="Payments Hub", specialization=core,
                container="Application", location=("Sales",), properties=Properties.from_pairs([("owner", "Ana")])),
        Element(id="api", type="ApplicationComponent", name="Payments API"),
        Element(id="svc", type="ApplicationService", name="Pay"),
        Element(id="proc", type="BusinessProcess", name="Loan Booking"),
        Element(id="data", type="DataObject", name="Customer"),
        Element(id="todo", type="ApplicationComponent", name="*New System"),
    ]
    relationships = [
        Relationship(id="r1", type="CompositionRelationship", source="hub", target="api"),
        Relationship(id="r2", type="ServingRelationship", source="api", target="proc"),
        Relationship(id="r3", type="AccessRelationship", source="api", target="data"),
        Relationship(id="r4", type="ServingRelationship", source="hub", target="svc"),
        Relationship(id="r5", type="AssociationRelationship", source="data", target="r2"),
    ]
    views = [View(id="v1", name="Landscape", element_ids=frozenset({"hub", "api"}), relationship_ids=frozenset({"r1"}))]
    return Model.build(elements=elements, relationships=relationships, views=views, specializations={core})


EXAMPLES = re.findall(r"```sql\n(.*?)```", (DOCS / "sql-reference.md").read_text(), re.S)


# Scenario: SQL examples run
@pytest.mark.parametrize("example", EXAMPLES, ids=[f"example-{i + 1}" for i in range(len(EXAMPLES))])
def test_sql_examples_run(example):
    page = sql.SqlDatabase(example_model()).query(example.strip().rstrip(";"))
    assert page["columns"]


DEPENDENCY_QUERY = next(example for example in EXAMPLES if "depends AS" in example)
FORWARD = "SELECT dependency AS from_id, dependent AS to_id"
REVERSED = "SELECT dependent AS from_id, dependency AS to_id"


def dependency_model(*relationships):
    """Elements named by their ids, connected by (type, source, target) or (type, source, target, access type)."""
    ids = dict.fromkeys(end for _, *ends in relationships for end in ends[:2])
    return Model.build(
        elements=[Element(id=i, type="ApplicationComponent", name="Payments Hub" if i == "X" else i) for i in ids],
        relationships=[
            Relationship(id=f"r{n}", type=f"{kind}Relationship", source=source, target=target,
                         access_type=access[0] if access else None)
            for n, (kind, source, target, *access) in enumerate(relationships)
        ],
        views=[], specializations=set(),
    )


def reached(model, *, reverse=False):
    """What the dependency query returns, as {id: (distance, via, derived)}."""
    assert DEPENDENCY_QUERY.count(FORWARD) == 1
    query = DEPENDENCY_QUERY.replace(FORWARD, REVERSED) if reverse else DEPENDENCY_QUERY
    page = sql.SqlDatabase(model).query(query.strip().rstrip(";"), limit=1000)
    rows = [dict(zip(page["columns"], row)) for row in page["items"]]
    assert len(rows) == len({row["id"] for row in rows})
    return {row["id"]: (row["distance"], row["via_id"], row["derived"]) for row in rows}


def test_dependency_query_follows_each_type_in_its_direction():
    for kind in ["Serving", "Realization", "Assignment", "Triggering", "Flow", "Influence"]:
        model = dependency_model((kind, "X", "B"), (kind, "A", "X"))
        assert set(reached(model)) >= {"B"} and "A" not in reached(model), kind
        assert set(reached(model, reverse=True)) == {"A"}, kind
    for kind in ["Composition", "Aggregation"]:
        assert set(reached(dependency_model((kind, "W", "X")))) == {"W"}, kind


def test_dependency_query_reads_access_by_its_type():
    model = dependency_model(("Access", "reader", "X", "read"), ("Access", "writer", "X", "write"),
                             ("Access", "both", "X", "read_write"), ("Access", "unknown", "X"),
                             ("Access", "unspecified", "X", "unspecified"))
    assert set(reached(model)) == {"reader", "both"}
    assert set(reached(model, reverse=True)) == {"writer", "both"}


def test_dependency_query_follows_indirect_dependencies_and_loops():
    model = dependency_model(("Serving", "X", "B"), ("Serving", "B", "C"), ("Serving", "C", "X"))
    assert reached(model) == {"B": (1, "X", 0), "C": (2, "B", 0)}
    assert reached(model, reverse=True) == {"C": (1, "X", 0), "B": (2, "C", 0)}


def test_dependency_query_starts_from_the_parts_too():
    model = dependency_model(("Composition", "X", "M"), ("Access", "reader", "M", "read"), ("Serving", "S", "M"),
                             ("Serving", "M", "P"))
    assert reached(model)["reader"] == (1, "M", 0)
    assert reached(model)["P"] == (1, "M", 0)  # the modeled link is preferred to the derived one from X
    assert reached(model, reverse=True) == {"S": (1, "M", 0)}


def test_dependency_query_uses_derived_relationships():
    model = dependency_model(("Realization", "X", "service"), ("Serving", "service", "P"))
    assert reached(model) == {"service": (1, "X", 0), "P": (1, "X", 1)}


def test_dependency_query_stops_at_distance_10():
    names = ["X", *(f"e{n}" for n in range(1, 13))]
    found = reached(dependency_model(*(("Serving", a, b) for a, b in zip(names, names[1:]))))
    assert max(distance for distance, *_ in found.values()) == 10


def test_skill_has_the_same_dependency_query():
    skill = (DOCS.parent / "skills" / "archimate-mcp" / "SKILL.md").read_text(encoding="utf-8")
    assert re.findall(r"```sql\n(.*?)```", skill, re.S) == [DEPENDENCY_QUERY]


def test_sql_reference_has_examples():
    assert len(EXAMPLES) >= 10


def test_docs_link_to_each_other():
    readme = (DOCS.parent / "README.md").read_text()
    for page in ["docs/user-guide.md", "docs/derivation.md", "docs/sql-reference.md"]:
        assert page in readme


# Scenario: version badge matches the package version
def test_version_badge_matches_the_package_version():
    import tomllib

    version = tomllib.loads((DOCS.parent / "pyproject.toml").read_text())["project"]["version"]
    readme = (DOCS.parent / "README.md").read_text()
    assert f"img.shields.io/badge/version-{version}-blue" in readme, f"update the README's version badge to {version}"
