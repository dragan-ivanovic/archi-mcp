"""Checks for src/archimate_mcp/derivation.sdd.

Relationships are written as (id, type, source, target); the type drops Archi's "Relationship" suffix. Every element
named in a relationship is created as an application component.
"""

import pytest

from archimate_mcp import derivation as d
from archimate_mcp.model import Element, Model, Relationship, Specialization

L = 5  # maximum chain length unless a test says otherwise


def model(*rels, extra_elements=()):
    names = sorted({n for _, _, s, t, *_ in rels for n in (s, t)} - {r[0] for r in rels} - {e.id for e in extra_elements})
    elements = [Element(id=n, type="ApplicationComponent", name=n) for n in names]
    elements += list(extra_elements)
    relationships = [
        Relationship(id=i, type=f"{ty}Relationship", source=s, target=t, **(kw[0] if kw else {}))
        for i, ty, s, t, *kw in rels
    ]
    specs = {r.specialization for r in relationships if r.specialization}
    return Model.build(elements=elements, relationships=relationships, specializations=specs)


def derived(found):
    """The derived relationships as (type without suffix, source, target, chain)."""
    return sorted((x.type.removesuffix("Relationship"), x.source, x.target, x.chain) for x in found)


def between(m, a, b, max_length=L):
    return d.relationships_between(m, a, b, max_length=max_length)


# Scenario: modeled relationships between two elements
def test_modeled_relationships_between_two_elements():
    result = between(model(("AB", "Flow", "A", "B"), ("BA", "Flow", "B", "A")), "A", "B")
    assert sorted(r.id for r in result.modeled) == ["AB", "BA"]
    assert result.derived == ()


# Scenario: derived relationship between two elements
def test_derived_relationship_between_two_elements():
    result = between(model(("AB", "Composition", "A", "B"), ("BC", "Composition", "B", "C")), "A", "C")
    assert derived(result.derived) == [("Composition", "A", "C", ("AB", "BC"))]
    assert result.modeled == ()


# Scenario: derivation starting from a relationship
def test_derivation_starting_from_a_relationship():
    m = model(("AB", "Composition", "A", "B"), ("BC", "Composition", "B", "C"))
    assert derived(d.derive_from_relationship(m, "AB", max_length=L)) == [("Composition", "A", "C", ("AB", "BC"))]


# Scenario: derived relationship that already exists in the model
def test_derived_relationship_that_already_exists_in_the_model():
    m = model(("AB", "Composition", "A", "B"), ("BC", "Composition", "B", "C"), ("AC", "Composition", "A", "C"))
    result = between(m, "A", "C")
    assert [r.id for r in result.modeled] == ["AC"]
    assert result.derived == ()


# Scenario: derivation from a relationship skips existing relationships
def test_derivation_from_a_relationship_skips_existing_relationships():
    m = model(("AB", "Composition", "A", "B"), ("BC", "Composition", "B", "C"), ("AC", "Composition", "A", "C"))
    assert d.derive_from_relationship(m, "AB", max_length=L) == ()


# Scenario: existing relationship of another type
def test_existing_relationship_of_another_type():
    m = model(("AB", "Composition", "A", "B"), ("BC", "Composition", "B", "C"), ("AC", "Association", "A", "C"))
    result = between(m, "A", "C")
    assert [r.id for r in result.modeled] == ["AC"]
    assert derived(result.derived) == [("Composition", "A", "C", ("AB", "BC"))]


# Scenario: weakest type in the chain
def test_weakest_type_in_the_chain():
    m = model(("AB", "Aggregation", "A", "B"), ("BC", "Assignment", "B", "C"))
    assert derived(between(m, "A", "C").derived) == [("Assignment", "A", "C", ("AB", "BC"))]


def test_realization_is_the_weakest_structural_type():
    m = model(("AB", "Realization", "A", "B"), ("BC", "Composition", "B", "C"))
    assert derived(between(m, "A", "C").derived) == [("Realization", "A", "C", ("AB", "BC"))]


# Scenario: chain that revisits an element
def test_chain_that_revisits_an_element():
    m = model(("AB", "Composition", "A", "B"), ("BC", "Composition", "B", "C"), ("CB", "Composition", "C", "B"),
              ("BD", "Composition", "B", "D"))
    assert derived(between(m, "A", "D").derived) == [("Composition", "A", "D", ("AB", "BD"))]


