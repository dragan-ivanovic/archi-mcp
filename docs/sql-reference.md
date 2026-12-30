# SQL reference

`query_sql` runs one read-only SQLite query against a database built from the model. This page lists its tables and
gives example queries. Agents read the same information through `describe_sql_schema`; you need this page only to
write or check SQL yourself.

## Rules

- One statement per query, and it must only read: `SELECT`, `WITH … SELECT`, and the schema pragmas such as
  `pragma_table_info('elements')`. Anything that writes or changes a setting is rejected.
- A query is stopped after 5 seconds, or the server's `--sql-timeout`. Results are paged: 100 rows by default, at
  most 1,000 per page, with the total.
- The database lives in memory, is rebuilt when the model file is saved again, and is never written to disk.
- `NULL` means that a column does not apply or the model does not say; empty text is `''`.
- A relationship's end can be an element or a relationship. Join ends to `concepts`, not `elements`, unless you mean
  to leave out relationships drawn onto relationships.
- Derived relationships are only in `derived_relationships`, one row per chain. Use `SELECT DISTINCT type, source_id,
  target_id` for the relationships themselves. The first query that reads the table derives the whole model, within
  the same time limit.

## Examples

How many elements of each type:

```sql
SELECT type, count(*) AS elements FROM elements GROUP BY type ORDER BY elements DESC;
```

Elements that appear in no view:

```sql
SELECT type, name FROM elements
WHERE id NOT IN (SELECT member_id FROM view_members) AND placeholder = 0
ORDER BY type, name;
```

Application components that serve nothing, directly or through their parts:

```sql
SELECT e.name FROM elements e
WHERE e.type = 'ApplicationComponent'
  AND NOT EXISTS (SELECT 1 FROM relationships r WHERE r.source_id = e.id AND r.type = 'ServingRelationship')
  AND NOT EXISTS (SELECT 1 FROM derived_relationships d WHERE d.source_id = e.id AND d.type = 'ServingRelationship')
ORDER BY e.name;
```

Every relationship with the names of both ends, whatever their kind:

```sql
SELECT s.name AS source, r.type, t.name AS target, t.kind AS target_kind
FROM relationships r
JOIN concepts s ON s.id = r.source_id
JOIN concepts t ON t.id = r.target_id
ORDER BY source, r.type;
```

What an element serves, modeled or derived, with the shortest chain for each:

```sql
SELECT t.name AS served, min(d.chain_length) AS shortest_chain
FROM elements x
JOIN derived_relationships d ON d.source_id = x.id AND d.type = 'ServingRelationship'
JOIN elements t ON t.id = d.target_id
WHERE x.name = 'Payments Hub'
GROUP BY t.id
UNION ALL
SELECT t.name, 1 FROM elements x
JOIN relationships r ON r.source_id = x.id AND r.type = 'ServingRelationship'
JOIN elements t ON t.id = r.target_id
WHERE x.name = 'Payments Hub'
ORDER BY served;
```

How one derived relationship comes about, step by step:

```sql
SELECT step.key + 1 AS step, s.name AS source, r.type, t.name AS target
FROM derived_relationships d, json_each(d.chain) AS step
JOIN relationships r ON r.id = step.value
JOIN concepts s ON s.id = r.source_id
JOIN concepts t ON t.id = r.target_id
WHERE d.rowid = (SELECT min(rowid) FROM derived_relationships)
ORDER BY step;
```

What depends on an element or its parts, directly or indirectly. To find what the element depends on instead, swap
`from_id` and `to_id` where the comment says so:

```sql
WITH RECURSIVE
links AS (
  SELECT type, source_id, target_id, access_type, 0 AS derived FROM relationships
  WHERE source_kind = 'element' AND target_kind = 'element'
  UNION
  SELECT type, source_id, target_id, access_type, 1 FROM derived_relationships
),
depends AS (  -- one row per "dependent depends on dependency"
  SELECT target_id AS dependent, source_id AS dependency, type, derived FROM links
  WHERE type IN ('ServingRelationship', 'RealizationRelationship', 'AssignmentRelationship',
                 'TriggeringRelationship', 'FlowRelationship', 'InfluenceRelationship')
     OR (type = 'AccessRelationship' AND access_type IN ('write', 'read_write'))
  UNION
  SELECT source_id, target_id, type, derived FROM links
  WHERE type IN ('CompositionRelationship', 'AggregationRelationship')
     OR (type = 'AccessRelationship' AND access_type IN ('read', 'read_write'))
),
steps AS MATERIALIZED (  -- for "what does X depend on", swap from_id and to_id in the next line
  SELECT dependency AS from_id, dependent AS to_id, type, derived FROM depends
),
start(id) AS (  -- X and its parts
  SELECT id FROM elements WHERE name = 'Payments Hub'
  UNION
  SELECT l.target_id FROM start JOIN links l ON l.source_id = start.id
  WHERE l.type IN ('CompositionRelationship', 'AggregationRelationship')
),
reached(id, distance) AS (
  SELECT id, 0 FROM start
  UNION
  SELECT s.to_id, r.distance + 1 FROM reached r JOIN steps s ON s.from_id = r.id
  WHERE r.distance < 10
),
nearest AS MATERIALIZED (SELECT id, min(distance) AS distance FROM reached GROUP BY id)
SELECT n.distance, e.type, e.name, e.id, v.name AS via, v.id AS via_id, s.type AS link, min(s.derived) AS derived
FROM nearest n
JOIN steps s ON s.to_id = n.id
JOIN nearest p ON p.id = s.from_id AND p.distance = n.distance - 1
JOIN elements e ON e.id = n.id
JOIN elements v ON v.id = p.id
GROUP BY n.id
ORDER BY n.distance, e.type, e.name;
```

