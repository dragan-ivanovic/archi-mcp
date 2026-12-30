# User guide

ArchiMate Model MCP lets you ask Claude questions about an ArchiMate model made with Archi, and get answers that cite
the model. This guide is for architects who use it; the [README](../README.md) covers installation.

## Before you start

**What leaves your machine.** The server runs on your computer and reads the model file there. But everything Claude
reads through the tools becomes part of the conversation and is sent to the model provider, as if you had pasted it
into the chat: names, documentation, properties, and query results. Use it only with models, and with a Claude setup,
that your organization allows for that information.

**What it can do.** Read: find and read elements, relationships, and views; derive the relationships the model implies;
run SQL over the model; flag probable duplicates. It never changes the model. To change the model, use Archi.

**Setup, in short.** Install the server, add it to Claude Code with `claude mcp add`, allowing the directory that holds
your models, and copy the agent skill into `~/.claude/skills/`. The [README](../README.md) has the exact commands.
Start a new Claude Code session afterwards: tools are loaded when a session starts.

## Asking questions

Give Claude the model's absolute path once, at the start: "The model is `/Users/me/Models/as-is.archimate`." Then ask
in your own words. Some examples:

| You want to know | Ask, for example |
| --- | --- |
| What something is | "What is Payments Hub, and what is it documented as?" |
| What it contains and serves | "What does Payments Hub consist of, and what do it and its parts serve?" |
| What depends on it | "What depends on Payments Hub?" "If we retire it, what is affected?" |
| What it affects indirectly | "What depends on Payments Hub, directly or indirectly? Show the path for each." |
| What it depends on | "What does Payments Hub depend on, directly or through its parts?" |
| How two things relate | "How is Loan Origination related to the Credit Risk Engine?" |
| What a view shows | "What is on the view 'Sales – Application Landscape'?" |
| Where something appears | "Which views show the Customer data object?" |
| What is in a plateau | "What is in the plateau 'Target 2027'? Include the relationships that touch it." |
| Counts and gaps | "How many application components does each folder have?" "Which elements are in no view?" |
| Model quality | "Are there probable duplicates?" "Which access relationships do not say read or write?" |
| Specializations | "Which specializations are defined, and how often is each used?" |

Claude picks the tools itself. For counts and gaps it writes SQL; you can ask to see the query, and check it against
the [SQL reference](sql-reference.md).

## Reading the answers

- **Modeled or derived.** A modeled relationship is one someone drew. A derived one follows from what was drawn, by
  the ArchiMate derivation rules, and comes with its chain: "Payments Hub serves Loan Booking, derived: Payments Hub
  is composed of Payments API, which serves Loan Booking." If a derived relationship looks wrong, the chain shows
  which drawn relationship to look at. See [How derived relationships are found](derivation.md).
- **Names and ids.** Names are not unique. When a name matches several elements, Claude should say so and ask, or
  give the type and id of the one it used.
- **Explicit or implicit plateau members.** Explicit members are what the plateau aggregates or is composed of. When
  you ask for relationships that touch a plateau, those that are not explicit members are reported as implicit, with
  the end that is in the plateau: source, target, or both. An implicit member with one end in the plateau does not
  necessarily exist in that architecture state: its other end may already be retired. For state analysis, ask for
  relationships with both ends in the plateau; one attached to a relationship that has only one end in it is left out
  too. What a member contains is not included, such as the elements in a
  grouping. Relationships joined by a junction count as one.
- **Placeholders.** Elements whose name starts with `*` are stand-ins not filled in yet, and are reported as such.
- **Unknown is not a default.** An access relationship that does not say read or write is reported as unknown, even
  though Archi shows such relationships as write.
- **Specializations** are identified by name and type together: "Core" on an application component and "Core" on a
  node are different specializations.
- **Partial results.** Long lists come in pages. A good answer says when it covers only part of the results.
- **Absence.** "Nothing found" means the model does not record it, not that it is not so in reality.

## Limits

- Read-only. No tool changes the model.
- Archi's native `.archimate` files only; not the Open Exchange format. Sketch and canvas views are not read.
- Derivation follows chains of up to 5 relationships by default (`--max-chain-length`).
- A SQL query is stopped after 5 seconds, unless the server is started with another `--sql-timeout`. On a very large
  model, the first query over derived relationships can hit
  that limit; Claude then falls back on the tools that derive for one element at a time.
- Only models inside the directories given with `--allowed-dir` can be read.
- After you save the model in Archi, the next question sees the change. Unsaved edits are not seen.

## Troubleshooting

| You see | What it means | What to do |
| --- | --- | --- |
| Claude has no ArchiMate tools | The server is not connected to this session | Run `claude mcp list`; start a new session after adding the server |
| `model path is outside every allowed directory` | The file is not in an allowed directory | Move the file, or add its directory with `--allowed-dir` (re-add the server) |
| `model path must be absolute` | A relative path was given | Give the full path: starting with `/`, or on Windows with a drive, such as `C:\` |
| `only .archimate files are models` | The file is not an Archi model, or is an export | Use the `.archimate` file Archi saves |
| `model file cannot be read` | The file is missing or not readable | Check the path and the file's permissions |
| `model file rejected: …` | The file is not valid Archi XML, or uses a specialization it does not define | Open and save the model in Archi, then try again |
| `max_chain_length must be between 1 and the server limit` | A longer chain was asked for than the server allows | Ask for less, or restart the server with a higher `--max-chain-length` |
| `the query was stopped after 5 seconds` | A SQL query ran too long | Ask a narrower question, aggregate in SQL instead of listing rows, or raise `--sql-timeout` |
| `deriving every relationship in the model took longer than …` | The model is too large to derive in one go | Ask about one element at a time |
