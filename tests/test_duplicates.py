"""Checks for src/archimate_mcp/duplicates.sdd."""

import pytest

from archimate_mcp import queries
from archimate_mcp.duplicates import normalize, probable_duplicates
from archimate_mcp.model import Element, Model


def el(id_, name, type_="ApplicationService"):
    return Element(id=id_, type=type_, name=name)


def groups_of(*elements):
    return [sorted(e.id for e in g.elements) for g in probable_duplicates(Model.build(elements=elements))]


@pytest.mark.parametrize(
    ("name", "normalized"),
    [
        ("EU Sign", "eu sign"),
        ("eu  sign", "eu sign"),
        ("EU-Sign", "eu sign"),
        ("  EU Sign  ", "eu sign"),
        ("ＥＵ Ｓｉｇｎ", "eu sign"),  # full-width letters, folded by NFKC
        ("EU\u200bSign", "eusign"),  # zero-width space is an invisible format character
        ("Société Générale", "societe generale"),
        ("STRASSE", "strasse"),
        ("Straße", "strasse"),  # casefold, not lower()
        ("LSEG SFTP (copy)", "lseg sftp"),
        ("LSEG SFTP (Copy 2)", "lseg sftp"),
        ("LSEG SFTP (copy) (copy)", "lseg sftp"),
        ("LSEG SFTP(copy)", "lseg sftp"),
        ("(copy) of LSEG", "copy of lseg"),  # only a trailing suffix is removed
        ("---", ""),
    ],
)
def test_normalize(name, normalized):
    assert normalize(name) == normalized


# Scenario: probable duplicates of the same type
def test_probable_duplicates_of_the_same_type():
    assert groups_of(el("a", "EU Sign"), el("b", "eu  sign")) == [["a", "b"]]


# Scenario: duplicate created by copy and paste
def test_duplicate_created_by_copy_and_paste():
    assert groups_of(el("a", "LSEG SFTP", "ApplicationInterface"), el("b", "LSEG SFTP (copy)", "ApplicationInterface")) == [
        ["a", "b"]]


# Scenario: copy of a copy
def test_copy_of_a_copy():
    assert groups_of(
        el("a", "LSEG SFTP", "ApplicationInterface"), el("b", "LSEG SFTP (copy) (copy)", "ApplicationInterface")
    ) == [["a", "b"]]


# Scenario: same name on different types
def test_same_name_on_different_types():
    assert groups_of(el("a", "EU Sign", "ApplicationComponent"), el("b", "EU Sign", "ApplicationService")) == []


# Scenario: placeholders are not duplicates
def test_placeholders_are_not_duplicates():
    assert groups_of(
        el("a", "*LSEG API", "ApplicationInterface"), el("b", "*LSEG API (copy)", "ApplicationInterface")
    ) == []


def test_a_placeholder_and_a_real_element_are_not_grouped():
    assert groups_of(el("a", "*Backend"), el("b", "Backend"), el("c", "Backend")) == [["b", "c"]]


# Scenario: unnamed elements are not duplicates
def test_unnamed_elements_are_not_duplicates():
    assert groups_of(el("a", "", "Junction"), el("b", "", "Junction"), el("c", "--", "Junction")) == []


# Scenario: duplicates are reported only on request
def test_duplicates_are_reported_only_on_request(capsys):
    model = Model.build(elements=[el("a", "EU Sign"), el("b", "EU Sign")])
    page = queries.find_elements(model, name="EU Sign")
    assert [i["id"] for i in page["items"]] == ["a", "b"]
    assert set(page) == {"items", "total", "limit", "offset"}
    assert capsys.readouterr() == ("", "")


def test_groups_give_type_and_normalized_name_and_are_ordered():
    groups = probable_duplicates(
        Model.build(
            elements=[
                el("z1", "Zeta", "Node"), el("z2", "zeta", "Node"),
                el("a1", "Alpha", "Node"), el("a2", "ALPHA", "Node"),
                el("a3", "Alpha", "Device"), el("a4", "alpha", "Device"),
            ]
        )
    )
    assert [(g.normalized_name, g.type) for g in groups] == [("alpha", "Device"), ("alpha", "Node"), ("zeta", "Node")]
    assert [e.id for e in groups[1].elements] == ["a2", "a1"]  # ordered by name, then id
