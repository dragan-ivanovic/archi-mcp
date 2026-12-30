"""Offer the model operations to an agent as MCP tools over stdio.

Run as `archimate-mcp --allowed-dir DIR [--allowed-dir DIR ...] [--max-chain-length N] [--sql-timeout SECONDS]`.
Every tool is read-only and every request names the model it queries; nothing is remembered between requests except
parsed models.
"""

from __future__ import annotations

import argparse
import math
import sys
from collections.abc import Callable
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from archimate_mcp import derivation, duplicates, plateaus, queries, sql_database
from archimate_mcp.archi_reader import ReaderError
from archimate_mcp.model import Model
from archimate_mcp.model_store import ModelStore, ModelUnavailable
from archimate_mcp.path_policy import ConfigurationError, PathPolicy, PathRejected

DEFAULT_MAX_CHAIN_LENGTH = 5
DEFAULT_SQL_TIMEOUT = sql_database.TIME_LIMIT

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

INSTRUCTIONS = """\
Read-only access to ArchiMate models made with Archi (.archimate files). Every tool needs `model`, the absolute path
of the model file. Find tools return summaries; use the get tools for full records. Types use Archi's names, such as
ApplicationService or ServingRelationship. Results are paged: check `total` against the items returned.
Derived relationships follow the ArchiMate 3.2 derivation rules; each lists the modeled relationships of its
chain, so it can be explained or checked. For counts, groupings, and gaps, read describe_sql_schema and then use
query_sql, which runs one read-only SQLite query over the model, derived relationships included."""

ModelPath = Annotated[str, Field(description="Absolute path of the .archimate model file to query.")]
Id = Annotated[str, Field(description="Id of the item, as given in the model file.")]
Name = Annotated[str | None, Field(description="Text the name must contain, ignoring case.")]
Types = Annotated[
    list[str] | None, Field(description="ArchiMate 3.2 types as Archi names them; an item matches any of them.")
]
SpecializationName = Annotated[str | None, Field(description="Exact specialization (Archi profile) name.")]
Container = Annotated[str | None, Field(description="Exact name of the top-level folder.")]
Location = Annotated[
    list[str] | None, Field(description="Sub-folder names below the top-level folder; matches that folder and below.")
]
PropertyKey = Annotated[str | None, Field(description="Property key the item must have; compared with case.")]
PropertyValue = Annotated[str | None, Field(description="Value the property key must have; compared with case.")]
RelatedId = Annotated[str | None, Field(description="Id of an element or relationship.")]
Limit = Annotated[int | None, Field(description="Most items to return, 1 to 1000; 100 when not given.")]
Offset = Annotated[int, Field(description="Number of items to skip, for the next page.")]

ChainLength = Annotated[
    int | None, Field(description="Most relationships in one derivation chain; the server limit when not given.")
]
SqlStatement = Annotated[
    str, Field(description="One SQL statement that only reads, such as SELECT or WITH ... SELECT, in SQLite's dialect.")
]
Direction = Annotated[
    Literal["outgoing", "incoming"],
    Field(description="outgoing: relationships from the element; incoming: relationships to it."),
]
ImplicitMembers = Annotated[
    Literal["off", "either", "both"],
    Field(description="Relationships to add as implicit members. off: none; either: those with a source or target in "
                      "the plateau; both: only those with source and target in it."),
]

REJECTIONS = (
    PathRejected, ModelUnavailable, ReaderError, queries.QueryError, derivation.DerivationError,
    sql_database.SqlError,
)


