---
name: archimate-mcp
description: How to answer questions about ArchiMate models made with Archi (.archimate files) using the archimate-mcp tools, correctly and with evidence. Use it whenever someone asks about an enterprise architecture model, an Archi file, or ArchiMate elements, relationships, views, or specializations, for example what an application serves or depends on, the impact of retiring a component, what a capability is realized by, what a view shows, how two elements are related, or whether the model has duplicates or gaps, even if they don't mention ArchiMate or the tools by name.
---

# Analyzing ArchiMate models with archimate-mcp

The archimate-mcp server gives read-only access to ArchiMate 3.2 models saved by Archi. It can find and read elements,
relationships, and views, derive the relationships that the ArchiMate derivation rules imply, and flag probable
duplicate elements. This skill says how to use it so that answers are correct and checkable.

People who ask about a model usually make decisions on the answer, so the standard is evidence: every claim names the
elements and relationships it rests on, by name and id, and says whether a relationship is modeled or derived.

## Setup

The tools appear with the server's name as a prefix, such as `mcp__archimate__find_elements`; this skill uses the bare
names. If no such tools are available, the server is not connected: tell the user, and point them to the project's
README for installing it and adding it with `claude mcp add`. Do not try to read the `.archimate` XML yourself
instead; the tools apply rules (specializations, placeholders, derivation) that are easy to get wrong by hand.

Every tool needs `model`: the absolute path of the `.archimate` file. Ask for it if you don't have it. The server reads
only models inside the directories it was started with; a path outside them is rejected, and that is a configuration
matter for the user, not something to work around. The server notices when the file is saved again, so after the
user edits the model in Archi and saves, the next call sees the change.

## The tools

| Tool | Use it to |
| --- | --- |
| `find_elements` | Find elements by `name` (part of the name, any case), `types`, `specialization`, `container` (top-level folder), `location` (sub-folders), `placeholder`, or a property. |
| `find_relationships` | Find relationships by the same filters (no `placeholder`), plus `source`, `target`, or `connected_to` (either end). |
| `find_views` | Find views by name or folder. |
| `get_element`, `get_relationship`, `get_view` | Read one full record: documentation, folder, properties, and for relationships the full ends, access type, or influence strength. |
| `list_specializations` | List the specializations (Archi "profiles") and the type each applies to. |
| `view_contents` | List the elements and relationships shown in a view. |
| `views_containing` | List the views that show an element or relationship. |
| `relationships_of` | Get an element's modeled and derived relationships, `outgoing` (default) or `incoming`, optionally of given `types`. |
| `relationships_between` | Get the modeled and derived relationships between two elements, in both directions. |
| `derive_from_relationship` | Get what a modeled relationship implies through derivation. |
| `probable_duplicates` | Get groups of same-type elements whose names match after normalization. |
| `describe_sql_schema` | Read the tables and columns of the model's SQL database before writing SQL. |
| `query_sql` | Run one read-only SQLite query: counts, groupings, gaps, and anything the filters above cannot express. |

Types use Archi's names: `ApplicationComponent`, `BusinessProcess`, `ServingRelationship`. An unknown type is rejected
with the full list of valid ones, so a typo costs one call; read the list and retry.

## Working rules

**Resolve names to ids first.** Names are not unique: the same name can belong to several elements of different
types, or even the same type. Start with `find_elements` by name, and if more than one element comes back, either
narrow by type or ask the user which one they mean. Every later call works on ids.

**Summaries first, records when needed.** Find tools return summaries (id, name, type, specialization). Use the get
tools only for the elements whose documentation, properties, or folder matter to the answer.

**Check paging.** Every list result is `{items, total, limit, offset}`, with 100 items by default and at most 1000.
If `total` is more than the items you received, you are looking at one page. Either fetch the rest with `offset`, or
say plainly that the answer covers part of the results. Never present a partial list as complete.

**Ask for the relationship types the question is about.** `relationships_of` with no `types` returns every
modeled and derived relationship, which mixes concerns and can run to several pages on a well-connected element.
Pass the types the question needs.

## SQL or the tools?

Use `query_sql` when the question is about many items at once: how many of each type, which components serve
nothing, which elements appear in no view, which property values are used. Call `describe_sql_schema` first, once per
conversation, and write SQL against what it says rather than guessing column names. Use the other tools to look up
single items, and `relationships_of` or `relationships_between` to explain the derived relationships of one element.

- Derived relationships are in `derived_relationships`, not in `relationships`, with one row per chain: the same
  type, source, and target can appear several times. Use `SELECT DISTINCT type, source_id, target_id` to count or
  list the relationships themselves, and the `chain` column to cite how one is derived. The first query that reads
  the table computes it for the whole model; on a very large model that can exceed the time limit, and the reason
  then tells you to fall back on `relationships_of`.