# Scenario: closed chain
def test_closed_chain():
    m = model(("AB", "Composition", "A", "B"), ("BA", "Composition", "B", "A"))
    assert d.derive_from_relationship(m, "AB", max_length=L) == ()


# Scenario: several chains to the same pair
def test_several_chains_to_the_same_pair():
    m = model(("AB", "Composition", "A", "B"), ("BD", "Composition", "B", "D"), ("AC", "Composition", "A", "C"),
              ("CD", "Composition", "C", "D"))
    assert derived(between(m, "A", "D").derived) == [
        ("Composition", "A", "D", ("AB", "BD")), ("Composition", "A", "D", ("AC", "CD"))]


# Scenario: strongest type wins
def test_strongest_type_wins():
    m = model(("AB", "Composition", "A", "B"), ("BD", "Composition", "B", "D"), ("AC", "Aggregation", "A", "C"),
              ("CD", "Composition", "C", "D"))
    assert derived(between(m, "A", "D").derived) == [("Composition", "A", "D", ("AB", "BD"))]


# Scenario: modeled relationship stronger than a derived one
def test_modeled_relationship_stronger_than_a_derived_one():
    m = model(("AB", "Aggregation", "A", "B"), ("BC", "Aggregation", "B", "C"), ("AC", "Composition", "A", "C"))
    result = between(m, "A", "C")
    assert [r.id for r in result.modeled] == ["AC"]
    assert result.derived == ()


# Scenario: modeled relationship weaker than a derived one
def test_modeled_relationship_weaker_than_a_derived_one():
    m = model(("AB", "Composition", "A", "B"), ("BC", "Composition", "B", "C"), ("AC", "Aggregation", "A", "C"))
    result = between(m, "A", "C")
    assert [r.id for r in result.modeled] == ["AC"]
    assert derived(result.derived) == [("Composition", "A", "C", ("AB", "BC"))]


# Scenario: stronger chain that does not contain the given relationship
def test_stronger_chain_that_does_not_contain_the_given_relationship():
    m = model(("AB", "Aggregation", "A", "B"), ("BC", "Composition", "B", "C"), ("AD", "Composition", "A", "D"),
              ("DC", "Composition", "D", "C"))
    assert d.derive_from_relationship(m, "AB", max_length=L) == ()


# Scenario: dependency through a structural relationship
def test_dependency_through_a_structural_relationship():
    m = model(("AB", "Serving", "A", "B"), ("CA", "Composition", "C", "A"))
    assert derived(between(m, "C", "B").derived) == [("Serving", "C", "B", ("CA", "AB"))]


# Scenario: dependency through a structural chain
def test_dependency_through_a_structural_chain():
    m = model(("AB", "Serving", "A", "B"), ("CA", "Aggregation", "C", "A"), ("DC", "Assignment", "D", "C"))
    assert derived(between(m, "D", "B").derived) == [("Serving", "D", "B", ("DC", "CA", "AB"))]


def test_a_dependency_alone_derives_nothing():
    m = model(("AB", "Serving", "A", "B"), ("BC", "Serving", "B", "C"))
    assert between(m, "A", "C").derived == ()


# Scenario: access type of a derived access relationship
def test_access_type_of_a_derived_access_relationship():
    m = model(("AB", "Access", "A", "B", {"access_type": "read"}), ("CA", "Composition", "C", "A"))
    (x,) = between(m, "C", "B").derived
    assert (x.type, x.access_type) == ("AccessRelationship", "read")


def test_a_missing_access_type_stays_missing():
    m = model(("AB", "Access", "A", "B"), ("CA", "Composition", "C", "A"))
    (x,) = between(m, "C", "B").derived
    assert x.access_type is None


# Scenario: influence strength of a derived influence relationship
def test_influence_strength_of_a_derived_influence_relationship():
    m = model(("AB", "Influence", "A", "B", {"influence_strength": "++"}), ("CA", "Composition", "C", "A"))
    (x,) = between(m, "C", "B").derived
    assert (x.type, x.influence_strength) == ("InfluenceRelationship", "++")


