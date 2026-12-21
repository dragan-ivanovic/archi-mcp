"""Checks for src/archimate_mcp/archi_reader.sdd, plus the model.sdd scenarios read from Archi files."""

from pathlib import Path

import pytest

from archimate_mcp.archi_reader import ReaderError, read_model
from archimate_mcp.model import Specialization

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "model.archimate"


def archi(body: str, profiles: str = "", doctype: str = "") -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
{doctype}<archimate:model xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
    xmlns:archimate="http://www.archimatetool.com/archimate" name="test" id="model-1" version="5.0.0">
  {body}
  {profiles}
</archimate:model>
""".encode()


APP = """
<folder name="Application" id="f-app" type="application">
  <element xsi:type="archimate:ApplicationService" name="EU Sign" id="s1" profiles="p-is p-core">
    <documentation>Signs PDF documents.</documentation>
    <property key="VC" value="Lending"/>
    <property key="stereotype" value="virtual"/>
    <property key="stereotype" value="virtual"/>
    <property key="card"/>
  </element>
  <folder name="B&amp;T" id="f-bt">
    <folder name="Imported" id="f-imp">
      <element xsi:type="archimate:ApplicationComponent" name="*Backend Service" id="c1"/>
      <element xsi:type="archimate:DataObject" name="Contract" id="d1"/>
    </folder>
  </folder>
</folder>
<folder name="Relations" id="f-rel" type="relations">
  <element xsi:type="archimate:AccessRelationship" id="r-read" source="c1" target="d1" accessType="1"/>
  <element xsi:type="archimate:AccessRelationship" id="r-none" source="s1" target="d1"/>
  <element xsi:type="archimate:AccessRelationship" id="r-write" source="s1" target="d1" accessType="0"/>
  <element xsi:type="archimate:InfluenceRelationship" id="r-inf" source="s1" target="c1" strength="++"/>
  <element xsi:type="archimate:AssociationRelationship" name="reads contracts" id="r-dir" source="c1" target="d1"
      directed="true"/>
  <element xsi:type="archimate:AssociationRelationship" id="r-on-rel" source="s1" target="r-read"/>
</folder>
<folder name="Views" id="f-views" type="diagrams">
  <folder name="Infra" id="f-infra">
    <element xsi:type="archimate:ArchimateDiagramModel" name="Landscape" id="v1">
      <documentation>Main view.</documentation>
      <child xsi:type="archimate:Group" id="g1" name="Group">
        <child xsi:type="archimate:DiagramObject" id="o-c1" archimateElement="c1">
          <sourceConnection xsi:type="archimate:Connection" id="x1" source="o-c1" target="o-d1"
              archimateRelationship="r-read"/>
        </child>
      </child>
      <child xsi:type="archimate:DiagramObject" id="o-s1" archimateElement="s1">
        <sourceConnection xsi:type="archimate:Connection" id="x2" source="o-s1" target="x1"
            archimateRelationship="r-on-rel"/>
        <child xsi:type="archimate:DiagramObject" id="o-d1" archimateElement="d1"/>
      </child>
      <child xsi:type="archimate:Note" id="n1"/>
    </element>
  </folder>
