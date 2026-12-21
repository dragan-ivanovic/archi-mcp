"""Offer the model operations to an agent as MCP tools over stdio.

Run as `archimate-mcp --allowed-dir DIR [--allowed-dir DIR ...] [--max-chain-length N]`. Every tool is read-only and
every request names the model it queries; nothing is remembered between requests except parsed models.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from typing import Annotated, Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from archimate_mcp import queries
from archimate_mcp.archi_reader import ReaderError
from archimate_mcp.model_store import ModelStore, ModelUnavailable
from archimate_mcp.path_policy import ConfigurationError, PathPolicy, PathRejected

DEFAULT_MAX_CHAIN_LENGTH = 5

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

INSTRUCTIONS = """\
Read-only access to ArchiMate models made with Archi (.archimate files). Every tool needs `model`, the absolute path
of the model file. Find tools return summaries; use the get tools for full records. Types use Archi's names, such as
ApplicationService or ServingRelationship. Results are paged: check `total` against the items returned."""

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

REJECTIONS = (PathRejected, ModelUnavailable, ReaderError, queries.QueryError)


def build_server(store: ModelStore, max_chain_length: int = DEFAULT_MAX_CHAIN_LENGTH) -> MCPServer:
    """Register the read tools. `max_chain_length` bounds the derivation tools once they exist."""
    server = MCPServer(name="archimate-mcp", instructions=INSTRUCTIONS)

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

    return server


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number: {text!r}") from None
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, not {value}")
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
    args = parser.parse_args(argv)  # Exits with status 2 and a message on stderr for a bad --max-chain-length.
    try:
        policy = PathPolicy.from_allowed_dirs(args.allowed_dir)
    except ConfigurationError as exc:
        print(f"archimate-mcp: {exc}", file=sys.stderr)
        return 2
    build_server(ModelStore(policy), args.max_chain_length).run("stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