- A relationship's end can be an element or a relationship. Join ends to `concepts`, or check `source_kind` and
  `target_kind`, or relationships drawn onto relationships will silently drop out of a join with `elements`.
- `NULL` means a column does not apply or the model does not say; empty text is `''`. An access type of `NULL` is
  unknown, not write.
- `location` is a JSON array; use `json_each` to search it.
- Results are paged like the other tools: compare `total` with the rows received. Prefer aggregating in SQL to
  fetching many rows.
- Queries are stopped after a time limit, 5 seconds unless the server sets another; `describe_sql_schema` states it.
  Only statements that read are allowed.

## Derived relationships

ArchiMate lets you derive relationships that the model implies but does not draw. If an application component is
composed of a module and that module serves a process, the component serves the process. The server applies the
ArchiMate 3.2 rules for structural, dependency (serving, access, influence), flow, and triggering chains.

- Every result row has `derived: true` or `false`. Keep the two apart in your answer: a modeled relationship is
  something an architect drew; a derived one is a consequence of what they drew.
- A derived row has no id. Its `chain` lists the ids of the modeled relationships it follows, in order. Cite the
  chain, by the names of its elements, whenever you report a derived relationship, such as "X serves P, derived:
  X is composed of M, which serves P."
- The same derived relationship (type, source, target) can come back once per chain. Report it once, and mention
  the other chains only if they matter.
- Structural types, from strongest to weakest, are composition, aggregation, assignment, realization. A derived
  structural relationship takes the weakest type in its chain: composition then realization gives realization.
- Triggering is transitive: A triggers B and B triggers C gives A triggers C, also combined with structural
  relationships at either end. A derived triggering keeps a specialization only when every triggering in its chain
  has it. Flow is not transitive: two flows in a row derive nothing.
- Chains are limited in length (5 by default, set by whoever runs the server). Asking for a longer
  `max_chain_length` is rejected; say that longer chains were not searched when it matters.
- Associations and specializations, junctions, and relationships that connect to other relationships never take part
  in a chain, so a dependency drawn through a junction is not derived.

## Recipes

**What does X contain, and what do X and its parts serve?** Resolve X, then call `relationships_of` with X's id and
`types` = the four structural types plus `ServingRelationship`. Structural rows are the parts (direct when modeled,
deeper when derived). Serving rows are what X serves, directly or through its parts. Note that assignment and
realization targets count as structural too: for an application component, realized services show up among its
"parts".

**What depends on X? (impact of changing or retiring X)** Call `relationships_of` with `direction` = `incoming` and
the types that express dependence in the question, usually serving, plus access for data objects and realization
for services. Then group the sources by type. For a wider view, repeat for the most important sources, but say how
far you went.

**How are A and B related?** Call `relationships_between`. If nothing comes back, the two are not related within the
chain length, which is an answer in itself; it may also mean the model is incomplete.

**What is shown in view V?** `find_views` by name, then `view_contents`. To find where an element appears, use
`views_containing`. A view is a picture someone drew: an element missing from a view still exists in the model.

**What does this relationship imply?** `derive_from_relationship` with the relationship's id.

**Are there duplicates?** `probable_duplicates` returns groups of same-type elements whose names match after ignoring
case, accents, punctuation, spacing, and "(copy)" suffixes. They are candidates for a person to review, not proven
duplicates: compare their relationships, documentation, and views before calling two elements the same thing.

## Reading the model correctly

- **Specializations** (Archi "profiles") are named subtypes, such as an `ApplicationComponent` specialized as "SaaS".
  The same specialization name can exist for different types and means a different thing on each; check
  `list_specializations` when the name alone could mislead.
- **Placeholders** are elements whose name starts with `*`: stand-ins an architect has not filled in yet. Report them
  as such rather than as real elements, and leave them out of counts unless asked.
- **Access type** on an access relationship is `read`, `write`, `read_write`, or `unspecified`. When it is missing
  (`null`), the model does not say: don't assume write, even though Archi shows write as its default.
- **Folders**: `container` is the top-level folder (such as Business or Application), `location` the sub-folders
  below it. Folder names are chosen by the modelers and may carry meaning, such as a domain or a status.
- **Properties** map each key to a list of values, because a key can appear more than once.
- An empty result means the model does not record it, not that it is not true of the real organization.

## Limits

- The server is read-only. Don't offer to change the model through it; suggest the change to the user, who makes it
  in Archi.
- Only Archi's native `.archimate` files are read, not the Open Exchange format.
- Sketch and canvas views are not read.

## Reporting

Write the answer for the person who asked, usually an architect or a stakeholder:

- Name elements with their type, and give the id where someone may want to look it up: "Payments Hub
  (ApplicationComponent, id-4f2a…)".
- Group relationships by type and mark which are derived, with their chains.
- State the scope: which model, which relationship types, the chain length, and whether every page was read.
- Keep what the model says apart from your own interpretation, and label the interpretation.
