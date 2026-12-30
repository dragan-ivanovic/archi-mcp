"""Checks for src/archimate_mcp/plateaus.sdd."""

import pytest

from archimate_mcp.model import Element, Model, Relationship
from archimate_mcp.plateaus import all_implicit_members, plateau_members
from archimate_mcp.queries import QueryError

TYPES = {"P": "Plateau", "P1": "Plateau", "P2": "Plateau", "G": "Grouping", "J": "Junction", "J1": "Junction",
         "J2": "Junction", "WP": "WorkPackage", "Gap": "Gap", "Del": "Deliverable", "Ev": "ImplementationEvent"}


def build(*rels):
    """Relationships as (id, type without suffix, source, target). An end that is not a relationship is an element,
    typed by TYPES, or else an application component."""
    ids = {r[0] for r in rels}
    names = dict.fromkeys(end for r in rels for end in r[2:] if end not in ids)
    return Model.build(
        elements=[Element(id=n, type=TYPES.get(n, "ApplicationComponent"), name=n) for n in names],
        relationships=[Relationship(id=i, type=f"{t}Relationship", source=s, target=d) for i, t, s, d in rels],
    )


def members(model, plateau="P", **kw):
    """The members as {id: matched end}, with None for explicit members."""
    page = plateau_members(model, plateau, **kw)
    assert len({i["id"] for i in page["items"]}) == page["total"]
    for item in page["items"]:
        assert item["membership"] == ("explicit" if item["matched_end"] is None else "implicit")
    return {i["id"]: i["matched_end"] for i in page["items"]}


# Scenario: explicit members
def test_explicit_members():
    m = build(("pa", "Aggregation", "P", "A"), ("pb", "Composition", "P", "B"))
    assert members(m) == {"A": None, "B": None}


def test_other_relationships_from_a_plateau_do_not_make_members():
    m = build(("pa", "Association", "P", "A"), ("pb", "Realization", "P", "B"), ("bp", "Aggregation", "G", "P"))
    assert members(m, implicit="either") == {}


# Scenario: relationship as an explicit member
def test_relationship_as_an_explicit_member():
    m = build(("f", "Flow", "A", "B"), ("pf", "Aggregation", "P", "f"))
    assert members(m) == members(m, implicit="either") == {"f": None}


# Scenario: implicit members are off by default
def test_implicit_members_are_off_by_default():
    m = build(("pa", "Aggregation", "P", "A"), ("f", "Flow", "A", "B"))
    assert members(m) == members(m, implicit="off") == {"A": None}


# Scenario: one endpoint in the plateau
def test_one_endpoint_in_the_plateau():
    m = build(("pa", "Aggregation", "P", "A"), ("f", "Flow", "A", "B"), ("s", "Serving", "C", "A"),
              ("far", "Flow", "B", "C"))
    assert members(m, implicit="either") == {"A": None, "f": "source", "s": "target"}


# Scenario: only relationships with both endpoints in the plateau
def test_only_relationships_with_both_endpoints_in_the_plateau():
    m = build(("pa", "Aggregation", "P", "A"), ("pb", "Aggregation", "P", "B"), ("ab", "Flow", "A", "B"),
              ("ac", "Flow", "A", "C"))
    assert members(m, implicit="both") == {"A": None, "B": None, "ab": "both"}


# Scenario: explicit member with a matching endpoint
def test_explicit_member_with_a_matching_endpoint():
    m = build(("pa", "Aggregation", "P", "A"), ("f", "Flow", "A", "B"), ("pf", "Aggregation", "P", "f"))
    assert members(m, implicit="either") == {"A": None, "f": None}


# Scenario: relationship in several plateaus
def test_relationship_in_several_plateaus():
    m = build(("pa", "Aggregation", "P1", "A"), ("pb", "Aggregation", "P2", "B"), ("f", "Flow", "A", "B"))
    assert members(m, "P1", implicit="either") == {"A": None, "f": "source"}
    assert members(m, "P2", implicit="either") == {"B": None, "f": "target"}