# Scenario: specialization of a derived dependency relationship
def test_specialization_of_a_derived_dependency_relationship():
    hosting = Specialization("Hosting", "ServingRelationship")
    m = model(("AB", "Serving", "A", "B", {"specialization": hosting}), ("CA", "Composition", "C", "A"))
    (x,) = between(m, "C", "B").derived
    assert x.specialization == hosting


# Scenario: derived structural relationship has no specialization
def test_derived_structural_relationship_has_no_specialization():
    core = Specialization("Core", "CompositionRelationship")
    m = model(("AB", "Composition", "A", "B", {"specialization": core}), ("BC", "Composition", "B", "C"))
    (x,) = between(m, "A", "C").derived
    assert x.specialization is None


# Scenario: flow derived through a structural relationship at its source
def test_flow_derived_through_a_structural_relationship_at_its_source():
    m = model(("XY", "Flow", "X", "Y"), ("AX", "Composition", "A", "X"))
    assert derived(between(m, "A", "Y").derived) == [("Flow", "A", "Y", ("AX", "XY"))]


# Scenario: flow derived through a structural relationship at its target
def test_flow_derived_through_a_structural_relationship_at_its_target():
    m = model(("XY", "Flow", "X", "Y"), ("BY", "Composition", "B", "Y"))
    assert derived(between(m, "X", "B").derived) == [("Flow", "X", "B", ("XY", "BY"))]


# Scenario: flow derived through structural relationships at both ends
def test_flow_derived_through_structural_relationships_at_both_ends():
    m = model(("XY", "Flow", "X", "Y"), ("AX", "Composition", "A", "X"), ("BY", "Composition", "B", "Y"))
    assert derived(between(m, "A", "B").derived) == [("Flow", "A", "B", ("AX", "XY", "BY"))]


def test_flow_is_not_derived_to_a_part_of_its_target():
    m = model(("XY", "Flow", "X", "Y"), ("YB", "Composition", "Y", "B"))
    assert between(m, "X", "B").derived == ()


# Scenario: specialization of a derived flow
def test_specialization_of_a_derived_flow():
    mq = Specialization("MQ", "FlowRelationship")
    m = model(("XY", "Flow", "X", "Y", {"specialization": mq}), ("AX", "Composition", "A", "X"))
    (x,) = between(m, "A", "Y").derived
    assert x.specialization == mq


# Scenario: triggering derived through a structural relationship at its source
def test_triggering_derived_through_a_structural_relationship_at_its_source():
    m = model(("XY", "Triggering", "X", "Y"), ("AX", "Composition", "A", "X"))
    assert derived(between(m, "A", "Y").derived) == [("Triggering", "A", "Y", ("AX", "XY"))]


# Scenario: triggering derived through a structural relationship at its target
def test_triggering_derived_through_a_structural_relationship_at_its_target():
    m = model(("XY", "Triggering", "X", "Y"), ("YB", "Composition", "Y", "B"))
    assert derived(between(m, "X", "B").derived) == [("Triggering", "X", "B", ("XY", "YB"))]


# Scenario: triggering derived through structural relationships at both ends
def test_triggering_derived_through_structural_relationships_at_both_ends():
    m = model(("XY", "Triggering", "X", "Y"), ("AX", "Composition", "A", "X"), ("YB", "Composition", "Y", "B"))
    assert derived(between(m, "A", "B").derived) == [("Triggering", "A", "B", ("AX", "XY", "YB"))]


def test_triggering_is_not_derived_to_the_whole_of_its_target():
    m = model(("XY", "Triggering", "X", "Y"), ("BY", "Composition", "B", "Y"))
    assert between(m, "X", "B").derived == ()


# Scenario: specialization of a derived triggering
def test_specialization_of_a_derived_triggering():
    api = Specialization("API Call", "TriggeringRelationship")
    m = model(("XY", "Triggering", "X", "Y", {"specialization": api}), ("AX", "Composition", "A", "X"))
    (x,) = between(m, "A", "Y").derived
    assert x.specialization == api


# Scenario: triggering derived from two triggerings
def test_triggering_derived_from_two_triggerings():
    m = model(("AB", "Triggering", "A", "B"), ("BC", "Triggering", "B", "C"))
    assert derived(between(m, "A", "C").derived) == [("Triggering", "A", "C", ("AB", "BC"))]


