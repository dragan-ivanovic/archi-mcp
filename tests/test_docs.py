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