# Scenario: explicit in one plateau and implicit in another
def test_explicit_in_one_plateau_and_implicit_in_another():
    m = build(("f", "Flow", "A", "B"), ("pf", "Aggregation", "P1", "f"), ("pb", "Aggregation", "P2", "B"))
    assert members(m, "P1", implicit="either") == {"f": None}
    assert members(m, "P2", implicit="either") == {"B": None, "f": "target"}


# Scenario: links of plateaus are not members
def test_links_of_plateaus_are_not_members():
    m = build(("p1a", "Aggregation", "P1", "A"), ("p2a", "Aggregation", "P2", "A"), ("w", "Association", "WP", "A"))
    assert members(m, "P1", implicit="either") == {"A": None}


@pytest.mark.parametrize("other", ["P2", "Gap", "WP", "Del", "Ev"])
def test_links_of_implementation_and_migration_elements_are_not_members(other):
    m = build(("pa", "Aggregation", "P", "A"), ("out", "Association", "A", other), ("in", "Association", other, "A"))
    assert members(m, implicit="either") == {"A": None}


def test_link_of_a_work_package_can_be_an_explicit_member():
    m = build(("w", "Association", "WP", "A"), ("pw", "Aggregation", "P", "w"))
    assert members(m, implicit="either") == {"w": None}


# Scenario: contents of a member
def test_contents_of_a_member():
    m = build(("pg", "Aggregation", "P", "G"), ("ga", "Composition", "G", "A"), ("f", "Flow", "A", "B"))
    assert members(m, implicit="either") == {"G": None, "ga": "source"}


def test_contents_of_a_nested_plateau():
    m = build(("pp", "Aggregation", "P1", "P2"), ("pa", "Aggregation", "P2", "A"), ("f", "Flow", "A", "B"))
    assert members(m, "P1", implicit="either") == {"P2": None}


# Scenario: relationship that connects to a member relationship
def test_relationship_that_connects_to_a_member_relationship():
    m = build(("pa", "Aggregation", "P", "A"), ("f", "Flow", "A", "B"), ("as", "Association", "C", "f"))
    assert members(m, implicit="either") == {"A": None, "f": "source", "as": "target"}


# Scenario: relationship that connects to a relationship with one endpoint in the plateau
def test_relationship_that_connects_to_a_relationship_with_one_endpoint_in_the_plateau():
    m = build(("pa", "Aggregation", "P", "A"), ("pb", "Aggregation", "P", "B"), ("as", "Association", "A", "f"),
              ("f", "Flow", "B", "C"))
    assert members(m, implicit="either") == {"A": None, "B": None, "as": "source", "f": "source"}
    assert members(m, implicit="both") == {"A": None, "B": None}


# Scenario: relationship that connects to a relationship with both endpoints in the plateau
def test_relationship_that_connects_to_a_relationship_with_both_endpoints_in_the_plateau():
    # "as" comes first in the model, so its target "f" is known to be matched at both ends only afterwards.
    m = build(("pa", "Aggregation", "P", "A"), ("pb", "Aggregation", "P", "B"), ("as2", "Association", "A", "as"),
              ("as", "Association", "A", "f"), ("f", "Flow", "A", "B"))
    assert members(m, implicit="both") == {"A": None, "B": None, "as2": "both", "as": "both", "f": "both"}


def test_the_end_that_is_fully_in_the_plateau_is_the_matched_end():
    m = build(("pa", "Aggregation", "P", "A"), ("f", "Flow", "A", "C"), ("g", "Flow", "D", "A"),
              ("fa", "Association", "f", "A"), ("fg", "Association", "f", "g"))
    assert members(m, implicit="either") == {"A": None, "f": "source", "g": "target", "fa": "target", "fg": "source"}


def test_explicit_relationship_as_an_endpoint_is_fully_in_the_plateau():
    m = build(("pa", "Aggregation", "P", "A"), ("f", "Flow", "B", "C"), ("pf", "Aggregation", "P", "f"),
              ("as", "Association", "A", "f"))
    assert members(m, implicit="both") == {"A": None, "f": None, "as": "both"}