# Scenario: triggering derived from three triggerings
def test_triggering_derived_from_three_triggerings():
    m = model(("AB", "Triggering", "A", "B"), ("BC", "Triggering", "B", "C"), ("CD", "Triggering", "C", "D"))
    found = d.relationships_of(m, "A", types={"TriggeringRelationship"}, max_length=L)
    assert derived(found.derived) == [
        ("Triggering", "A", "C", ("AB", "BC")), ("Triggering", "A", "D", ("AB", "BC", "CD"))]


def test_triggerings_respect_the_maximum_chain_length():
    m = model(("AB", "Triggering", "A", "B"), ("BC", "Triggering", "B", "C"), ("CD", "Triggering", "C", "D"))
    assert between(m, "A", "D", max_length=2).derived == ()
    assert len(between(m, "A", "D", max_length=3).derived) == 1


# Scenario: triggerings combined with structural relationships
def test_triggerings_combined_with_structural_relationships():
    m = model(("PA", "Composition", "P", "A"), ("AB", "Triggering", "A", "B"), ("BC", "Triggering", "B", "C"),
              ("CQ", "Composition", "C", "Q"))
    assert derived(between(m, "P", "Q").derived) == [("Triggering", "P", "Q", ("PA", "AB", "BC", "CQ"))]


def test_structural_relationships_between_triggerings_are_not_combined():
    m = model(("AB", "Triggering", "A", "B"), ("BC", "Composition", "B", "C"), ("CD", "Triggering", "C", "D"))
    assert between(m, "A", "D").derived == ()


# Scenario: triggerings that form a cycle
def test_triggerings_that_form_a_cycle():
    m = model(("AB", "Triggering", "A", "B"), ("BC", "Triggering", "B", "C"), ("CA", "Triggering", "C", "A"))
    assert derived(d.relationships_of(m, "A", max_length=L).derived) == [("Triggering", "A", "C", ("AB", "BC"))]


# Scenario: derived triggering that already exists in the model
def test_derived_triggering_that_already_exists_in_the_model():
    m = model(("AB", "Triggering", "A", "B"), ("BC", "Triggering", "B", "C"), ("AC", "Triggering", "A", "C"))
    assert between(m, "A", "C").derived == ()


# Scenario: shared specialization of triggerings
def test_shared_specialization_of_triggerings():
    api = Specialization("API Call", "TriggeringRelationship")
    m = model(("AB", "Triggering", "A", "B", {"specialization": api}),
              ("BC", "Triggering", "B", "C", {"specialization": api}))
    (x,) = between(m, "A", "C").derived
    assert x.specialization == api


# Scenario: different specializations of triggerings
def test_different_specializations_of_triggerings():
    api = Specialization("API Call", "TriggeringRelationship")
    m = model(("AB", "Triggering", "A", "B", {"specialization": api}), ("BC", "Triggering", "B", "C"))
    (x,) = between(m, "A", "C").derived
    assert x.specialization is None


def test_specialization_of_a_triggering_combined_with_structural_relationships():
    api = Specialization("API Call", "TriggeringRelationship")
    m = model(("PA", "Composition", "P", "A"), ("AB", "Triggering", "A", "B", {"specialization": api}),
              ("BC", "Triggering", "B", "C", {"specialization": api}))
    (x,) = between(m, "P", "C").derived
    assert x.specialization == api


# Scenario: flows are not combined
def test_flows_are_not_combined():
    m = model(("AB", "Flow", "A", "B"), ("BC", "Flow", "B", "C"))
    assert between(m, "A", "C").derived == ()


# Scenario: every derived relationship in a model
def test_every_derived_relationship_in_a_model():
    m = model(("AB", "Composition", "A", "B"), ("BC", "Composition", "B", "C"), ("CD", "Serving", "C", "D"))
    assert derived(d.derive_all(m, max_length=L)) == [
        ("Composition", "A", "C", ("AB", "BC")), ("Serving", "A", "D", ("AB", "BC", "CD")),
        ("Serving", "B", "D", ("BC", "CD"))]


# Scenario: deriving a whole model stopped
def test_deriving_a_whole_model_stopped():
    m = model(("AB", "Composition", "A", "B"), ("BC", "Composition", "B", "C"))
    with pytest.raises(d.DerivationStopped):
        d.derive_all(m, max_length=L, stop=lambda: True)


