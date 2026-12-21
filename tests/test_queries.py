"""Checks for src/archimate_mcp/queries.sdd."""

import pytest

from archimate_mcp import queries as q
from archimate_mcp.model import Element, Model, Properties, Relationship, Specialization, View

CORE_SERVICE = Specialization("Core", "ApplicationService")
CORE_COMPONENT = Specialization("Core", "ApplicationComponent")
HOSTING = Specialization("Hosting", "ServingRelationship")


def el(id_, name, type_="ApplicationService", **kw):
    return Element(id=id_, type=type_, name=name, **kw)


def rel(id_, type_, source, target, **kw):
    return Relationship(id=id_, type=type_, source=source, target=target, **kw)


def props(*pairs):
    return Properties.from_pairs(pairs)


@pytest.fixture
def model():
    return Model.build(
        elements=[
            el("s1", "EU Sign Gateway", specialization=CORE_SERVICE, container="Application", location=("B&T",),
               documentation="Signs PDFs.", properties=props(("VC", "Lending"), ("to-be-native", ""))),
            el("c1", "EU Sign Core", "ApplicationComponent", specialization=CORE_COMPONENT, container="Application",
               location=("B&T", "Imported"), properties=props(("VC", "Lending"))),
            el("d1", "Contract", "DataObject", container="Application", location=("Other",),
               properties=props(("VC", "ITBase"))),
            el("p1", "*Backend Service", container="Business"),
            el("p2", "Backend Service", container="Business"),
        ],
        relationships=[
            rel("r-serv", "ServingRelationship", "s1", "c1", specialization=HOSTING),
            rel("r-flow", "FlowRelationship", "d1", "s1", name="Batch"),
            rel("r-acc", "AccessRelationship", "c1", "d1", access_type="read"),
            rel("r-assoc", "AssociationRelationship", "p1", "r-serv", directed=True),
        ],
        views=[
            View(id="v1", name="Signing landscape", container="Views", location=("Infra",),
                 element_ids=frozenset({"s1", "d1"}), relationship_ids=frozenset({"r-flow"})),
            View(id="v2", name="Network overview", container="Views", element_ids=frozenset({"s1"})),
        ],
        specializations=[CORE_SERVICE, CORE_COMPONENT, HOSTING, Specialization("Unused", "Node")],
    )


def ids(page):
    return [item["id"] for item in page["items"]]


# --- full records and summaries


def test_full_element_record(model):
    assert q.get_element(model, "s1") == {
        "id": "s1",
        "type": "ApplicationService",
        "name": "EU Sign Gateway",
        "documentation": "Signs PDFs.",
        "specialization": "Core",
        "placeholder": False,
        "container": "Application",
        "location": ["B&T"],
        "properties": {"VC": ["Lending"], "to-be-native": [""]},
    }


def test_full_relationship_record_gives_both_ends(model):
    record = q.get_relationship(model, "r-assoc")
    assert record["source"] == {"id": "p1", "kind": "element", "name": "*Backend Service", "type": "ApplicationService"}
    assert record["target"] == {"id": "r-serv", "kind": "relationship", "name": "", "type": "ServingRelationship"}
    assert record["directed"] is True
    assert "access_type" not in record


def test_access_record_keeps_a_missing_access_type_as_none():
    m = Model.build(elements=[el("a", "A"), el("b", "B")], relationships=[rel("r", "AccessRelationship", "a", "b")])
    assert q.get_relationship(m, "r")["access_type"] is None


def test_full_view_record(model):
    assert q.get_view(model, "v1") == {
        "id": "v1", "name": "Signing landscape", "documentation": "", "container": "Views", "location": ["Infra"],
    }


# Scenario: search results are summaries
def test_search_results_are_summaries(model):
    page = q.find_elements(model, types=["ApplicationService"], name="gateway")
    assert page["items"] == [{"id": "s1", "name": "EU Sign Gateway", "type": "ApplicationService",
                              "specialization": "Core"}]
    rel_page = q.find_relationships(model, types=["ServingRelationship"])
    assert rel_page["items"] == [{"id": "r-serv", "name": "", "type": "ServingRelationship",
                                  "specialization": "Hosting", "source": "s1", "target": "c1"}]


# Scenario: unknown id
@pytest.mark.parametrize("call", [q.get_element, q.get_relationship, q.get_view])
def test_unknown_id(model, call):
    with pytest.raises(q.QueryError, match="id-missing"):
        call(model, "id-missing")


def test_get_element_rejects_the_id_of_a_relationship(model):
    with pytest.raises(q.QueryError, match="r-serv"):
        q.get_element(model, "r-serv")


# --- filters


# Scenario: name filter matches part of a name
def test_name_filter_matches_part_of_a_name(model):
    assert ids(q.find_elements(model, name="sign")) == ["c1", "s1"]


# Scenario: type filter with several types
def test_type_filter_with_several_types(model):
    assert ids(q.find_elements(model, types=["ApplicationService", "ApplicationComponent"])) == [
        "p1", "p2", "c1", "s1"]
    assert "d1" not in ids(q.find_elements(model, types=["ApplicationService", "ApplicationComponent"]))