def test_relationships_that_connect_to_each_other_are_not_both_because_of_each_other():
    m = build(("pa", "Aggregation", "P", "A"), ("x", "Association", "A", "y"), ("y", "Association", "A", "x"))
    assert members(m, implicit="either") == {"A": None, "x": "source", "y": "source"}


# Scenario: relationships joined by a junction
def test_relationships_joined_by_a_junction():
    m = build(("pa", "Aggregation", "P", "A"), ("aj", "Triggering", "A", "J"), ("cj", "Triggering", "C", "J"),
              ("jb", "Triggering", "J", "B"))
    assert members(m, implicit="either") == {"A": None, "aj": "source", "cj": "source", "jb": "source"}


# Scenario: relationships joined through two junctions
def test_relationships_joined_through_two_junctions():
    m = build(("pa", "Aggregation", "P", "A"), ("pb", "Aggregation", "P", "B"), ("a1", "Triggering", "A", "J1"),
              ("12", "Triggering", "J1", "J2"), ("2b", "Triggering", "J2", "B"))
    assert members(m, implicit="both") == {"A": None, "B": None, "a1": "both", "12": "both", "2b": "both"}


# Scenario: junction as the only member
def test_junction_as_the_only_member():
    m = build(("pj", "Aggregation", "P", "J"), ("aj", "Triggering", "A", "J"), ("jb", "Triggering", "J", "B"))
    assert members(m, implicit="either") == {"J": None}


def test_plateau_that_aggregates_the_junction_too():
    m = build(("pj", "Aggregation", "P", "J"), ("pa", "Aggregation", "P", "A"), ("aj", "Triggering", "A", "J"),
              ("jb", "Triggering", "J", "B"))
    assert members(m, implicit="either") == {"J": None, "A": None, "aj": "source", "jb": "source"}


def test_explicit_leg_of_a_junction_stays_explicit_and_does_not_add_the_others():
    m = build(("aj", "Triggering", "A", "J"), ("jb", "Triggering", "J", "B"), ("p", "Aggregation", "P", "aj"))
    assert members(m, implicit="either") == {"aj": None}


def test_work_package_at_a_junction_does_not_join():
    m = build(("pa", "Aggregation", "P", "A"), ("aj", "Triggering", "A", "J"), ("jb", "Triggering", "J", "B"),
              ("wj", "Triggering", "WP", "J"))
    assert members(m, implicit="either") == {"A": None, "aj": "source", "jb": "source"}


# Scenario: members of something that is not a plateau
@pytest.mark.parametrize("id_", ["A", "pa", "nope"])
def test_members_of_something_that_is_not_a_plateau(id_):
    with pytest.raises(QueryError, match=id_):
        plateau_members(build(("pa", "Aggregation", "P", "A")), id_)


def test_unknown_option_is_rejected():
    with pytest.raises(QueryError, match="either"):
        plateau_members(build(("pa", "Aggregation", "P", "A")), "P", implicit="on")


def test_members_are_summaries_in_pages_ordered_by_name():
    m = build(("pb", "Aggregation", "P", "B"), ("pa", "Aggregation", "P", "A"), ("f", "Flow", "A", "B"))
    page = plateau_members(m, "P", implicit="either", limit=2)
    assert (page["total"], page["limit"], page["offset"]) == (3, 2, 0)
    assert page["items"] == [
        {"id": "f", "name": "", "type": "FlowRelationship", "specialization": None, "source": "A", "target": "B",
         "membership": "implicit", "matched_end": "both"},
        {"id": "A", "name": "A", "type": "ApplicationComponent", "specialization": None, "membership": "explicit",
         "matched_end": None},
    ]


def test_all_implicit_members_match_the_members_of_each_plateau():
    m = build(("p1a", "Aggregation", "P1", "A"), ("p2b", "Aggregation", "P2", "B"), ("f", "Flow", "A", "B"),
              ("aj", "Triggering", "A", "J"), ("jb", "Triggering", "J", "B"), ("as", "Association", "C", "f"))
    found = {(x.plateau, x.relationship, x.matched_end) for x in all_implicit_members(m)}
    expected = {
        (p, i, end) for p in ("P1", "P2") for i, end in members(m, p, implicit="either").items() if end is not None
    }
    assert found == expected and len(found) == 8
