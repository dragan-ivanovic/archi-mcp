# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `plateau_members` returns the members of a plateau. With `implicit` set to `either` or `both`, it also returns the
  relationships that touch the plateau without being aggregated by it, marked as implicit with the end that matched.
- The SQL table `implicit_plateau_members` holds the same implicit members for every plateau in the model.

## [0.5.0] - 2026-12-21

### Added

- The agent skill and the user guide cover "What does X depend on?", including what X needs through its parts.
- A SQL query, in the agent skill and the SQL reference, that follows dependencies from an element and its parts in
  either direction, indirect ones included, with the distance and the previous element of each result.

### Fixed

- The agent skill's recipe for "What depends on X?" read serving and realization in the wrong direction, and so
  returned what X depends on. It now gives the direction for each relationship type.
- The SQL schema description says that derived relationships are in `derived_relationships`; it said they were not in
  the database.

## [0.4.0] - 2026-12-21

### Added

- `--sql-timeout SECONDS` sets the time after which a SQL query is stopped, 5 seconds by default. The schema
  description states the limit in force.

### Changed

- The derivation guide opens with the ArchiMate relationships: structural from strongest to weakest, dependency, and
  dynamic, and notes that specialization and association are not covered by the derivation rules.

## [0.3.1] - 2026-12-21

### Fixed

- Windows support: model paths with drive letters, backslashes, and network paths are documented and tested, the
  tests run on Windows in CI, and the README gives the setup commands for PowerShell.
- The `.archimate` extension is accepted in any letter case, on every platform.
- Error messages show paths as the request gave them, without doubled backslashes or added quotes.

## [0.3.0] - 2026-12-21

### Added

- SQL over a model: `describe_sql_schema` describes an in-memory SQLite database built from the model (elements,
  relationships, views and their members, specializations, properties, and a `concepts` view for relationship ends),
  and `query_sql` runs one read-only query against it, with paging and a 5-second limit. Nothing is written to disk.
  The skill says when to use SQL and when to use the other tools.
- Derived relationships in SQL: a `derived_relationships` table with one row per chain, computed by the same
  derivation rules for the whole model the first time a query reads it, with the server's maximum chain length.
- Documentation for users: a user guide, a plain-words guide to derivation, and a SQL reference whose tables are
  generated from the server's schema description and whose example queries are tested.

## [0.2.0] - 2026-12-21

### Changed

- Triggering is now transitive: from triggerings from A to B and from B to C, a triggering from A to C is derived. Chains
  of triggerings combine with structural relationships at either end, as a single triggering does. A derived
  triggering keeps a specialization only when all the triggerings in its chain share it. Flow stays non-transitive.

## [0.1.1] - 2026-12-21

### Added

- An agent skill, `skills/archimate-mcp/SKILL.md`, that tells an agent how to answer model questions with the tools:
  resolve names to ids, check paging, keep modeled and derived relationships apart and cite their chains, and read
  specializations, placeholders, and access types correctly. The README says how to install it.
- Continuous integration on GitHub Actions: the tests on Python 3.11 and the latest stable Python, and the spec lint,
  on every push to `main` and every pull request.
- This changelog.

## [0.1.0] - 2026-12-21

First release: a read-only MCP server over stdio for ArchiMate 3.2 models saved by Archi (`.archimate`).

### Added

- Reading of Archi's native format: elements, relationships, views, specializations (profiles), documentation,
  properties, folders, access types, influence strengths, and directed associations. Sketch and canvas views are
  skipped; files with a DTD are rejected.
- Access limited to models inside the directories given with `--allowed-dir`. Parsed models are cached and read again
  when the file changes.
- Tools to read and find: `get_element`, `get_relationship`, `get_view`, `find_elements`, `find_relationships`,
  `find_views`, `list_specializations`, `view_contents`, `views_containing`. Every list is paged.
- `probable_duplicates`: groups of same-type elements whose names match after normalization.
- Relationship derivation by the ArchiMate 3.2 structural, dependency, flow, and triggering rules, through
  `relationships_between`, `relationships_of`, and `derive_from_relationship`. Every derived relationship lists the
  modeled relationships of its chain. Chain length is limited by `--max-chain-length` (default 5).
- README with installation and the `claude mcp add` command.

[0.5.0]: https://github.com/dragan-ivanovic/archi-mcp/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/dragan-ivanovic/archi-mcp/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/dragan-ivanovic/archi-mcp/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/dragan-ivanovic/archi-mcp/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/dragan-ivanovic/archi-mcp/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/dragan-ivanovic/archi-mcp/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/dragan-ivanovic/archi-mcp/releases/tag/v0.1.0
