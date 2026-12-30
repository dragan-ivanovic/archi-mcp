"""Checks for src/archimate_mcp/sql_database.sdd."""

import io
import json
import time

import pytest

from archimate_mcp import queries
from archimate_mcp import sql_database as sql
from archimate_mcp.model import Element, Model, Properties, Relationship, Specialization, View
from archimate_mcp.model_store import ModelStore
from archimate_mcp.path_policy import PathPolicy


def element(id_, type_="ApplicationComponent", name=None, **kw):
    return Element(id=id_, type=type_, name=id_ if name is None else name, **kw)


def build(elements=(), relationships=(), views=(), specializations=()):
    return Model.build(elements=list(elements), relationships=list(relationships), views=list(views),
                       specializations=set(specializations))


def rows(model, statement, **kw):
    return sql.SqlDatabase(model).query(statement, **kw)["items"]


# Scenario: count of elements by type
def test_count_of_elements_by_type():
    m = build([element("a"), element("b"), element("s", "ApplicationService")])
    assert rows(m, "SELECT type, count(*) FROM elements GROUP BY type ORDER BY type") == [
        ["ApplicationComponent", 2], ["ApplicationService", 1]]


def test_result_gives_column_names():
    page = sql.SqlDatabase(build([element("a")])).query("SELECT id, name AS label FROM elements")
    assert page["columns"] == ["id", "label"]
    assert page["items"] == [["a", "a"]]


# Scenario: relationship ends joined to elements
def test_relationship_ends_joined_to_elements():
    m = build([element("c", name="Payments"), element("s", "ApplicationService", name="Pay")],
              [Relationship(id="r", type="ServingRelationship", source="c", target="s")])
    assert rows(m, """
        SELECT s.name, r.type, t.name FROM relationships r
        JOIN elements s ON s.id = r.source_id JOIN elements t ON t.id = r.target_id""") == [
        ["Payments", "ServingRelationship", "Pay"]]


# Scenario: relationship ends of either kind
def test_relationship_ends_of_either_kind():
    m = build(
        [element("o", "BusinessObject", name="Invoice"), element("c"), element("s", "ApplicationService")],
        [Relationship(id="serves", type="ServingRelationship", source="c", target="s"),
         Relationship(id="assoc", type="AssociationRelationship", source="o", target="serves")],
    )
    assert rows(m, """
        SELECT s.name, t.kind, t.type FROM relationships r
        JOIN concepts s ON s.id = r.source_id JOIN concepts t ON t.id = r.target_id
        WHERE r.id = 'assoc'""") == [["Invoice", "relationship", "ServingRelationship"]]
    assert rows(m, "SELECT source_kind, target_kind FROM relationships WHERE id = 'assoc'") == [
        ["element", "relationship"]]


def test_concepts_holds_every_element_and_relationship():
    m = build([element("a"), element("b")], [Relationship(id="r", type="FlowRelationship", source="a", target="b")])
    assert rows(m, "SELECT kind, count(*) FROM concepts GROUP BY kind ORDER BY kind") == [
        ["element", 2], ["relationship", 1]]


# Scenario: empty text is not NULL
def test_empty_text_is_not_null():
    m = build([element("j", "Junction", name=""), element("a")])
    assert rows(m, "SELECT id FROM elements WHERE name = ''") == [["j"]]
    assert rows(m, "SELECT count(*) FROM elements WHERE documentation IS NULL OR name IS NULL") == [[0]]


# Scenario: elements in no view
def test_elements_in_no_view():
    m = build([element("a"), element("b")], views=[View(id="v", name="V", element_ids=frozenset({"a"}))])
    assert rows(m, "SELECT id FROM elements WHERE id NOT IN (SELECT member_id FROM view_members)") == [["b"]]
    assert rows(m, "SELECT view_id, member_id, member_kind FROM view_members") == [["v", "a", "element"]]


# Scenario: repeated property key
def test_repeated_property_key():
    props = Properties.from_pairs([("owner", "Ana"), ("owner", "Ben")])
    m = build([element("a", properties=props)])
    assert rows(m, "SELECT owner_id, owner_kind, key, value, position FROM properties ORDER BY position") == [
        ["a", "element", "owner", "Ana", 0], ["a", "element", "owner", "Ben", 1]]


def test_relationship_properties_and_specializations():
    api = Specialization("API Call", "FlowRelationship")
    m = build([element("a"), element("b")],
              [Relationship(id="r", type="FlowRelationship", source="a", target="b", specialization=api,
                            properties=Properties.from_pairs([("protocol", "REST")]))],
              specializations=[api])
    assert rows(m, "SELECT owner_kind, key, value FROM properties") == [["relationship", "protocol", "REST"]]
    assert rows(m, "SELECT specialization FROM relationships") == [["API Call"]]
    assert rows(m, "SELECT name, concept_type FROM specializations") == [["API Call", "FlowRelationship"]]


