"""Checks for src/archimate_mcp/model.sdd.

These tests build models directly. The same scenarios are checked end to end, from Archi files, in
test_archi_reader.py and, once the server exists, through the MCP tools.
"""

import dataclasses

import pytest

from archimate_mcp.model import Element, Model, Properties, Relationship, Specialization, View


def element(id_, name="E", type_="ApplicationService", **kw):
    return Element(id=id_, type=type_, name=name, **kw)


def relationship(id_, source, target, type_="Association", **kw):
    return Relationship(id=id_, type=type_, source=source, target=target, **kw)


# Scenario: specialized and vanilla elements
def test_specialized_and_vanilla_elements():
    spec = Specialization("Integration Service", "ApplicationService")
    model = Model.build(
        elements=[element("a", specialization=spec), element("b")],
        specializations=[spec],
    )
    assert model.elements["a"].specialization == spec
    assert model.elements["b"].specialization is None


def test_specialization_belongs_to_one_type():
    assert Specialization("Core", "ApplicationService") != Specialization("Core", "ApplicationComponent")


def test_unused_specializations_are_kept():
    used = Specialization("Integration Service", "ApplicationService")
    unused = Specialization("Hosting", "ServingRelationship")
    model = Model.build(elements=[element("a", specialization=used)], specializations=[used, unused])
    assert unused in model.specializations


# Scenario: elements with the same name
def test_elements_with_the_same_name_stay_distinct():
    model = Model.build(
        elements=[
            element("c1", name="EU Sign", type_="ApplicationComponent"),
            element("s1", name="EU Sign", type_="ApplicationService"),
        ]
    )
    assert set(model.elements) == {"c1", "s1"}


# Scenario: shared id
def test_ids_are_unique_across_elements_relationships_and_views():
    with pytest.raises(ValueError, match="x"):
        Model.build(elements=[element("x")], views=[View(id="x", name="V")])


# Scenario: placeholder element
@pytest.mark.parametrize(
    ("name", "placeholder"),
    [("*Backend Service", True), ("  *Backend Service", True), ("Backend Service", False), ("Backend*", False)],
)
def test_placeholder_element(name, placeholder):
    e = element("a", name=name)
    assert e.name == name
    assert e.placeholder is placeholder


# Scenario: relationship targeting a relationship
def test_relationship_targeting_a_relationship():
    model = Model.build(
        elements=[element("a"), element("b"), element("c")],
        relationships=[relationship("r1", "a", "b", type_="Flow"), relationship("r2", "c", "r1")],
    )
    target = model.relationships["r2"].target
    assert model.kind_of(target) == "relationship"
    assert model.kind_of("a") == "element"


# Scenario: relationship with an unknown end
def test_relationship_with_an_unknown_end_is_rejected():
    with pytest.raises(ValueError, match="missing"):
        Model.build(elements=[element("a")], relationships=[relationship("r", "a", "missing")])


# Scenario: container and location
def test_container_and_location():
    e = element("a", container="Application", location=("B&T", "Imported"))
    assert e.container == "Application"
    assert e.location == ("B&T", "Imported")


# Scenario: view in a sub-folder
def test_view_in_a_sub_folder():
    v = View(id="v", name="Infra overview", container="Views", location=("Infra",))
    assert v.container == "Views"
    assert v.location == ("Infra",)


# Scenario: properties of an element
def test_properties_of_an_element():
    props = Properties.from_pairs([("VC", "Lending"), ("Source", "PD_Export")])
    assert props["VC"] == ("Lending",)
    assert props["Source"] == ("PD_Export",)


# Scenario: repeated property key
def test_repeated_property_key():
    props = Properties.from_pairs([("stereotype", "abstract"), ("stereotype", "virtual")])
    assert sorted(props["stereotype"]) == ["abstract", "virtual"]


# Scenario: identical key-value pair repeated
def test_identical_key_value_pair_repeated():
    props = Properties.from_pairs([("stereotype", "virtual"), ("stereotype", "virtual")])
    assert props["stereotype"] == ("virtual", "virtual")


# Scenario: property without a value
def test_property_without_a_value():
    assert Properties.from_pairs([("card", "")])["card"] == ("",)


def test_property_order_is_not_significant():
    a = Properties.from_pairs([("VC", "Lending"), ("VC", "ITBase"), ("Source", "PD_Export")])
    b = Properties.from_pairs([("Source", "PD_Export"), ("VC", "ITBase"), ("VC", "Lending")])
    assert a == b


# Scenario: documentation of an element
def test_documentation_of_an_element():
    assert element("a", documentation="Signs PDF documents.").documentation == "Signs PDF documents."
    assert element("b").documentation == ""


# Scenario: named relationship
def test_named_relationship():
    assert relationship("r", "a", "b", name="reads contracts").name == "reads contracts"


# Scenario: directed and undirected associations
def test_directed_and_undirected_associations():
    assert relationship("r1", "a", "b", directed=True).directed is True
    assert relationship("r2", "a", "b").directed is False


def test_access_type_and_influence_strength_are_optional():
    access = relationship("r1", "a", "b", type_="Access")
    influence = relationship("r2", "a", "b", type_="Influence", influence_strength="++")
    assert access.access_type is None
    assert influence.influence_strength == "++"


def test_view_holds_elements_and_relationships():
    model = Model.build(
        elements=[element("a"), element("b")],
        relationships=[relationship("r", "a", "b")],
        views=[View(id="v", name="V", element_ids=frozenset({"a", "b"}), relationship_ids=frozenset({"r"}))],
    )
    assert model.views["v"].element_ids == {"a", "b"}
    assert model.views["v"].relationship_ids == {"r"}


# Scenario: view with an unknown member
def test_view_with_an_unknown_member_is_rejected():
    with pytest.raises(ValueError, match="ghost"):
        Model.build(elements=[element("a")], views=[View(id="v", name="V", element_ids=frozenset({"ghost"}))])


def test_parsed_model_cannot_be_changed():
    model = Model.build(elements=[element("a", properties=Properties.from_pairs([("VC", "Lending")]))])
    with pytest.raises(dataclasses.FrozenInstanceError):
        model.elements["a"].name = "changed"
    with pytest.raises(TypeError):
        model.elements["x"] = element("x")
    with pytest.raises(TypeError):
        model.elements["a"].properties["VC"] = ("changed",)