# Scenario: unknown type name
def test_unknown_type_name(model):
    with pytest.raises(q.QueryError) as info:
        q.find_elements(model, types=["Application Service"])
    message = str(info.value)
    assert "Application Service" in message
    assert "ApplicationService" in message and "FlowRelationship" in message


# Scenario: specialization filter on any type
def test_specialization_filter_on_any_type(model):
    assert ids(q.find_elements(model, specialization="Core")) == ["c1", "s1"]
    assert ids(q.find_elements(model, specialization="Core", types=["ApplicationService"])) == ["s1"]


# Scenario: container filter
def test_container_filter(model):
    assert ids(q.find_elements(model, container="Business")) == ["p1", "p2"]


# Scenario: location filter matches a sub-folder and below
def test_location_filter_matches_a_sub_folder_and_below(model):
    assert ids(q.find_elements(model, location=["B&T"])) == ["c1", "s1"]
    assert ids(q.find_elements(model, location=["B&T", "Imported"])) == ["c1"]


# Scenario: placeholder filter
def test_placeholder_filter(model):
    assert ids(q.find_elements(model, placeholder=True)) == ["p1"]
    assert "p1" not in ids(q.find_elements(model, placeholder=False))


# Scenario: filter by property key and value
def test_filter_by_property_key_and_value(model):
    assert ids(q.find_elements(model, property_key="VC", property_value="Lending")) == ["c1", "s1"]


# Scenario: filter by property key only
def test_filter_by_property_key_only(model):
    assert ids(q.find_elements(model, property_key="to-be-native")) == ["s1"]


# Scenario: property values are compared with case
def test_property_values_are_compared_with_case(model):
    assert ids(q.find_elements(model, property_key="VC", property_value="lending")) == []
    assert ids(q.find_elements(model, property_key="vc")) == []


# Scenario: filters combine
def test_filters_combine(model):
    page = q.find_elements(model, types=["ApplicationService"], property_key="VC", property_value="Lending")
    assert ids(page) == ["s1"]


# Scenario: relationships by source and by connected element
def test_relationships_by_source_and_by_connected_element(model):
    assert ids(q.find_relationships(model, source="s1")) == ["r-serv"]
    assert ids(q.find_relationships(model, target="s1")) == ["r-flow"]
    assert sorted(ids(q.find_relationships(model, connected_to="s1"))) == ["r-flow", "r-serv"]


# Scenario: views by name
def test_views_by_name(model):
    assert ids(q.find_views(model, name="landscape")) == ["v1"]
    assert ids(q.find_views(model, location=["Infra"])) == ["v1"]


# --- paging and order


@pytest.fixture
def many():
    return Model.build(elements=[el(f"id-{i:03}", f"Service {i:03}") for i in range(150)])


# Scenario: default limit
def test_default_limit(many):
    page = q.find_elements(many, types=["ApplicationService"])
    assert len(page["items"]) == 100
    assert page["total"] == 150
    assert (page["limit"], page["offset"]) == (100, 0)


# Scenario: next page
def test_next_page(many):
    first = ids(q.find_elements(many))
    second = ids(q.find_elements(many, offset=100))
    assert len(second) == 50
    assert not set(first) & set(second)


# Scenario: limit above the maximum
@pytest.mark.parametrize(("limit", "offset"), [(1001, 0), (0, 0), (10, -1)])
def test_limit_and_offset_bounds(many, limit, offset):
    with pytest.raises(q.QueryError):
        q.find_elements(many, limit=limit, offset=offset)


def test_order_is_by_name_then_id():
    m = Model.build(elements=[el("b", "Same"), el("a", "Same"), el("c", "Alpha")])
    assert ids(q.find_elements(m)) == ["c", "a", "b"]


# --- specializations and views


# Scenario: unused specialization
# Scenario: same specialization name on two types
def test_list_specializations(model):
    assert q.list_specializations(model)["items"] == [
        {"name": "Core", "type": "ApplicationComponent", "count": 1},
        {"name": "Core", "type": "ApplicationService", "count": 1},
        {"name": "Hosting", "type": "ServingRelationship", "count": 1},
        {"name": "Unused", "type": "Node", "count": 0},
    ]
    assert q.list_specializations(model, types=["Node"])["items"] == [{"name": "Unused", "type": "Node", "count": 0}]


# Scenario: view contents as one list
def test_view_contents_as_one_list(model):
    page = q.view_contents(model, "v1")
    assert [i["name"] for i in page["items"]] == ["Batch", "Contract", "EU Sign Gateway"]
    assert page["items"][0]["source"] == "d1"


# Scenario: element in several views
def test_element_in_several_views(model):
    assert ids(q.views_containing(model, "s1")) == ["v2", "v1"]
    assert ids(q.views_containing(model, "r-flow")) == ["v1"]


def test_views_containing_an_unknown_id(model):
    with pytest.raises(q.QueryError, match="nope"):
        q.views_containing(model, "nope")


# Scenario: derived relationships are not listed with modeled ones
def test_derived_relationships_are_not_listed_with_modeled_ones():
    m = Model.build(
        elements=[el("a", "A"), el("b", "B"), el("c", "C")],
        relationships=[rel("ab", "CompositionRelationship", "a", "b"), rel("bc", "CompositionRelationship", "b", "c")],
    )
    page = q.find_relationships(m)
    assert sorted(ids(page)) == ["ab", "bc"]
    assert page["total"] == 2