</folder>
"""

PROFILES = """
<profile name="Integration Service" id="p-is" conceptType="ApplicationService"/>
<profile name="Core" id="p-core" conceptType="ApplicationService"/>
<profile name="Hosting" id="p-host" conceptType="ServingRelationship"/>
"""


@pytest.fixture(scope="module")
def model():
    return read_model(archi(APP, PROFILES))


# Scenario: more than one specialization
def test_more_than_one_specialization(capsys):
    m = read_model(archi(APP, PROFILES))
    assert m.elements["s1"].specialization == Specialization("Integration Service", "ApplicationService")
    err = capsys.readouterr().err
    assert "s1" in err and "profile" in err


def test_unused_profiles_are_kept(model):
    assert Specialization("Hosting", "ServingRelationship") in model.specializations


# Scenario: access relationship without an access type
def test_access_relationship_without_an_access_type(model):
    assert model.relationships["r-none"].access_type is None


def test_access_types_given_in_the_file(model):
    assert model.relationships["r-read"].access_type == "read"
    assert model.relationships["r-write"].access_type == "write"


def test_influence_strength_only_when_given(model):
    assert model.relationships["r-inf"].influence_strength == "++"
    assert model.relationships["r-read"].influence_strength is None


# Scenario: relationship drawn on a relationship
def test_relationship_drawn_on_a_relationship(model):
    assert {"r-on-rel", "r-read"} <= model.views["v1"].relationship_ids


# Scenario: element nested in a group
def test_element_nested_in_a_group(model):
    view = model.views["v1"]
    assert view.element_ids == {"c1", "s1", "d1"}
    assert "g1" not in view.element_ids and "n1" not in view.element_ids


# model.sdd scenarios, read from an Archi file
def test_container_and_location(model):
    assert model.elements["c1"].container == "Application"
    assert model.elements["c1"].location == ("B&T", "Imported")
    assert model.elements["s1"].location == ()


def test_view_in_a_sub_folder(model):
    assert model.views["v1"].container == "Views"
    assert model.views["v1"].location == ("Infra",)
    assert model.views["v1"].name == "Landscape"
    assert model.views["v1"].documentation == "Main view."


def test_properties_documentation_and_placeholder(model):
    s1 = model.elements["s1"]
    assert s1.documentation == "Signs PDF documents."
    assert s1.properties["VC"] == ("Lending",)
    assert s1.properties["stereotype"] == ("virtual", "virtual")
    assert s1.properties["card"] == ("",)
    assert model.elements["c1"].placeholder is True
    assert model.elements["c1"].name == "*Backend Service"


def test_named_and_directed_relationships(model):
    assert model.relationships["r-dir"].name == "reads contracts"
    assert model.relationships["r-dir"].directed is True
    assert model.relationships["r-on-rel"].directed is False
    assert model.kind_of(model.relationships["r-on-rel"].target) == "relationship"


def test_types_drop_the_archimate_prefix(model):
    assert model.elements["s1"].type == "ApplicationService"
    assert model.relationships["r-read"].type == "AccessRelationship"


# Scenario: external entity in a model file
def test_external_entity_in_a_model_file(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP SECRET")
    doctype = f'<!DOCTYPE m [ <!ENTITY x SYSTEM "file://{secret}"> ]>\n'
    body = '<folder name="Application" id="f" type="application">' \
           '<element xsi:type="archimate:ApplicationService" name="&x;" id="e"/></folder>'
    with pytest.raises(ReaderError) as info:
        read_model(archi(body, doctype=doctype))
    assert "TOP SECRET" not in str(info.value)


# Scenario: expanding entities in a model file
def test_expanding_entities_in_a_model_file():
    doctype = (
        '<!DOCTYPE m [ <!ENTITY a "aaaaaaaaaa"> <!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">'
        ' <!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;"> <!ENTITY d "&c;&c;&c;&c;&c;&c;&c;&c;&c;&c;"> ]>\n'
    )
    body = '<folder name="Application" id="f" type="application">' \
           '<element xsi:type="archimate:ApplicationService" name="&d;" id="e"/></folder>'
    with pytest.raises(ReaderError):
        read_model(archi(body, doctype=doctype))
    # A rejected file leaves the reader usable for other models.
    assert "s1" in read_model(archi(APP, PROFILES)).elements


# Scenario: sketch and canvas views
def test_sketch_and_canvas_views_are_not_represented():
    body = """<folder name="Views" id="f" type="diagrams">
      <element xsi:type="archimate:SketchModel" name="Sketch" id="sk"/>
      <element xmlns:canvas="http://www.archimatetool.com/archimate/canvas" xsi:type="canvas:CanvasModel"
          name="Canvas" id="cv"/>
    </folder>"""
    m = read_model(archi(body))
    assert not m.views and not m.elements


def test_malformed_file_is_rejected():
    with pytest.raises(ReaderError):
        read_model(b"<archimate:model")


# Scenario: undefined profile
def test_unknown_profile_is_rejected():
    body = '<folder name="Application" id="f" type="application">' \
           '<element xsi:type="archimate:ApplicationService" name="S" id="e" profiles="nope"/></folder>'
    with pytest.raises(ReaderError, match="nope"):
        read_model(archi(body))


@pytest.mark.skipif(not SAMPLE.exists(), reason="the sample model is local only")
def test_sample_model_reads_completely():
    data = SAMPLE.read_bytes()
    m = read_model(data)
    text = data.decode()
    relationships = text.count('Relationship" ')
    views = text.count('xsi:type="archimate:ArchimateDiagramModel"')
    assert len(m.relationships) == relationships
    assert len(m.views) == views
    assert len(m.elements) == text.count("<element ") - relationships - views
    assert len(m.specializations) == text.count("<profile ")