Each element is listed once, at its shortest distance, up to 10 steps away; `via` is the element one step closer. A
result at distance 2 or more may be affected, but does not have to be. Associations, and access relationships that do
not say read or write, are not followed. The [agent skill](../skills/archimate-mcp/SKILL.md) explains how each
relationship type is read.

Relationships that touch each plateau without being aggregated by it, with the end that is in the plateau. Add
`AND i.matched_end = 'both'` to keep those with both ends in it:

```sql
SELECT p.name AS plateau, s.name AS source, r.type, t.name AS target, i.matched_end
FROM implicit_plateau_members i
JOIN elements p ON p.id = i.plateau_id
JOIN relationships r ON r.id = i.relationship_id
JOIN concepts s ON s.id = r.source_id
JOIN concepts t ON t.id = r.target_id
WHERE p.name = 'Target 2027'
ORDER BY plateau, source, r.type;
```

Elements in a sub-folder, at any depth below it:

```sql
SELECT e.container, e.location, e.name FROM elements e
WHERE EXISTS (SELECT 1 FROM json_each(e.location) WHERE value = 'Sales')
ORDER BY e.name;
```

Which property keys are used, and how often:

```sql
SELECT owner_kind, key, count(*) AS uses, count(DISTINCT value) AS distinct_values
FROM properties GROUP BY owner_kind, key ORDER BY uses DESC;
```

Placeholders still to be filled in:

```sql
SELECT type, name FROM elements WHERE placeholder = 1 ORDER BY type, name;
```

Access relationships that do not say whether they read or write:

```sql
SELECT s.name AS accessor, t.name AS data FROM relationships r
JOIN concepts s ON s.id = r.source_id JOIN concepts t ON t.id = r.target_id
WHERE r.type = 'AccessRelationship' AND r.access_type IS NULL;
```

Specializations and how many items use each:

```sql
SELECT s.concept_type, s.name,
       (SELECT count(*) FROM elements e WHERE e.specialization = s.name AND e.type = s.concept_type)
     + (SELECT count(*) FROM relationships r WHERE r.specialization = s.name AND r.type = s.concept_type) AS used_by
FROM specializations s ORDER BY used_by DESC;
```

Views with the most elements:

```sql
SELECT v.name, count(*) AS elements FROM views v
JOIN view_members m ON m.view_id = v.id AND m.member_kind = 'element'
GROUP BY v.id ORDER BY elements DESC LIMIT 10;
```

## Tables

The rest of this page is generated from the server's schema description, so it always matches the database.

<!-- generated:sql-schema:start -->
### `elements`

One row per element, placeholders and junctions included.

| Column | Type | Holds |
| --- | --- | --- |
| `id` | TEXT | Element id, as in the model file. |
| `type` | TEXT | ArchiMate type as Archi names it, such as ApplicationComponent. |
| `name` | TEXT | Name; the empty string when the element has none. |
| `documentation` | TEXT | Documentation; the empty string when there is none. |
| `specialization` | TEXT | Specialization name, or NULL. Join specializations on name and on concept_type = type. |
| `placeholder` | INTEGER | 1 when the trimmed name starts with *, a stand-in not filled in yet; else 0. |
| `container` | TEXT | Name of the top-level folder. |
| `location` | TEXT | JSON array of the sub-folder names below the container, such as ["Sales", "Core"]; search it with json_each. |

### `relationships`

One row per modeled relationship. Derived relationships are in derived_relationships.

| Column | Type | Holds |
| --- | --- | --- |
| `id` | TEXT | Relationship id, as in the model file. |
| `type` | TEXT | ArchiMate type as Archi names it, such as ServingRelationship. |
| `name` | TEXT | Name; the empty string when the relationship has none. |
| `documentation` | TEXT | Documentation; the empty string when there is none. |
| `specialization` | TEXT | Specialization name, or NULL. Join specializations on name and on concept_type = type. |
| `source_id` | TEXT | Id of the source: an element, or a relationship when source_kind says so. |
| `source_kind` | TEXT | 'element' or 'relationship'. |
| `target_id` | TEXT | Id of the target: an element, or a relationship when target_kind says so. |
| `target_kind` | TEXT | 'element' or 'relationship'. |
| `access_type` | TEXT | For access relationships: read, write, read_write, or unspecified; NULL when the model does not say, and for other types. |
| `influence_strength` | TEXT | For influence relationships: the strength, such as + or 5; NULL when not given, and for other types. |
| `directed` | INTEGER | For associations: 1 when directed, else 0; NULL for other types. |
| `container` | TEXT | Name of the top-level folder. |
| `location` | TEXT | JSON array of the sub-folder names below the container, such as ["Sales", "Core"]; search it with json_each. |