def test_deriving_a_whole_model_stops_when_asked_midway():
    m = model(*[(f"r{i}", "Composition", f"N{i}", f"N{i + 1}") for i in range(30)])
    calls = []

    def stop():
        calls.append(1)
        return len(calls) > 5

    with pytest.raises(d.DerivationStopped):
        d.derive_all(m, max_length=L, stop=stop)
    assert len(calls) == 6


# Scenario: chain longer than the maximum
def test_chain_longer_than_the_maximum():
    m = model(("AB", "Composition", "A", "B"), ("BC", "Composition", "B", "C"), ("CD", "Composition", "C", "D"))
    assert between(m, "A", "D", max_length=2).derived == ()
    assert len(between(m, "A", "D", max_length=3).derived) == 1


# Scenario: derived relationship in the other direction
def test_derived_relationship_in_the_other_direction():
    m = model(("CB", "Composition", "C", "B"), ("BA", "Composition", "B", "A"))
    assert derived(between(m, "A", "C").derived) == [("Composition", "C", "A", ("CB", "BA"))]


# Scenario: one derived dependency relationship per chain
def test_one_derived_dependency_relationship_per_chain():
    m = model(("AB", "Serving", "A", "B"), ("CA", "Composition", "C", "A"), ("CD", "Composition", "C", "D"),
              ("DA", "Composition", "D", "A"))
    assert derived(between(m, "C", "B").derived) == [
        ("Serving", "C", "B", ("CA", "AB")), ("Serving", "C", "B", ("CD", "DA", "AB"))]


# Scenario: structural children and what they serve
def test_structural_children_and_what_they_serve():
    m = model(("XC", "Composition", "X", "C"), ("CD", "Composition", "C", "D"), ("CZ", "Serving", "C", "Z"),
              ("XW", "Serving", "X", "W"))
    result = d.relationships_of(m, "X", types={"CompositionRelationship", "ServingRelationship"}, max_length=L)
    assert sorted(r.id for r in result.modeled) == ["XC", "XW"]
    assert derived(result.derived) == [("Composition", "X", "D", ("XC", "CD")), ("Serving", "X", "Z", ("XC", "CZ"))]


# Scenario: incoming relationships of an element
def test_incoming_relationships_of_an_element():
    m = model(("PQ", "Composition", "P", "Q"), ("QX", "Serving", "Q", "X"))
    result = d.relationships_of(m, "X", direction="incoming", max_length=L)
    assert [r.id for r in result.modeled] == ["QX"]
    assert derived(result.derived) == [("Serving", "P", "X", ("PQ", "QX"))]


# Scenario: type filter applies to the relationships returned
def test_type_filter_applies_to_the_relationships_returned():
    m = model(("XC", "Composition", "X", "C"), ("CZ", "Serving", "C", "Z"))
    result = d.relationships_of(m, "X", types={"ServingRelationship"}, max_length=L)
    assert result.modeled == ()
    assert derived(result.derived) == [("Serving", "X", "Z", ("XC", "CZ"))]


# --- the Must not: relationships that take no part in a chain


@pytest.mark.parametrize("excluded", ["Association", "Specialization"])
def test_association_and_specialization_take_no_part(excluded):
    m = model(("AB", excluded, "A", "B"), ("BC", "Composition", "B", "C"))
    assert between(m, "A", "C").derived == ()


def test_relationships_that_connect_to_relationships_take_no_part():
    m = model(("AB", "Composition", "A", "B"), ("BR", "Composition", "B", "AB"))
    assert d.relationships_of(m, "A", max_length=L).derived == ()


def test_junctions_take_no_part():
    junction = Element(id="J", type="Junction", name="")
    m = model(("AJ", "Composition", "A", "J"), ("JC", "Composition", "J", "C"), extra_elements=[junction])
    assert between(m, "A", "C").derived == ()


# --- requests


def test_derived_relationships_are_ordered_by_their_chains():
    m = model(("A2", "Composition", "A", "B"), ("B2", "Composition", "B", "D"), ("A1", "Composition", "A", "C"),
              ("C1", "Composition", "C", "D"))
    assert [x.chain for x in between(m, "A", "D").derived] == [("A1", "C1"), ("A2", "B2")]


