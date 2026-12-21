# How derived relationships are found

A model says more than it draws. If an application component is composed of a module, and that module serves a
business process, then the component serves the process too, even if nobody drew that line. ArchiMate calls this
*derivation*. The server derives relationships by the rules below, which follow the ArchiMate 3.2 specification, and
returns each one with the chain of drawn (modeled) relationships it comes from, so you can check it.

## ArchiMate relationships

Derivation works with three groups of ArchiMate relationships.

**Structural relationships**, listed from strongest to weakest:

1. Composition: A consists of B, and B cannot exist without A.
2. Aggregation: A groups B, and B can also exist on its own.
3. Assignment: A is allocated to perform or hold B, such as an actor to a role or a component to a function.
4. Realization: A brings B about in practice, such as a component realizing a service.

**Dependency relationships:**

- Serving: A provides its functionality to B.
- Access: A reads or writes the data or object B.
- Influence: A affects B, possibly with a strength such as `+` or `--`.

**Dynamic relationships:**

- Triggering: A causes B to start.
- Flow: something, such as information or goods, passes from A to B.

**Specialization and association** are ArchiMate relationships too, but they are not covered by the derivation
rules: a specialization says that one concept is a kind of another, and an association records an unspecified
link. Neither takes part in a chain, and nothing is derived from them.

## Chains

A *chain* is a path of modeled relationships, each starting where the previous one ends: `A → B → C`. A chain never
visits an element twice, and never ends where it started. The server follows chains up to a maximum length, 5
relationships unless whoever runs the server sets `--max-chain-length` differently. Longer chains are not searched,
so a relationship that would need one is not found.

Besides specialization and association, junctions and relationships drawn onto other relationships never take part
in a chain either.

## The rules

In the examples, `A ◆→ B` means "A is composed of B", and other arrows are named.

**Structural.** Two or more structural relationships in a row give a relationship of the weakest type in the
chain:

- `A ◆→ B ◆→ C` gives "A is composed of C".
- `A ◆→ B`, then `B realizes C`, gives "A realizes C".

When several chains connect the same two elements, only the strongest result is kept.

**Dependency.** One or more structural relationships followed by one dependency relationship give that dependency
from the start of the chain:

- `A ◆→ B`, then `B serves P`, gives "A serves P".
- `A ◆→ B`, then `B reads D`, gives "A reads D". The access type, the influence strength, and the specialization come
  from the dependency relationship.

**Flow.** A flow from X to Y, with structural chains around it:

- `A ◆→ X`, then `X flows to Y`, gives "A flows to Y".
- `X flows to Y`, with `B ◆→ Y`, gives "X flows to B": the flow reaches B, the whole that Y is part of.
- Both together give "A flows to B".

**Triggering.** One or more triggerings in a row, `X triggers … triggers Y`, with structural chains around them:

- `X triggers Y` and `Y triggers Z` give "X triggers Z". Triggering is transitive; flow is not.
- `A ◆→ X`, then `X triggers Y`, gives "A triggers Y".
- `X triggers Y`, with `Y ◆→ B`, gives "X triggers B": the trigger reaches B, a part of Y.

Note the difference at the target end: a flow moves up to the whole that contains its target, while a triggering moves
down to the parts of its target. This follows the ArchiMate specification. A derived triggering keeps a specialization
only when every triggering in its chain has the same one.

The transitivity of triggering is derivation rule DR 8 in the ArchiMate 3.2 specification.

## What you get back

- A derived relationship has no id. It has a type, a source, a target, and its chain: the ids of the modeled
  relationships it follows, in order.
- Each chain gives its own result, so the same relationship can appear once per chain. When you count relationships,
  count distinct type, source, and target.
- When the model already has a relationship of the same type between the same two elements, the derived one is not
  returned.
- `relationships_of`, `relationships_between`, and `derive_from_relationship` derive for one element or relationship.
  The SQL table `derived_relationships` holds them for the whole model.