### `views`

One row per view (diagram).

| Column | Type | Holds |
| --- | --- | --- |
| `id` | TEXT | View id, as in the model file. |
| `name` | TEXT | Name; the empty string when the view has none. |
| `documentation` | TEXT | Documentation; the empty string when there is none. |
| `container` | TEXT | Name of the top-level folder. |
| `location` | TEXT | JSON array of the sub-folder names below the container, such as ["Sales", "Core"]; search it with json_each. |

### `view_members`

One row per element or relationship shown in a view.

| Column | Type | Holds |
| --- | --- | --- |
| `view_id` | TEXT | Id of the view. |
| `member_id` | TEXT | Id of the element or relationship shown. |
| `member_kind` | TEXT | 'element' or 'relationship'. |

### `specializations`

One row per specialization (Archi profile) defined in the model.

| Column | Type | Holds |
| --- | --- | --- |
| `name` | TEXT | Specialization name. The same name on different types is a different specialization. |
| `concept_type` | TEXT | The ArchiMate type the specialization applies to. |

### `properties`

One row per property value of an element or relationship.

| Column | Type | Holds |
| --- | --- | --- |
| `owner_id` | TEXT | Id of the element or relationship that has the property. |
| `owner_kind` | TEXT | 'element' or 'relationship'. |
| `key` | TEXT | Property key. |
| `value` | TEXT | Property value. |
| `position` | INTEGER | Order of the value among the values of the same key on the same owner, from 0. |

### `derived_relationships`

One row per chain of modeled relationships from which the ArchiMate derivation rules derive a relationship, so the same type, source, and target can appear once per chain: use SELECT DISTINCT type, source_id, target_id for the relationships themselves. Computed on first read.

| Column | Type | Holds |
| --- | --- | --- |
| `type` | TEXT | Type of the derived relationship, such as ServingRelationship. |
| `source_id` | TEXT | Id of the source element. |
| `target_id` | TEXT | Id of the target element. |
| `chain` | TEXT | JSON array of the ids of the modeled relationships in the chain, in order; expand it with json_each and join relationships to explain the derivation. |
| `chain_length` | INTEGER | Number of modeled relationships in the chain. |
| `specialization` | TEXT | Specialization name kept from the chain, or NULL; always NULL for structural types. |
| `access_type` | TEXT | For derived access relationships, as in relationships; else NULL. |
| `influence_strength` | TEXT | For derived influence relationships, as in relationships; else NULL. |

### `implicit_plateau_members`

One row per plateau and modeled relationship that touches it without being aggregated by it: its source or target is a member of the plateau. It does not necessarily exist in the architecture state the plateau stands for.

| Column | Type | Holds |
| --- | --- | --- |
| `plateau_id` | TEXT | Id of the plateau. |
| `relationship_id` | TEXT | Id of the relationship. |
| `matched_end` | TEXT | The end that is a member of the plateau: 'source', 'target', or 'both'. An end that is a relationship with only one end in the plateau does not count towards 'both'. Relationships joined by a junction count as one and share it. |

### `concepts`

SQL view: one row per element and per relationship, to join relationship ends of either kind.

| Column | Type | Holds |
| --- | --- | --- |
| `id` | TEXT | Id of the element or relationship. |
| `kind` | TEXT | 'element' or 'relationship'. |
| `type` | TEXT | ArchiMate type as Archi names it. |
| `name` | TEXT | Name; the empty string when there is none. |

### Joins

- relationships.source_id and relationships.target_id = concepts.id (either kind), or elements.id when the kind is 'element', or relationships.id when it is 'relationship'
- view_members.view_id = views.id; view_members.member_id = elements.id or relationships.id, by member_kind
- properties.owner_id = elements.id or relationships.id, by owner_kind
- elements.specialization = specializations.name AND elements.type = specializations.concept_type (the same for relationships)
- derived_relationships.source_id and target_id = elements.id (derived relationships always connect elements); json_each(derived_relationships.chain).value = relationships.id
- implicit_plateau_members.plateau_id = elements.id; implicit_plateau_members.relationship_id = relationships.id

### Notes

- Only one statement per query, and it must only read: SELECT, WITH, and schema pragmas such as pragma_table_info.
- No foreign keys are declared, because a relationship's end can be an element or a relationship.
- Empty text is the empty string; NULL means that a column does not apply or the model does not say.
- A query is stopped after 5 seconds. The first query that reads derived_relationships also computes it, within the same limit.
- derived_relationships uses the server's maximum chain length. Modeled relationships are only in relationships, derived ones only in derived_relationships.
- The explicit members of a plateau are not in implicit_plateau_members: they are the targets of its AggregationRelationship and CompositionRelationship rows in relationships.
<!-- generated:sql-schema:end -->