def build_server(
    store: ModelStore, max_chain_length: int = DEFAULT_MAX_CHAIN_LENGTH, sql_timeout: float = DEFAULT_SQL_TIMEOUT
) -> MCPServer:
    """Register the read tools. `max_chain_length` is the largest chain length a derivation request may give."""
    server = MCPServer(name="archimate-mcp", instructions=INSTRUCTIONS)
    max_chain_length_limit = max_chain_length

    def answer(query: Callable[..., Any], model: str, *args: Any, **kwargs: Any) -> Any:
        try:
            return query(store.get(model), *args, **kwargs)
        except REJECTIONS as exc:
            raise ToolError(str(exc)) from None

    @server.tool(annotations=READ_ONLY)
    def get_element(model: ModelPath, id: Id) -> dict[str, Any]:
        """Full record of one element: type, specialization, documentation, folder, and properties."""
        return answer(queries.get_element, model, id)

    @server.tool(annotations=READ_ONLY)
    def get_relationship(model: ModelPath, id: Id) -> dict[str, Any]:
        """Full record of one modeled relationship, with the name and type of its source and target."""
        return answer(queries.get_relationship, model, id)

    @server.tool(annotations=READ_ONLY)
    def get_view(model: ModelPath, id: Id) -> dict[str, Any]:
        """Full record of one view. Use view_contents for the elements and relationships in it."""
        return answer(queries.get_view, model, id)

    @server.tool(annotations=READ_ONLY)
    def find_elements(
        model: ModelPath,
        name: Name = None,
        types: Types = None,
        specialization: SpecializationName = None,
        container: Container = None,
        location: Location = None,
        placeholder: Annotated[bool | None, Field(description="True for placeholders (names starting with *).")] = None,
        property_key: PropertyKey = None,
        property_value: PropertyValue = None,
        limit: Limit = None,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        """Summaries of the elements that match every filter given, ordered by name."""
        return answer(
            queries.find_elements, model, name=name, types=types, specialization=specialization, container=container,
            location=location, placeholder=placeholder, property_key=property_key, property_value=property_value,
            limit=limit, offset=offset,
        )

    @server.tool(annotations=READ_ONLY)
    def find_relationships(
        model: ModelPath,
        name: Name = None,
        types: Types = None,
        specialization: SpecializationName = None,
        container: Container = None,
        location: Location = None,
        property_key: PropertyKey = None,
        property_value: PropertyValue = None,
        source: RelatedId = None,
        target: RelatedId = None,
        connected_to: Annotated[str | None, Field(description="Id that is either the source or the target.")] = None,
        limit: Limit = None,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        """Summaries of the modeled relationships that match every filter given. Never returns derived ones."""
        return answer(
            queries.find_relationships, model, name=name, types=types, specialization=specialization,
            container=container, location=location, property_key=property_key, property_value=property_value,
            source=source, target=target, connected_to=connected_to, limit=limit, offset=offset,
        )

    @server.tool(annotations=READ_ONLY)
    def find_views(
        model: ModelPath,
        name: Name = None,
        container: Container = None,
        location: Location = None,
        limit: Limit = None,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        """Summaries of the views that match every filter given, ordered by name."""
        return answer(
            queries.find_views, model, name=name, container=container, location=location, limit=limit, offset=offset
        )

    @server.tool(annotations=READ_ONLY)
    def list_specializations(
        model: ModelPath, types: Types = None, limit: Limit = None, offset: Offset = 0
    ) -> dict[str, Any]:
        """The specializations (Archi profiles) defined in the model, each with its type and how often it is used."""
        return answer(queries.list_specializations, model, types=types, limit=limit, offset=offset)

    @server.tool(annotations=READ_ONLY)
    def view_contents(model: ModelPath, id: Id, limit: Limit = None, offset: Offset = 0) -> dict[str, Any]:
        """Summaries of the elements and relationships in a view, as one list ordered by name."""
        return answer(queries.view_contents, model, id, limit=limit, offset=offset)

    @server.tool(annotations=READ_ONLY)
    def views_containing(model: ModelPath, id: Id, limit: Limit = None, offset: Offset = 0) -> dict[str, Any]:
        """Summaries of the views in which an element or relationship appears."""
        return answer(queries.views_containing, model, id, limit=limit, offset=offset)

    @server.tool(annotations=READ_ONLY)
    def probable_duplicates(model: ModelPath, limit: Limit = None, offset: Offset = 0) -> dict[str, Any]:
        """Groups of elements of the same type whose names match after normalization, for a modeler to review."""

        def groups(m: Model) -> dict[str, Any]:
            rows = [
                {"type": g.type, "normalized_name": g.normalized_name,
                 "elements": [queries.element_summary(e) for e in g.elements]}
                for g in duplicates.probable_duplicates(m)
            ]
            return queries.paginate(rows, limit, offset)

        return answer(groups, model)

    @server.tool(annotations=READ_ONLY)
    def plateau_members(
        model: ModelPath,
        id: Annotated[str, Field(description="Id of the plateau.")],
        implicit: ImplicitMembers = "off",
        limit: Limit = None,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        """Summaries of the elements and relationships a plateau aggregates or is composed of (explicit members). On
        request, also relationships that only touch the plateau (implicit members), with the end that matched. An
        implicit member does not necessarily exist in the architecture state the plateau stands for."""
        return answer(plateaus.plateau_members, model, id, implicit=implicit, limit=limit, offset=offset)

    @server.tool(annotations=READ_ONLY)
    def relationships_between(
        model: ModelPath,
        id_a: Annotated[str, Field(description="Id of one element.")],
        id_b: Annotated[str, Field(description="Id of the other element.")],
        max_chain_length: ChainLength = None,
        limit: Limit = None,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        """Modeled relationships between two elements in either direction, then the relationships derived from either
        element to the other, each with the chain of modeled relationships it is derived from."""
        length = _chain_length(max_chain_length, max_chain_length_limit)
        return answer(
            lambda m: queries.paginate(
                _found_rows(m, derivation.relationships_between(m, id_a, id_b, max_length=length)), limit, offset
            ),
            model,
        )

    @server.tool(annotations=READ_ONLY)
    def relationships_of(
        model: ModelPath,
        id: Annotated[str, Field(description="Id of the element.")],
        direction: Direction = "outgoing",
        types: Types = None,
        max_chain_length: ChainLength = None,
        limit: Limit = None,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        """Modeled and derived relationships from an element (or to it, when incoming). For example, the structural
        and serving types give everything an element contains and serves, directly or through its parts. The type
        filter applies to the relationships returned, not to their chains."""
        length = _chain_length(max_chain_length, max_chain_length_limit)

        def found(m: Model) -> dict[str, Any]:
            wanted = queries.checked_types(types)
            result = derivation.relationships_of(m, id, direction=direction, types=wanted, max_length=length)
            return queries.paginate(_found_rows(m, result), limit, offset)

        return answer(found, model)

    @server.tool(annotations=READ_ONLY)
    def derive_from_relationship(
        model: ModelPath,
        id: Annotated[str, Field(description="Id of a modeled relationship.")],
        max_chain_length: ChainLength = None,
        limit: Limit = None,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        """The relationships derived from chains that include a modeled relationship."""
        length = _chain_length(max_chain_length, max_chain_length_limit)
        return answer(
            lambda m: queries.paginate(
                [_derived_record(m, x) for x in derivation.derive_from_relationship(m, id, max_length=length)],
                limit, offset,
            ),
            model,
        )

    sql_databases = sql_database.SqlDatabases(max_chain_length=max_chain_length_limit, time_limit=sql_timeout)

    @server.tool(annotations=READ_ONLY)
    def describe_sql_schema(model: ModelPath) -> dict[str, Any]:
        """The tables and columns of the SQL database that query_sql runs against, what each holds, and how the
        tables join. Read it before writing SQL."""
        return answer(lambda m: sql_database.describe_schema(time_limit=sql_timeout), model)

    @server.tool(annotations=READ_ONLY)
    def query_sql(model: ModelPath, sql: SqlStatement, limit: Limit = None, offset: Offset = 0) -> dict[str, Any]:
        """Run one read-only SQL query over the model's elements, relationships, views, specializations, and
        properties, and return the column names and one page of rows. Use it for counts, groupings, and gaps that the
        other tools cannot answer. Derived relationships are in their own table, one row per chain."""
        return answer(lambda m: sql_databases.get(model, m).query(sql, limit=limit, offset=offset), model)

    return server


def _chain_length(requested: int | None, limit: int) -> int:
    if requested is None:
        return limit
    if not 1 <= requested <= limit:
        raise ToolError(f"max_chain_length must be between 1 and the server limit {limit}, not {requested}")
    return requested


def _derived_record(model: Model, x: derivation.Derived) -> dict[str, Any]:
    record: dict[str, Any] = {
        "derived": True, "type": x.type,
        "source": queries.relationship_end(model, x.source), "target": queries.relationship_end(model, x.target),
        "chain": list(x.chain), "specialization": x.specialization.name if x.specialization else None,
    }
    if x.type == "AccessRelationship":
        record["access_type"] = x.access_type
    if x.type == "InfluenceRelationship":
        record["influence_strength"] = x.influence_strength
    return record


def _found_rows(model: Model, found: derivation.Found) -> list[dict[str, Any]]:
    """Modeled relationships as summaries, ordered by name, then the derived ones in full, ordered by chain."""
    modeled = sorted(found.modeled, key=lambda r: (r.name, r.id))
    return [{**queries.relationship_summary(r), "derived": False} for r in modeled] + [
        _derived_record(model, x) for x in found.derived
    ]


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number: {text!r}") from None
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, not {value}")
    return value


def _positive_seconds(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number of seconds: {text!r}") from None
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError(f"must be a positive, finite number of seconds, not {text}")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="archimate-mcp", description="Read-only MCP server for Archi models.")
    parser.add_argument(
        "--allowed-dir", action="append", default=[], metavar="DIR",
        help="directory whose models may be read; repeat for several",
    )
    parser.add_argument(
        "--max-chain-length", type=_positive_int, default=DEFAULT_MAX_CHAIN_LENGTH, metavar="N",
        help=f"largest chain length a derivation request may give (default {DEFAULT_MAX_CHAIN_LENGTH})",
    )
    parser.add_argument(
        "--sql-timeout", type=_positive_seconds, default=DEFAULT_SQL_TIMEOUT, metavar="SECONDS",
        help=f"time after which a SQL query is stopped (default {DEFAULT_SQL_TIMEOUT})",
    )
    args = parser.parse_args(argv)  # Exits with status 2 and a message on stderr for a bad option value.
    try:
        policy = PathPolicy.from_allowed_dirs(args.allowed_dir)
    except ConfigurationError as exc:
        print(f"archimate-mcp: {exc}", file=sys.stderr)
        return 2
    build_server(ModelStore(policy), args.max_chain_length, args.sql_timeout).run("stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
