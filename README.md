# ArchiMate Model MCP

[![CI](https://github.com/dragan-ivanovic/archi-mcp/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/dragan-ivanovic/archi-mcp/actions/workflows/ci.yml)
[![Version](https://img.shields.io/badge/version-0.5.0-blue)](CHANGELOG.md)

A read-only [MCP](https://modelcontextprotocol.io) server that lets an agent analyze ArchiMate 3.2 models made with
[Archi](https://www.archimatetool.com) (`.archimate` files). Besides finding and reading elements, relationships, and
views, it derives relationships by the ArchiMate 3.2 derivation rules, runs read-only SQL over a model, and flags
probable duplicate elements.

The server runs over stdio, as the user, on the same machine. It never writes to a model file, and reads only model
files inside the directories you allow. What the agent reads through it is sent to the model provider like any other
conversation content: see the user guide before connecting a confidential model.

## Documentation

- [User guide](docs/user-guide.md): asking questions, reading the answers, limits, and troubleshooting.
- [How derived relationships are found](docs/derivation.md): the derivation rules in plain words, with examples.
- [SQL reference](docs/sql-reference.md): the tables `query_sql` sees, and example queries.

## Requirements

- Python 3.11 or later
- [uv](https://docs.astral.sh/uv/) (recommended) or pip

## Install

Install the `archimate-mcp` command from a clone of this repository:

```sh
git clone https://github.com/dragan-ivanovic/archi-mcp.git
cd archi-mcp
uv tool install .
```

`uv tool install` puts `archimate-mcp` in `~/.local/bin` (`%USERPROFILE%\.local\bin` on Windows). To use pip
instead, run `pip install .` in a virtual environment. The commands are the same in PowerShell on Windows.

## Add it to Claude Code

```sh
claude mcp add archimate --scope user -- "$(command -v archimate-mcp)" --allowed-dir "$HOME/Models"
```

- Replace `$HOME/Models` with the directory that holds your models. Repeat `--allowed-dir` for each further directory.
- `--scope user` makes the server available in every project. Leave it out to add it to the current project only.
- `$(command -v archimate-mcp)` writes the command's absolute path into the configuration, so Claude Code finds it
  even when `~/.local/bin` is not on its `PATH`.

On Windows, in PowerShell:

```powershell
claude mcp add archimate --scope user -- (Get-Command archimate-mcp).Source --allowed-dir "$HOME\Models"
```

Model paths on Windows are written as usual, such as `C:\Users\me\Models\as-is.archimate`, or as network paths such
as `\\server\share\as-is.archimate`. Letter case does not matter, including in the `.archimate` extension.

Check the result with `claude mcp list`, or with `/mcp` inside Claude Code. To remove it, run
`claude mcp remove archimate --scope user`.

## Add the agent skill

[`skills/archimate-mcp/SKILL.md`](skills/archimate-mcp/SKILL.md) tells an agent how to use the tools well: resolve names
to ids, check paging, keep modeled and derived relationships apart, cite derivation chains, and read specializations,
placeholders, and access types correctly. Install it for Claude Code by copying the folder:

```sh
mkdir -p ~/.claude/skills
cp -R skills/archimate-mcp ~/.claude/skills/
```

On Windows, in PowerShell:

```powershell
New-Item -ItemType Directory -Force "$HOME\.claude\skills" | Out-Null
Copy-Item -Recurse -Force skills\archimate-mcp "$HOME\.claude\skills\"
```

Claude Code then loads it whenever a question is about an ArchiMate model. Other agents can be given the file as
instructions.

## Run

```sh
archimate-mcp --allowed-dir DIR [--allowed-dir DIR ...] [--max-chain-length N] [--sql-timeout SECONDS]
```

| Option | Meaning |
| --- | --- |
| `--allowed-dir DIR` | A directory whose models may be read, subfolders included. At least one is required. |
| `--max-chain-length N` | The longest derivation chain a request may ask for, and the length used when it asks for none. Default 5. |
| `--sql-timeout SECONDS` | The time after which a SQL query is stopped, in seconds, such as `5` or `0.5`. Default 5. |

The server logs to stderr only; stdout carries the MCP protocol. It exits with status 2 when the options are wrong.

## Tools

Every tool takes `model`, the absolute path of an `.archimate` file. The server parses a model on first use and again
only when the file changes, so edits in Archi are picked up on the next request once the model is saved.

| Tool | What it returns |
| --- | --- |
| `get_element` | The full record of one element: documentation, specialization, folder, properties. |
| `get_relationship` | The full record of one relationship, with both ends. |
| `get_view` | The full record of one view. |
| `find_elements` | Elements filtered by name, type, specialization, folder, placeholder status, or property. |
| `find_relationships` | Relationships filtered by name, type, specialization, folder, property, source, target, or either end. |
| `find_views` | Views filtered by name or folder. |
| `list_specializations` | The specializations (Archi profiles) of the model, with the type each applies to. |
| `view_contents` | The elements and relationships shown in a view. |
| `views_containing` | The views that show an element or relationship. |
| `probable_duplicates` | Groups of same-type elements whose names match after normalization (case, accents, punctuation, "(copy)"). |
| `plateau_members` | The elements and relationships in a plateau, optionally with the relationships that only touch it. |
| `relationships_between` | Modeled and derived relationships between two elements, in either direction. |
| `relationships_of` | Modeled and derived relationships from an element, or to it, optionally of given types. |
| `derive_from_relationship` | The relationships derived from chains that include a given modeled relationship. |
| `describe_sql_schema` | The tables and columns of the model's SQL database, and how they join. |
| `query_sql` | The result of one read-only SQLite query over the model, for counts, groupings, and gaps. |

Types use Archi's names, such as `ApplicationService` or `ServingRelationship`.

**Paging.** Every tool that returns a list is paged: `limit` (1 to 1000, default 100) and `offset`. A result has the
form `{items, total, limit, offset}`.

**SQL.** `query_sql` runs one statement against an in-memory SQLite database built from the model: elements,
relationships, views and their members, specializations, and properties. Derived relationships are in a separate
table, one row per chain, computed for the whole model the first time a query reads it. Only statements that read are
allowed, a query is stopped after 5 seconds (`--sql-timeout`), and nothing is written to disk.

**Derived relationships** have no id. Each one lists the ids of the modeled relationships in its chain, so it can be
explained or checked. For example, the structural and serving types given to `relationships_of` return everything an
element contains and serves, directly or through its parts.

**Plateaus.** `plateau_members` returns what a plateau aggregates or is composed of. Many models leave relationships out
of plateaus, so `implicit` can add those that touch the plateau: `either` adds relationships with a source or target
in it, and `both` only those with both ends in it. They are marked as implicit; the default, `off`, adds none.

## What is supported

- Archi's native `.archimate` format, ArchiMate 3.2.
- Sketch and canvas views are skipped.
- Files with a DTD are rejected, which rules out XML entity attacks.

The Open Exchange format, changing models, and an HTTP transport are not supported yet.

## Development

```sh
uv venv
uv pip install -e . "pytest>=8"
.venv/bin/python -m pytest -q
```

The project is specified with [SpecDD](https://specdd.ai): every module has an `.sdd` spec next to it, and every
scenario in a spec has a test. Run `specdd lint .` to check the specs.

## Authorship

The specs and the code were written together with [Claude Code](https://claude.com/claude-code), Anthropic's coding
agent.
