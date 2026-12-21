"""Find the relationships that valid ArchiMate derivation rules yield from chains of modeled relationships.

A chain is written as one letter per step:

    s  structural relationship, followed from source to target
    r  structural relationship, read in reverse (only after a flow)
    d  dependency relationship: serving, access, or influence
    f  flow
    t  triggering

The four rules are then one pattern. A flow needs at least one structural step around it; triggerings need one, or
a second triggering:

    structural  ss+          dependency  s+d
    flow        s+fr* | fr+  triggering  s+t+s* | t+s+ | tt+

The rule on loops makes every chain a simple path: no element appears twice. Searches stop as soon as a path can no
longer become a valid chain, and never go beyond the maximum chain length. Nothing here changes the model.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Literal

from archimate_mcp.model import Model, Relationship, Specialization

STRUCTURAL = ("CompositionRelationship", "AggregationRelationship", "AssignmentRelationship", "RealizationRelationship")
STRENGTH = {t: len(STRUCTURAL) - i for i, t in enumerate(STRUCTURAL)}  # composition is strongest
DEPENDENCY = frozenset({"ServingRelationship", "AccessRelationship", "InfluenceRelationship"})
LETTER = {**dict.fromkeys(STRUCTURAL, "s"), **dict.fromkeys(DEPENDENCY, "d"),
          "FlowRelationship": "f", "TriggeringRelationship": "t"}

_VALID = re.compile(r"ss+|s+d|s+fr*|fr+|s+t+s*|t+s+|tt+")
_PREFIX = re.compile(r"s*|s+d|s*fr*|s*t+s*")  # can still grow into a valid chain at its end
_SUFFIX = re.compile(r"s*|s*d|r*|s*fr*|s*t+s*")  # can still grow into a valid chain at its start
_INFIX = re.compile(r"s*d?|r*|s*fr*|s*t*s*")  # can still grow at both ends

Direction = Literal["outgoing", "incoming"]


class DerivationError(ValueError):
    """A request naming an id that is not an element or relationship of the kind it needs."""


class DerivationStopped(Exception):
    """Deriving a whole model was stopped by its caller before it finished."""


@dataclass(frozen=True)
class Step:
    relationship: Relationship
    reverse: bool

    @property
    def letter(self) -> str:
        return "r" if self.reverse else LETTER[self.relationship.type]

    @property
    def start(self) -> str:
        return self.relationship.target if self.reverse else self.relationship.source

    @property
    def end(self) -> str:
        return self.relationship.source if self.reverse else self.relationship.target


@dataclass(frozen=True)
class Derived:
    """A derived relationship: no id and no properties, only what its chain gives it."""

    type: str
    source: str
    target: str
    chain: tuple[str, ...]
    specialization: Specialization | None = None
    access_type: str | None = None
    influence_strength: str | None = None


@dataclass(frozen=True)
class Found:
    modeled: tuple[Relationship, ...]
    derived: tuple[Derived, ...]


# --- operations


def relationships_between(model: Model, a: str, b: str, *, max_length: int) -> Found:
    """Modeled relationships in either direction, and derived ones from either element to the other."""
    _need_element(model, a)
    _need_element(model, b)
    graph = _Graph(model)
    chains = [c for c in graph.forward(a, max_length) if c[-1].end == b]
    chains += [c for c in graph.forward(b, max_length) if c[-1].end == a]
    modeled = [r for r in model.relationships.values() if {r.source, r.target} == {a, b}]
    return Found(tuple(modeled), _derive(model, graph, chains, max_length))


def relationships_of(
    model: Model,
    element: str,
    *,
    direction: Direction = "outgoing",
    types: Iterable[str] | None = None,
    max_length: int,
) -> Found:
    """Modeled and derived relationships with the element as their source, or as their target when incoming."""
    _need_element(model, element)
    wanted = frozenset(types) if types is not None else None
    graph = _Graph(model)
    if direction == "outgoing":
        chains = list(graph.forward(element, max_length))
        modeled = [r for r in model.relationships.values() if r.source == element]
    elif direction == "incoming":
        chains = list(graph.backward(element, max_length))
        modeled = [r for r in model.relationships.values() if r.target == element]
    else:
        raise DerivationError(f"direction must be 'outgoing' or 'incoming', not {direction!r}")
    found = _derive(model, graph, chains, max_length)
    if wanted is not None:
        modeled = [r for r in modeled if r.type in wanted]
        found = tuple(x for x in found if x.type in wanted)
    return Found(tuple(modeled), found)


def derive_from_relationship(model: Model, relationship_id: str, *, max_length: int) -> tuple[Derived, ...]:
    """The derived relationships whose chain includes the given modeled relationship."""
    rel = model.relationships.get(relationship_id)
    if rel is None:
        raise DerivationError(f"the model has no relationship with the id {relationship_id!r}")
    graph = _Graph(model)
    return _derive(model, graph, graph.through(rel, max_length), max_length)


def derive_all(model: Model, *, max_length: int, stop: Callable[[], bool] = lambda: False) -> tuple[Derived, ...]:
    """Every relationship derived in the model: the outgoing derived relationships of every element, together.

    `stop` is asked before each element and each chain; when it answers true, DerivationStopped is raised.
    """
    graph = _Graph(model)

    def chains() -> Iterator[tuple[Step, ...]]:
        for element in sorted(model.elements):
            if stop():
                raise DerivationStopped
            for chain in graph.forward(element, max_length):
                if stop():
                    raise DerivationStopped
                yield chain

    return _derive(model, graph, chains(), max_length)


# --- deriving from chains


def _derive(model: Model, graph: _Graph, chains: Iterable[tuple[Step, ...]], max_length: int) -> tuple[Derived, ...]:
    existing = {(r.type, r.source, r.target) for r in model.relationships.values()}
    strongest: dict[tuple[str, str], int] = {}
    results: dict[tuple[str, ...], Derived] = {}
    for chain in chains:
        x = _from_chain(chain)
        if (x.type, x.source, x.target) in existing:
            continue
        if x.type in STRENGTH:
            pair = (x.source, x.target)
            if pair not in strongest:
                strongest[pair] = graph.strongest_structural(*pair, max_length)
            if STRENGTH[x.type] < strongest[pair]:
                continue
        results[x.chain] = x
    return tuple(sorted(results.values(), key=lambda x: x.chain))


def _from_chain(chain: tuple[Step, ...]) -> Derived:
    letters = "".join(step.letter for step in chain)
    ids = tuple(step.relationship.id for step in chain)
    source, target = chain[0].start, chain[-1].end
    if set(letters) == {"s"}:
        weakest = max((step.relationship.type for step in chain), key=STRUCTURAL.index)
        return Derived(weakest, source, target, ids)
    keys = [step.relationship for step in chain if step.letter in "dft"]
    key = keys[0]
    shared = {k.specialization for k in keys}  # several only for triggerings
    return Derived(
        key.type, source, target, ids, shared.pop() if len(shared) == 1 else None,
        access_type=key.access_type if key.type == "AccessRelationship" else None,
        influence_strength=key.influence_strength if key.type == "InfluenceRelationship" else None,
    )


# --- searching


class _Graph:
    """The steps a chain may take, indexed by the element they start from and by the element they end at."""

    def __init__(self, model: Model) -> None:
        self._out: dict[str, list[Step]] = {}
        self._in: dict[str, list[Step]] = {}
        junctions = {e.id for e in model.elements.values() if e.type == "Junction"}
        for rel in model.relationships.values():
            ends = (rel.source, rel.target)
            if rel.type not in LETTER or any(e not in model.elements or e in junctions for e in ends):
                continue
            steps = [Step(rel, reverse=False)] + ([Step(rel, reverse=True)] if rel.type in STRENGTH else [])
            for step in steps:
                self._out.setdefault(step.start, []).append(step)
                self._in.setdefault(step.end, []).append(step)

    def forward(self, start: str, max_length: int) -> Iterator[tuple[Step, ...]]:
        """Every valid chain that starts at an element."""
        yield from self._extend((), "", start, {start}, max_length, require_prefix=True)

    def backward(self, end: str, max_length: int) -> Iterator[tuple[Step, ...]]:
        """Every valid chain that ends at an element."""
        yield from self._prepend((), "", end, {end}, max_length, _SUFFIX, complete=True)

    def through(self, rel: Relationship, max_length: int) -> Iterator[tuple[Step, ...]]:
        """Every valid chain that includes a relationship, followed forwards or, if structural, in reverse."""
        for step in self._out.get(rel.source, []) + self._out.get(rel.target, []):
            if step.relationship is not rel or step.start == step.end:
                continue
            for before in self._prepend((step,), step.letter, step.start, {step.start, step.end}, max_length, _INFIX):
                visited = {s.start for s in before} | {before[-1].end}
                letters = "".join(s.letter for s in before)
                yield from self._extend(before, letters, step.end, visited, max_length, require_prefix=True)

    def strongest_structural(self, source: str, target: str, max_length: int) -> int:
        """The strength of the strongest modeled or derived structural relationship from source to target."""
        best = 0
        for steps in self._out.get(source, []):
            if steps.letter == "s" and steps.end == target:
                best = max(best, STRENGTH[steps.relationship.type])
        for chain in self._structural_paths(source, target, max_length):
            best = max(best, min(STRENGTH[s.relationship.type] for s in chain))
        return best

    def _structural_paths(self, start: str, target: str, max_length: int) -> Iterator[tuple[Step, ...]]:
        stack: list[tuple[tuple[Step, ...], frozenset[str]]] = [((), frozenset({start}))]
        while stack:
            chain, visited = stack.pop()
            here = chain[-1].end if chain else start
            if len(chain) >= 2 and here == target:
                yield chain
                continue
            if len(chain) == max_length:
                continue
            for step in self._out.get(here, []):
                if step.letter == "s" and step.end not in visited:
                    stack.append((chain + (step,), visited | {step.end}))

    def _extend(self, chain, letters, here, visited, max_length, require_prefix) -> Iterator[tuple[Step, ...]]:
        if chain and _VALID.fullmatch(letters):
            yield chain
        if len(chain) == max_length:
            return
        for step in self._out.get(here, []):
            grown = letters + step.letter
            if step.end in visited or (require_prefix and not _PREFIX.fullmatch(grown)):
                continue
            yield from self._extend(chain + (step,), grown, step.end, visited | {step.end}, max_length, require_prefix)

    def _prepend(self, chain, letters, here, visited, max_length, pattern, complete=False):
        """Grow a chain at its start. With complete=True, yield valid chains; otherwise yield every viable start."""
        if complete:
            if chain and _VALID.fullmatch(letters):
                yield chain
        else:
            yield chain
        if len(chain) == max_length:
            return
        for step in self._in.get(here, []):
            grown = step.letter + letters
            if step.start in visited or not pattern.fullmatch(grown):
                continue
            yield from self._prepend(
                (step,) + chain, grown, step.start, visited | {step.start}, max_length, pattern, complete
            )


def _need_element(model: Model, id_: str) -> None:
    if id_ not in model.elements:
        raise DerivationError(f"the model has no element with the id {id_!r}")
