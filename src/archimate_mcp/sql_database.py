"""Answer read-only SQL queries against an in-memory SQLite database built from a parsed model.

The database is built once per parsed model and never written to a file. Queries can only read: an authorizer allows
selecting, reading, functions, recursive queries, and a few pragmas that describe the schema, and denies everything
else, so writes, schema changes, attached databases, and setting changes are rejected by SQLite itself. A progress
handler stops a query that runs past its time limit.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from typing import Any

from archimate_mcp import derivation, plateaus, queries
from archimate_mcp.model import Element, Model, Relationship

TIME_LIMIT = 5  # seconds, when the server gives no --sql-timeout
DEFAULT_MAX_CHAIN_LENGTH = 5
DERIVED = "derived_relationships"
_PROGRESS_STEPS = 10_000  # SQLite virtual-machine steps between time checks

_ALLOWED_ACTIONS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}
_SCHEMA_PRAGMAS = {"table_info", "table_xinfo", "index_list", "index_info", "index_xinfo"}


class SqlError(ValueError):
    """A SQL query that cannot be run: it does not only read, it fails in SQLite, or it runs too long."""


# --- schema


@dataclass(frozen=True)
class Column:
    name: str
    sql_type: str
    description: str


@dataclass(frozen=True)
class Table:
    name: str
    description: str
    columns: tuple[Column, ...]
    primary_key: tuple[str, ...] = ()


def _c(name: str, sql_type: str, description: str) -> Column:
    return Column(name, sql_type, description)


_FOLDER = (
    _c("container", "TEXT", "Name of the top-level folder."),
    _c("location", "TEXT", 'JSON array of the sub-folder names below the container, such as ["Sales", "Core"]; '
                           "search it with json_each."),
)

TABLES = (
    Table("elements", "One row per element, placeholders and junctions included.", (
        _c("id", "TEXT", "Element id, as in the model file."),
        _c("type", "TEXT", "ArchiMate type as Archi names it, such as ApplicationComponent."),
        _c("name", "TEXT", "Name; the empty string when the element has none."),
        _c("documentation", "TEXT", "Documentation; the empty string when there is none."),
        _c("specialization", "TEXT", "Specialization name, or NULL. Join specializations on name and on "
                                     "concept_type = type."),
        _c("placeholder", "INTEGER", "1 when the trimmed name starts with *, a stand-in not filled in yet; else 0."),
        *_FOLDER,
    ), ("id",)),
    Table("relationships", "One row per modeled relationship. Derived relationships are in "
                           "derived_relationships.", (
        _c("id", "TEXT", "Relationship id, as in the model file."),
        _c("type", "TEXT", "ArchiMate type as Archi names it, such as ServingRelationship."),
        _c("name", "TEXT", "Name; the empty string when the relationship has none."),
        _c("documentation", "TEXT", "Documentation; the empty string when there is none."),
        _c("specialization", "TEXT", "Specialization name, or NULL. Join specializations on name and on "
                                     "concept_type = type."),
        _c("source_id", "TEXT", "Id of the source: an element, or a relationship when source_kind says so."),
        _c("source_kind", "TEXT", "'element' or 'relationship'."),
        _c("target_id", "TEXT", "Id of the target: an element, or a relationship when target_kind says so."),
        _c("target_kind", "TEXT", "'element' or 'relationship'."),
        _c("access_type", "TEXT", "For access relationships: read, write, read_write, or unspecified; NULL when the "
                                  "model does not say, and for other types."),
        _c("influence_strength", "TEXT", "For influence relationships: the strength, such as + or 5; NULL when not "
                                         "given, and for other types."),
        _c("directed", "INTEGER", "For associations: 1 when directed, else 0; NULL for other types."),
        *_FOLDER,
    ), ("id",)),
    Table("views", "One row per view (diagram).", (
        _c("id", "TEXT", "View id, as in the model file."),
        _c("name", "TEXT", "Name; the empty string when the view has none."),
        _c("documentation", "TEXT", "Documentation; the empty string when there is none."),
        *_FOLDER,
    ), ("id",)),
    Table("view_members", "One row per element or relationship shown in a view.", (
        _c("view_id", "TEXT", "Id of the view."),
        _c("member_id", "TEXT", "Id of the element or relationship shown."),
        _c("member_kind", "TEXT", "'element' or 'relationship'."),
    ), ("view_id", "member_id")),
    Table("specializations", "One row per specialization (Archi profile) defined in the model.", (
        _c("name", "TEXT", "Specialization name. The same name on different types is a different specialization."),
        _c("concept_type", "TEXT", "The ArchiMate type the specialization applies to."),
    ), ("name", "concept_type")),
    Table("properties", "One row per property value of an element or relationship.", (
        _c("owner_id", "TEXT", "Id of the element or relationship that has the property."),
        _c("owner_kind", "TEXT", "'element' or 'relationship'."),
        _c("key", "TEXT", "Property key."),
        _c("value", "TEXT", "Property value."),
        _c("position", "INTEGER", "Order of the value among the values of the same key on the same owner, from 0."),
    )),
    Table(DERIVED, "One row per chain of modeled relationships from which the ArchiMate derivation rules derive a "
                   "relationship, so the same type, source, and target can appear once per chain: use SELECT DISTINCT "
                   "type, source_id, target_id for the relationships themselves. Computed on first read.", (
        _c("type", "TEXT", "Type of the derived relationship, such as ServingRelationship."),
        _c("source_id", "TEXT", "Id of the source element."),
        _c("target_id", "TEXT", "Id of the target element."),
        _c("chain", "TEXT", "JSON array of the ids of the modeled relationships in the chain, in order; expand it with "
                            "json_each and join relationships to explain the derivation."),
        _c("chain_length", "INTEGER", "Number of modeled relationships in the chain."),
        _c("specialization", "TEXT", "Specialization name kept from the chain, or NULL; always NULL for structural "
                                     "types."),
        _c("access_type", "TEXT", "For derived access relationships, as in relationships; else NULL."),
        _c("influence_strength", "TEXT", "For derived influence relationships, as in relationships; else NULL."),
    )),
    Table("implicit_plateau_members", "One row per plateau and modeled relationship that touches it without being "
                                      "aggregated by it: its source or target is a member of the plateau. It does "
                                      "not necessarily exist in the architecture state the plateau stands for.", (
        _c("plateau_id", "TEXT", "Id of the plateau."),
        _c("relationship_id", "TEXT", "Id of the relationship."),
        _c("matched_end", "TEXT", "The end that is a member of the plateau: 'source', 'target', or 'both'. "
                                  "An end that is a relationship with only one end in the plateau does not count "
                                  "towards 'both'. Relationships joined by a junction count as one and share it."),
    ), ("plateau_id", "relationship_id")),
)

CONCEPTS = Table("concepts", "SQL view: one row per element and per relationship, to join relationship ends of either "
                             "kind.", (
    _c("id", "TEXT", "Id of the element or relationship."),
    _c("kind", "TEXT", "'element' or 'relationship'."),
    _c("type", "TEXT", "ArchiMate type as Archi names it."),
    _c("name", "TEXT", "Name; the empty string when there is none."),
))

_INDEXES = (
    ("elements", "type"), ("relationships", "source_id"), ("relationships", "target_id"),
    ("view_members", "member_id"), ("properties", "owner_id"), (DERIVED, "source_id"), (DERIVED, "target_id"),
    ("implicit_plateau_members", "relationship_id"),
)

JOINS = (
    "relationships.source_id and relationships.target_id = concepts.id (either kind), or elements.id when the kind "
    "is 'element', or relationships.id when it is 'relationship'",
    "view_members.view_id = views.id; view_members.member_id = elements.id or relationships.id, by member_kind",
    "properties.owner_id = elements.id or relationships.id, by owner_kind",
    "elements.specialization = specializations.name AND elements.type = specializations.concept_type "
    "(the same for relationships)",
    "derived_relationships.source_id and target_id = elements.id (derived relationships always connect elements); "
    "json_each(derived_relationships.chain).value = relationships.id",
    "implicit_plateau_members.plateau_id = elements.id; implicit_plateau_members.relationship_id = relationships.id",
)


def describe_schema(*, time_limit: float = TIME_LIMIT) -> dict[str, Any]:
    """Every table and column of the database, what each holds, how the tables join, and the time limit in force."""
    return {
        "tables": [
            {"name": t.name, "description": t.description,
             "columns": [{"name": c.name, "type": c.sql_type, "description": c.description} for c in t.columns]}
            for t in (*TABLES, CONCEPTS)
        ],
        "joins": list(JOINS),
        "notes": [
            "Only one statement per query, and it must only read: SELECT, WITH, and schema pragmas such as "
            "pragma_table_info.",
            "No foreign keys are declared, because a relationship's end can be an element or a relationship.",
            "Empty text is the empty string; NULL means that a column does not apply or the model does not say.",
            f"A query is stopped after {time_limit:g} seconds. The first query that reads derived_relationships also "
            "computes it, within the same limit.",
            "derived_relationships uses the server's maximum chain length. Modeled relationships are only in "
            "relationships, derived ones only in derived_relationships.",
            "The explicit members of a plateau are not in implicit_plateau_members: they are the targets of its "
            "AggregationRelationship and CompositionRelationship rows in relationships.",
        ],
    }


def schema_markdown() -> str:
    """The schema description as Markdown, for docs/sql-reference.md."""
    described = describe_schema()
    lines: list[str] = []
    for table in described["tables"]:
        lines += [f"### `{table['name']}`", "", table["description"], "", "| Column | Type | Holds |",
                  "| --- | --- | --- |"]
        lines += [f"| `{c['name']}` | {c['type']} | {_cell(c['description'])} |" for c in table["columns"]]
        lines.append("")
    lines += ["### Joins", ""] + [f"- {j}" for j in described["joins"]]
    lines += ["", "### Notes", ""] + [f"- {n}" for n in described["notes"]]
    return "\n".join(lines) + "\n"


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def _ddl() -> str:
    statements = []
    for t in TABLES:
        columns = [f"{c.name} {c.sql_type}" for c in t.columns]
        if t.primary_key:
            columns.append(f"PRIMARY KEY ({', '.join(t.primary_key)})")
        statements.append(f"CREATE TABLE {t.name} ({', '.join(columns)})")
    statements.append(
        "CREATE VIEW concepts AS SELECT id, 'element' AS kind, type, name FROM elements "
        "UNION ALL SELECT id, 'relationship' AS kind, type, name FROM relationships"
    )
    statements += [f"CREATE INDEX {table}_{column} ON {table} ({column})" for table, column in _INDEXES]
    return ";\n".join(statements) + ";"


# --- building


def _spec(item: Element | Relationship) -> str | None:
    return item.specialization.name if item.specialization else None


def _location(item: Any) -> str:
    return json.dumps(list(item.location), ensure_ascii=False)


def _fill(db: sqlite3.Connection, model: Model) -> None:
    kind = model.kind_of
    db.executemany("INSERT INTO elements VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [
        (e.id, e.type, e.name, e.documentation, _spec(e), int(e.placeholder), e.container, _location(e))
        for e in model.elements.values()
    ])
    db.executemany("INSERT INTO relationships VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
        (r.id, r.type, r.name, r.documentation, _spec(r), r.source, kind(r.source), r.target, kind(r.target),
         r.access_type if r.type == "AccessRelationship" else None,
         r.influence_strength if r.type == "InfluenceRelationship" else None,
         int(r.directed) if r.type == "AssociationRelationship" else None,
         r.container, _location(r))
        for r in model.relationships.values()
    ])
    db.executemany("INSERT INTO views VALUES (?, ?, ?, ?, ?)", [
        (v.id, v.name, v.documentation, v.container, _location(v)) for v in model.views.values()
    ])
    db.executemany("INSERT INTO view_members VALUES (?, ?, ?)", [
        (v.id, member, kind(member)) for v in model.views.values() for member in (*v.element_ids, *v.relationship_ids)
    ])
    db.executemany("INSERT INTO specializations VALUES (?, ?)", [
        (s.name, s.concept_type) for s in model.specializations
    ])
    owners: list[tuple[Element | Relationship, str]] = [(e, "element") for e in model.elements.values()]
    owners += [(r, "relationship") for r in model.relationships.values()]
    db.executemany("INSERT INTO properties VALUES (?, ?, ?, ?, ?)", [
        (item.id, owner_kind, key, value, position)
        for item, owner_kind in owners
        for key, values in item.properties.items()
        for position, value in enumerate(values)
    ])
    db.executemany("INSERT INTO implicit_plateau_members VALUES (?, ?, ?)", [
        (m.plateau, m.relationship, m.matched_end) for m in plateaus.all_implicit_members(model)
    ])


def _derived_rows(found: tuple[derivation.Derived, ...]) -> list[tuple[Any, ...]]:
    return [
        (x.type, x.source, x.target, json.dumps(list(x.chain)), len(x.chain),
         x.specialization.name if x.specialization else None, x.access_type, x.influence_strength)
        for x in found
    ]


# --- querying


class SqlDatabase:
    """The SQL database of one parsed model."""

    def __init__(
        self, model: Model, *, max_chain_length: int = DEFAULT_MAX_CHAIN_LENGTH, time_limit: float = TIME_LIMIT
    ) -> None:
        self._model = model
        self._time_limit = time_limit
        self._max_chain_length = max_chain_length
        self._derived = "empty"  # then "filled", or "stopped" when deriving took too long
        self._stopped_reason = ""
        self._reads_derived = False
        self._db = sqlite3.connect(":memory:", check_same_thread=False)
        self._db.executescript(_ddl())
        with self._db:
            _fill(self._db, model)
        self._lock_down()
        self._lock = threading.Lock()

    def _lock_down(self) -> None:
        self._db.execute("PRAGMA query_only = ON")
        self._db.set_authorizer(self._authorize)

    def _authorize(self, action: int, arg1: str | None, *_: Any) -> int:
        if action == sqlite3.SQLITE_READ and arg1 == DERIVED and self._derived != "filled":
            self._reads_derived = True  # denied for now; query() fills the table and runs the statement again
            return sqlite3.SQLITE_DENY
        if action in _ALLOWED_ACTIONS:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_PRAGMA and arg1 is not None and arg1.lower() in _SCHEMA_PRAGMAS:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    def _fill_derived(self, deadline: float, time_limit: float) -> None:
        if self._derived == "stopped":
            raise SqlError(self._stopped_reason)
        try:
            found = derivation.derive_all(
                self._model, max_length=self._max_chain_length, stop=lambda: time.monotonic() >= deadline
            )
        except derivation.DerivationStopped:
            self._derived = "stopped"
            self._stopped_reason = (
                f"deriving every relationship in the model took longer than {time_limit:g} seconds, so "
                f"{DERIVED} cannot be read for this version of the model; use relationships_of or "
                "relationships_between, which derive for one element at a time"
            )
            raise SqlError(self._stopped_reason) from None
        else:
            self._db.set_authorizer(None)
            self._db.execute("PRAGMA query_only = OFF")
            try:
                with self._db:
                    self._db.executemany(f"INSERT INTO {DERIVED} VALUES (?, ?, ?, ?, ?, ?, ?, ?)", _derived_rows(found))
            finally:
                self._lock_down()
            self._derived = "filled"

    def query(
        self, statement: str, *, limit: int | None = None, offset: int = 0, time_limit: float | None = None
    ) -> dict[str, Any]:
        """Run one reading statement and return its column names and one page of its rows.

        Rows are counted as they come, and only the page is kept, so a large result costs time, not memory.
        """
        time_limit = self._time_limit if time_limit is None else time_limit
        paging = queries.paginate([], limit, offset)  # checks the paging values before running anything
        first, end = paging["offset"], paging["offset"] + paging["limit"]
        deadline = time.monotonic() + time_limit
        with self._lock:
            self._db.set_progress_handler(lambda: time.monotonic() > deadline, _PROGRESS_STEPS)
            try:
                cursor = self._execute(statement, deadline, time_limit)
                columns = [d[0] for d in cursor.description or ()]
                page, total = [], 0
                for row in cursor:
                    if first <= total < end:
                        page.append([_json_ready(v) for v in row])
                    total += 1
            except sqlite3.Error as exc:
                if time.monotonic() > deadline and "interrupt" in str(exc).lower():
                    raise SqlError(f"the query was stopped after {time_limit:g} seconds") from None
                raise SqlError(f"SQLite rejected the query: {exc}") from None
            except sqlite3.Warning as exc:  # raised for more than one statement
                raise SqlError(f"SQLite rejected the query: {exc}") from None
            finally:
                self._db.set_progress_handler(None, 0)
        return {"columns": columns, "items": page, "total": total, "limit": paging["limit"], "offset": first}


    def _execute(self, statement: str, deadline: float, time_limit: float) -> sqlite3.Cursor:
        """Run the statement, filling derived_relationships first when the statement reads it."""
        self._reads_derived = False
        try:
            return self._db.execute(statement)
        except sqlite3.DatabaseError:
            if not self._reads_derived:
                raise
        self._fill_derived(deadline, time_limit)
        return self._db.execute(statement)


def _json_ready(value: Any) -> Any:
    return value.hex() if isinstance(value, bytes) else value


class SqlDatabases:
    """The SQL database of each model, built on first use and rebuilt when the model is parsed again."""

    def __init__(self, *, max_chain_length: int = DEFAULT_MAX_CHAIN_LENGTH, time_limit: float = TIME_LIMIT) -> None:
        self._max_chain_length = max_chain_length
        self._time_limit = time_limit
        self._built: dict[str, tuple[Model, SqlDatabase]] = {}
        self._lock = threading.Lock()

    def get(self, key: str, model: Model) -> SqlDatabase:
        with self._lock:
            known = self._built.get(key)
            if known is None or known[0] is not model:
                built = SqlDatabase(model, max_chain_length=self._max_chain_length, time_limit=self._time_limit)
                known = (model, built)
                self._built[key] = known
            return known[1]