# Scenario: access relationship without an access type
def test_access_relationship_without_an_access_type():
    m = build([element("a"), element("d", "DataObject")],
              [Relationship(id="unknown", type="AccessRelationship", source="a", target="d"),
               Relationship(id="reads", type="AccessRelationship", source="a", target="d", access_type="read")])
    assert rows(m, "SELECT id, access_type FROM relationships ORDER BY id") == [["reads", "read"], ["unknown", None]]


def test_columns_that_do_not_apply_are_null():
    m = build([element("a"), element("b")],
              [Relationship(id="f", type="FlowRelationship", source="a", target="b"),
               Relationship(id="as", type="AssociationRelationship", source="a", target="b", directed=True)])
    assert rows(m, "SELECT id, access_type, influence_strength, directed, specialization FROM relationships "
                   "ORDER BY id") == [["as", None, None, 1, None], ["f", None, None, None, None]]


# Scenario: placeholder in SQL
def test_placeholder_in_sql():
    m = build([element("p", name="*Payments"), element("a", name="Payments")])
    assert rows(m, "SELECT id, placeholder FROM elements ORDER BY id") == [["a", 0], ["p", 1]]


def test_folders():
    m = build([element("a", container="Application", location=("Sales", "Core/Ops"))])
    assert rows(m, "SELECT container, location FROM elements") == [["Application", '["Sales", "Core/Ops"]']]
    assert rows(m, "SELECT value FROM elements, json_each(elements.location) ORDER BY value") == [
        ["Core/Ops"], ["Sales"]]


def chain_model(*rels):
    """Relationships as (id, type without suffix, source, target); every end is an application component."""
    names = sorted({n for _, _, s, t in rels for n in (s, t)})
    return build([element(n) for n in names],
                 [Relationship(id=i, type=f"{ty}Relationship", source=s, target=t) for i, ty, s, t in rels])


# Scenario: derived relationships are separate from modeled ones
def test_derived_relationships_are_separate_from_modeled_ones():
    m = chain_model(("AB", "Composition", "A", "B"), ("BC", "Composition", "B", "C"))
    db = sql.SqlDatabase(m)
    assert db.query("SELECT count(*) FROM relationships")["items"] == [[2]]
    assert db.query("SELECT count(*) FROM derived_relationships")["items"] == [[1]]
    assert db.query("SELECT count(*) FROM concepts")["items"] == [[5]]


# Scenario: derived relationship in SQL
def test_derived_relationship_in_sql():
    m = chain_model(("AB", "Composition", "A", "B"), ("BC", "Composition", "B", "C"))
    assert rows(m, "SELECT type, source_id, target_id, chain, chain_length, specialization, access_type, "
                   "influence_strength FROM derived_relationships") == [
        ["CompositionRelationship", "A", "C", '["AB", "BC"]', 2, None, None, None]]


def test_derived_access_relationship_keeps_its_access_type():
    m = build([element("A"), element("B"), element("D", "DataObject")],
              [Relationship(id="AB", type="CompositionRelationship", source="A", target="B"),
               Relationship(id="BD", type="AccessRelationship", source="B", target="D", access_type="read")])
    assert rows(m, "SELECT type, source_id, target_id, access_type FROM derived_relationships") == [
        ["AccessRelationship", "A", "D", "read"]]


# Scenario: one row per chain
def test_one_row_per_chain():
    m = chain_model(("AB", "Composition", "A", "B"), ("AC", "Composition", "A", "C"),
                    ("BD", "Composition", "B", "D"), ("CD", "Composition", "C", "D"))
    db = sql.SqlDatabase(m)
    where = "FROM derived_relationships WHERE source_id = 'A' AND target_id = 'D'"
    assert db.query(f"SELECT chain {where} ORDER BY chain")["items"] == [['["AB", "BD"]'], ['["AC", "CD"]']]
    assert db.query(f"SELECT DISTINCT type, source_id, target_id {where}")["total"] == 1


# Scenario: same relationships as the derivation operations
@pytest.mark.parametrize("seed", range(40))
def test_same_relationships_as_the_derivation_operations(seed):
    import random

    from archimate_mcp import derivation

    rng = random.Random(seed)
    names = list("ABCDEFG")
    types = [*derivation.STRUCTURAL, *sorted(derivation.DEPENDENCY), "FlowRelationship", "TriggeringRelationship"]
    m = build([element(n) for n in names],
              [Relationship(id=f"r{i:02}", type=rng.choice(types), source=rng.choice(names), target=rng.choice(names))
               for i in range(rng.randint(4, 14))])
    expected = sorted(
        (x.type, x.source, x.target, list(x.chain))
        for n in names for x in derivation.relationships_of(m, n, max_length=4).derived
    )
    found = sql.SqlDatabase(m, max_chain_length=4).query(
        "SELECT type, source_id, target_id, chain FROM derived_relationships", limit=1000)["items"]
    assert sorted((ty, s, t, json.loads(c)) for ty, s, t, c in found) == expected