@pytest.mark.parametrize("call", [
    lambda m: d.relationships_between(m, "A", "nope", max_length=L),
    lambda m: d.relationships_of(m, "nope", max_length=L),
    lambda m: d.derive_from_relationship(m, "nope", max_length=L),
    lambda m: d.relationships_between(m, "A", "AB", max_length=L),
])
def test_unknown_or_wrong_ids_are_rejected(call):
    with pytest.raises(d.DerivationError):
        call(model(("AB", "Composition", "A", "B")))


def test_derivation_never_changes_the_model():
    m = model(("AB", "Composition", "A", "B"), ("BC", "Composition", "B", "C"))
    before = (dict(m.elements), dict(m.relationships))
    between(m, "A", "C")
    d.relationships_of(m, "A", max_length=L)
    d.derive_from_relationship(m, "AB", max_length=L)
    assert (dict(m.elements), dict(m.relationships)) == before


# --- cross-check against brute force on random models


def _brute_force_chains(m, max_length):
    """Every valid chain, found by trying every simple path from every element, without any pruning."""
    graph = d._Graph(m)
    steps = [s for ss in graph._out.values() for s in ss]
    chains = []

    def grow(chain, visited):
        letters = "".join(s.letter for s in chain)
        if chain and d._VALID.fullmatch(letters):
            chains.append(chain)
        if len(chain) < max_length:
            for s in steps:
                if s.start == chain[-1].end and s.end not in visited:
                    grow(chain + (s,), visited | {s.end})

    for s in steps:
        if s.start != s.end:
            grow((s,), {s.start, s.end})
    return chains


def _brute_force_filter(m, chains, max_length):
    existing = {(r.type, r.source, r.target) for r in m.relationships.values()}
    structural_strength = {}
    for r in m.relationships.values():
        if r.type in d.STRENGTH and r.source in m.elements and r.target in m.elements:
            key = (r.source, r.target)
            structural_strength[key] = max(structural_strength.get(key, 0), d.STRENGTH[r.type])
    for c in chains:
        if all(s.letter == "s" for s in c):
            key = (c[0].start, c[-1].end)
            strength = min(d.STRENGTH[s.relationship.type] for s in c)
            structural_strength[key] = max(structural_strength.get(key, 0), strength)
    kept = set()
    for c in chains:
        x = d._from_chain(c)
        if (x.type, x.source, x.target) in existing:
            continue
        if x.type in d.STRENGTH and d.STRENGTH[x.type] < structural_strength[(x.source, x.target)]:
            continue
        kept.add(x)
    return kept


ALL_TYPES = [*d.STRUCTURAL, *sorted(d.DEPENDENCY), "FlowRelationship", "TriggeringRelationship",
             "AssociationRelationship"]
TRIGGERING_AND_STRUCTURAL = [*d.STRUCTURAL, "TriggeringRelationship", "TriggeringRelationship"]


@pytest.mark.parametrize(
    ("seed", "types"),
    [(s, ALL_TYPES) for s in range(300)] + [(s, TRIGGERING_AND_STRUCTURAL) for s in range(300, 400)],
)
def test_matches_brute_force(seed, types):
    import random

    rng = random.Random(seed)
    names = list("ABCDEF")
    rels = [
        Relationship(id=f"r{i:02}", type=rng.choice(types), source=rng.choice(names), target=rng.choice(names))
        for i in range(rng.randint(3, 11))
    ]
    elements = [Element(id=n, type="Junction" if n == "F" else "Node", name=n) for n in names]
    m = Model.build(elements=elements, relationships=rels)
    max_length = rng.randint(2, 4)
    expected = _brute_force_filter(m, _brute_force_chains(m, max_length), max_length)

    for n in names:
        assert set(d.relationships_of(m, n, max_length=max_length).derived) == {x for x in expected if x.source == n}
        assert set(d.relationships_of(m, n, direction="incoming", max_length=max_length).derived) == {
            x for x in expected if x.target == n}
    for r in rels:
        assert set(d.derive_from_relationship(m, r.id, max_length=max_length)) == {
            x for x in expected if r.id in x.chain}
    a, b = rng.sample(names, 2)
    assert set(d.relationships_between(m, a, b, max_length=max_length).derived) == {
        x for x in expected if {x.source, x.target} == {a, b}}
    assert set(d.derive_all(m, max_length=max_length)) == expected