# Scenario: maximum chain length in SQL
def test_maximum_chain_length_in_sql():
    m = chain_model(("AB", "Composition", "A", "B"), ("BC", "Composition", "B", "C"), ("CD", "Composition", "C", "D"))
    where = "SELECT count(*) FROM derived_relationships WHERE source_id = 'A' AND target_id = 'D'"
    assert sql.SqlDatabase(m, max_chain_length=2).query(where)["items"] == [[0]]
    assert sql.SqlDatabase(m, max_chain_length=3).query(where)["items"] == [[1]]


# Scenario: derived relationships are computed only when read
def test_derived_relationships_are_computed_only_when_read(monkeypatch):
    from archimate_mcp import derivation

    calls = []
    real = derivation.derive_all
    monkeypatch.setattr(derivation, "derive_all", lambda *a, **kw: calls.append(1) or real(*a, **kw))
    db = sql.SqlDatabase(chain_model(("AB", "Composition", "A", "B"), ("BC", "Composition", "B", "C")))
    db.query("SELECT count(*) FROM elements")
    db.query("SELECT * FROM concepts")
    assert calls == []
    db.query("SELECT count(*) FROM derived_relationships")
    db.query("SELECT e.name FROM elements e JOIN derived_relationships d ON d.source_id = e.id")
    assert calls == [1]


# Scenario: deriving takes too long
def test_deriving_takes_too_long():
    db = sql.SqlDatabase(chain_model(("AB", "Composition", "A", "B"), ("BC", "Composition", "B", "C")))
    with pytest.raises(sql.SqlError, match="relationships_of.*relationships_between"):
        db.query("SELECT count(*) FROM derived_relationships", time_limit=0)
    started = time.monotonic()
    with pytest.raises(sql.SqlError, match="relationships_of"):
        db.query("SELECT * FROM derived_relationships")
    assert time.monotonic() - started < 0.5
    assert db.query("SELECT count(*) FROM elements")["items"] == [[3]]


def test_derived_relationships_cannot_be_changed():
    db = sql.SqlDatabase(chain_model(("AB", "Composition", "A", "B"), ("BC", "Composition", "B", "C")))
    db.query("SELECT count(*) FROM derived_relationships")
    with pytest.raises(sql.SqlError):
        db.query("DELETE FROM derived_relationships")
    assert db.query("SELECT count(*) FROM derived_relationships")["items"] == [[1]]


# Scenario: implicit plateau members in SQL
def test_implicit_plateau_members_in_sql():
    m = build([element("P", "Plateau"), element("A"), element("B")],
              [Relationship(id="pa", type="AggregationRelationship", source="P", target="A"),
               Relationship(id="f", type="FlowRelationship", source="A", target="B")])
    assert rows(m, "SELECT plateau_id, relationship_id, matched_end FROM implicit_plateau_members") == [
        ["P", "f", "source"]]


# Scenario: database follows the model file
def test_database_follows_the_model_file(tmp_path):
    path = tmp_path / "m.archimate"
    template = """<?xml version="1.0" encoding="UTF-8"?>
<archimate:model xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
    xmlns:archimate="http://www.archimatetool.com/archimate" name="t" id="m">
  <folder name="Application" id="f" type="application">{}</folder>
</archimate:model>
"""
    one = '<element xsi:type="archimate:ApplicationComponent" name="A" id="a"/>'
    two = one + '<element xsi:type="archimate:ApplicationComponent" name="B" id="b"/>'
    path.write_text(template.format(one))
    store = ModelStore(PathPolicy.from_allowed_dirs([str(tmp_path)], log=io.StringIO()))
    databases = sql.SqlDatabases()
    ask = lambda: databases.get(str(path), store.get(str(path))).query("SELECT id FROM elements ORDER BY id")["items"]
    assert ask() == [["a"]]
    first = databases.get(str(path), store.get(str(path)))
    assert databases.get(str(path), store.get(str(path))) is first  # built once per version of the model
    path.write_text(template.format(two))
    assert ask() == [["a"], ["b"]]


# Scenario: writing statement rejected
def test_writing_statement_rejected():
    db = sql.SqlDatabase(build([element("a"), element("b")]))
    for statement in ["DELETE FROM elements", "UPDATE elements SET name = 'x'", "INSERT INTO elements(id) VALUES ('z')",
                      "DROP TABLE elements", "CREATE TABLE t(x)", "CREATE TEMP TABLE t(x)",
                      "CREATE INDEX i ON elements(name)", "BEGIN", "VACUUM"]:
        with pytest.raises(sql.SqlError):
            db.query(statement)
    assert db.query("SELECT id FROM elements ORDER BY id")["items"] == [["a"], ["b"]]


# Scenario: attaching a database rejected
def test_attaching_a_database_rejected(tmp_path):
    db = sql.SqlDatabase(build([element("a")]))
    for statement in [f"ATTACH DATABASE '{tmp_path / 'x.db'}' AS x", f"VACUUM INTO '{tmp_path / 'y.db'}'"]:
        with pytest.raises(sql.SqlError):
            db.query(statement)
    assert list(tmp_path.iterdir()) == []


# Scenario: changing a setting rejected
def test_changing_a_setting_rejected():
    db = sql.SqlDatabase(build([element("a")]))
    for statement in ["PRAGMA query_only = 0", "PRAGMA journal_mode = WAL", "PRAGMA writable_schema = 1"]:
        with pytest.raises(sql.SqlError):
            db.query(statement)
    with pytest.raises(sql.SqlError):
        db.query("DELETE FROM elements")


def test_schema_can_be_inspected():
    db = sql.SqlDatabase(build([element("a")]))
    names = [r[0] for r in db.query("SELECT name FROM pragma_table_info('elements')")["items"]]
    assert names[:3] == ["id", "type", "name"]
    assert db.query("SELECT count(*) FROM sqlite_master WHERE type = 'table'")["items"] == [[8]]


def test_extensions_cannot_be_loaded():
    with pytest.raises(sql.SqlError):
        sql.SqlDatabase(build([element("a")])).query("SELECT load_extension('/tmp/x')")


# Scenario: several statements rejected
def test_several_statements_rejected():
    with pytest.raises(sql.SqlError):
        sql.SqlDatabase(build([element("a")])).query("SELECT 1; SELECT 2")


# Scenario: query that runs too long
def test_query_that_runs_too_long():
    db = sql.SqlDatabase(build([element("a")]))
    endless = "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT count(*) FROM c"
    started = time.monotonic()
    with pytest.raises(sql.SqlError, match="stopped after 0.2 seconds"):
        db.query(endless, time_limit=0.2)
    assert time.monotonic() - started < 2
    assert db.query("SELECT count(*) FROM elements")["items"] == [[1]]


def test_default_time_limit_is_five_seconds():
    assert sql.TIME_LIMIT == 5
    assert any("5 seconds" in note for note in sql.describe_schema()["notes"])


def test_time_limit_given_when_the_database_is_built():
    db = sql.SqlDatabase(build([element("a")]), time_limit=0.2)
    endless = "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT count(*) FROM c"
    with pytest.raises(sql.SqlError, match="stopped after 0.2 seconds"):
        db.query(endless)
    assert any("0.2 seconds" in note for note in sql.describe_schema(time_limit=0.2)["notes"])


# Scenario: SQL error
def test_sql_error():
    with pytest.raises(sql.SqlError, match="nme"):
        sql.SqlDatabase(build([element("a")])).query("SELECT nme FROM elements")


# Scenario: paged SQL result
def test_paged_sql_result():
    db = sql.SqlDatabase(build([element(f"e{i:03}") for i in range(150)]))
    page = db.query("SELECT id FROM elements ORDER BY id")
    assert (len(page["items"]), page["total"], page["limit"], page["offset"]) == (100, 150, 100, 0)
    rest = db.query("SELECT id FROM elements ORDER BY id", limit=100, offset=100)
    assert rest["items"][0] == ["e100"] and len(rest["items"]) == 50
    with pytest.raises(queries.QueryError):
        db.query("SELECT id FROM elements", limit=0)


def test_values_are_json_ready():
    assert rows(build([element("a")]), "SELECT x'00ff', 1.5, NULL") == [["00ff", 1.5, None]]


# Scenario: schema description
def test_schema_description():
    db = sql.SqlDatabase(build([element("a")]))
    described = {t["name"]: [c["name"] for c in t["columns"]] for t in sql.describe_schema()["tables"]}
    actual = {}
    for (name,) in db.query("SELECT name FROM sqlite_master WHERE type IN ('table', 'view') ORDER BY name")["items"]:
        actual[name] = [c for (c,) in db.query(f"SELECT name FROM pragma_table_info('{name}')")["items"]]
    assert described == actual
    description = sql.describe_schema()
    assert all(t["description"] and all(c["description"] for c in t["columns"]) for t in description["tables"])
    assert description["joins"]


def test_large_result_keeps_only_the_page_in_memory():
    import tracemalloc

    db = sql.SqlDatabase(build([element("a")]))
    many = ("WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c WHERE x < 200000) "
            "SELECT x, printf('%.100c', 'x') FROM c")
    tracemalloc.start()
    try:
        page = db.query(many, limit=10)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert page["total"] == 200_000 and len(page["items"]) == 10
    assert peak < 2_000_000  # keeping every row would take tens of megabytes
