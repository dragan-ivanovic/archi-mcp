"""Checks for src/archimate_mcp/server.sdd: in-process through the MCP client, and as a real process over stdio."""

import io
import json
import subprocess
import sys

import pytest
from mcp import Client, StdioServerParameters

from archimate_mcp.model_store import ModelStore
from archimate_mcp.path_policy import PathPolicy
from archimate_mcp.server import build_server

TOOLS = {
    "get_element", "get_relationship", "get_view", "find_elements", "find_relationships", "find_views",
    "list_specializations", "view_contents", "views_containing", "probable_duplicates", "relationships_between",
    "relationships_of", "derive_from_relationship", "describe_sql_schema", "query_sql", "plateau_members",
}

MODEL = b"""<?xml version="1.0" encoding="UTF-8"?>
<archimate:model xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
    xmlns:archimate="http://www.archimatetool.com/archimate" name="test" id="m">
  <folder name="Application" id="f" type="application">
    <element xsi:type="archimate:ApplicationService" name="EU Sign" id="s1" profiles="p1 p2"/>
  </folder>
  <profile name="Integration Service" id="p1" conceptType="ApplicationService"/>
  <profile name="Core" id="p2" conceptType="ApplicationService"/>
</archimate:model>
"""


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def models(tmp_path):
    d = tmp_path / "models"
    d.mkdir()
    (d / "m.archimate").write_bytes(MODEL)
    return d


def server_for(*dirs, max_chain_length=5):
    policy = PathPolicy.from_allowed_dirs([str(d) for d in dirs], log=io.StringIO())
    return build_server(ModelStore(policy), max_chain_length=max_chain_length)


def text(result):
    return " ".join(c.text for c in result.content if getattr(c, "text", None))


def run_server(*args, cwd=None):
    return subprocess.run(
        [sys.executable, "-m", "archimate_mcp.server", *args],
        input=b"", capture_output=True, cwd=cwd, timeout=30,
    )


# Scenario: tools are read-only
@pytest.mark.anyio
async def test_tools_are_read_only(models):
    async with Client(server_for(models)) as client:
        tools = (await client.list_tools()).tools
    assert {t.name for t in tools} == TOOLS
    for tool in tools:
        assert tool.annotations.read_only_hint is True, tool.name
        assert tool.annotations.destructive_hint is False, tool.name
        assert "model" in tool.input_schema["required"], tool.name


@pytest.mark.anyio
async def test_a_tool_answers_through_mcp(models):
    async with Client(server_for(models)) as client:
        result = await client.call_tool("get_element", {"model": str(models / "m.archimate"), "id": "s1"})
    assert not result.is_error
    assert result.structured_content["name"] == "EU Sign"
    assert result.structured_content["specialization"] == "Integration Service"


@pytest.mark.anyio
async def test_find_elements_through_mcp(models):
    async with Client(server_for(models)) as client:
        result = await client.call_tool(
            "find_elements", {"model": str(models / "m.archimate"), "name": "sign", "types": ["ApplicationService"]}
        )
    assert result.structured_content["total"] == 1


# A rejected request is answered with a tool error that states the reason.
@pytest.mark.anyio
@pytest.mark.parametrize(
    ("tool", "arguments", "reason"),
    [
        ("get_element", {"id": "nope"}, "nope"),
        ("find_elements", {"types": ["Application Service"]}, "unknown ArchiMate 3.2 type"),
        ("find_elements", {"limit": 1001}, "limit"),
    ],
)
async def test_rejections_are_tool_errors_with_a_reason(models, tool, arguments, reason):
    async with Client(server_for(models)) as client:
        result = await client.call_tool(tool, {"model": str(models / "m.archimate"), **arguments})
    assert result.is_error
    assert reason in text(result)


@pytest.mark.anyio
async def test_path_rejection_is_a_tool_error(models, tmp_path):
    async with Client(server_for(models)) as client:
        result = await client.call_tool("find_elements", {"model": str(tmp_path / "outside.archimate")})
    assert result.is_error
    assert "outside every allowed directory" in text(result)


# Scenario: request without a model
@pytest.mark.anyio
async def test_request_without_a_model(models):
    async with Client(server_for(models)) as client:
        first = await client.call_tool("find_elements", {"model": str(models / "m.archimate")})
        second = await client.call_tool("find_elements", {})
    assert not first.is_error
    assert second.is_error


# Scenario: several allowed directories
@pytest.mark.anyio
async def test_several_allowed_directories(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    (a / "m.archimate").write_bytes(MODEL)
    (b / "m.archimate").write_bytes(MODEL)
    async with Client(server_for(a, b)) as client:
        for d in (a, b):
            result = await client.call_tool("find_elements", {"model": str(d / "m.archimate")})
            assert not result.is_error


# Scenario: no allowed directory
def test_no_allowed_directory():
    done = run_server()
    assert done.returncode != 0
    assert b"--allowed-dir" in done.stderr


# Scenario: allowed directory that cannot be resolved
def test_allowed_directory_that_cannot_be_resolved(tmp_path):
    done = run_server("--allowed-dir", str(tmp_path / "missing"))
    assert done.returncode != 0
    assert b"missing" in done.stderr


# Scenario: invalid SQL timeout
@pytest.mark.parametrize("value", ["0", "-1", "inf", "nan", "soon"])
def test_invalid_sql_timeout(models, value):
    done = run_server("--allowed-dir", str(models), "--sql-timeout", value)
    assert done.returncode != 0
    assert b"--sql-timeout" in done.stderr



def test_valid_sql_timeout_is_accepted(models):
    done = run_server("--allowed-dir", str(models), "--sql-timeout", "2.5")
    assert done.returncode == 0, done.stderr


# Scenario: SQL timeout from the command line
@pytest.mark.anyio
async def test_sql_timeout_from_the_command_line(analysis):
    import time

    policy = PathPolicy.from_allowed_dirs([str(analysis)], log=io.StringIO())
    server = build_server(ModelStore(policy), sql_timeout=0.3)
    model = str(analysis / "a.archimate")
    endless = "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT count(*) FROM c"
    async with Client(server) as client:
        started = time.monotonic()
        result = await client.call_tool("query_sql", {"model": model, "sql": endless})
        elapsed = time.monotonic() - started
        schema = (await client.call_tool("describe_sql_schema", {"model": model})).structured_content
    assert result.is_error and "0.3 seconds" in text(result)
    assert elapsed < 3
    assert any("0.3 seconds" in note for note in schema["notes"])


def test_sql_timeout_defaults_to_five_seconds():
    from archimate_mcp import server as server_module

    assert server_module.DEFAULT_SQL_TIMEOUT == 5


# Scenario: invalid server limit
@pytest.mark.parametrize("value", ["0", "-3", "five"])
def test_invalid_server_limit(models, value):
    done = run_server("--allowed-dir", str(models), "--max-chain-length", value)
    assert done.returncode != 0
    assert b"--max-chain-length" in done.stderr


# Scenario: relative allowed directory
def test_relative_allowed_directory(models):
    done = run_server("--allowed-dir", "models", cwd=models.parent)
    assert str(models.resolve()).encode() in done.stderr
    assert done.stdout == b""


# Scenario: stdout carries only MCP messages
@pytest.mark.anyio
async def test_stdout_carries_only_mcp_messages(models, tmp_path):
    captured = tmp_path / "stdout.jsonl"
    stderr_log = tmp_path / "stderr.log"
    tee = tmp_path / "tee.py"  # runs the server and copies its stdout to a file, on any operating system
    tee.write_text(
        "import subprocess, sys\n"
        "with open(sys.argv[1], 'wb') as copy, open(sys.argv[2], 'wb') as err:\n"
        "    server = subprocess.Popen(sys.argv[3:], stdout=subprocess.PIPE, stderr=err)\n"
        "    for chunk in iter(lambda: server.stdout.read1(65536), b''):\n"
        "        copy.write(chunk); copy.flush(); sys.stdout.buffer.write(chunk); sys.stdout.buffer.flush()\n"
        "    server.wait()\n"
    )
    server = [sys.executable, "-m", "archimate_mcp.server", "--allowed-dir", str(models)]
    params = StdioServerParameters(command=sys.executable, args=[str(tee), str(captured), str(stderr_log), *server])
    async with Client(params) as client:
        result = await client.call_tool("get_element", {"model": str(models / "m.archimate"), "id": "s1"})
    assert not result.is_error
    assert "only the first" in stderr_log.read_text()
    lines = [line for line in captured.read_text().splitlines() if line.strip()]
    assert lines, "the server wrote nothing to stdout"
    for line in lines:
        assert json.loads(line)["jsonrpc"] == "2.0"


# --- analysis tools

ANALYSIS = b"""<?xml version="1.0" encoding="UTF-8"?>
<archimate:model xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
    xmlns:archimate="http://www.archimatetool.com/archimate" name="analysis" id="m">
  <folder name="Application" id="f-app" type="application">
    <element xsi:type="archimate:ApplicationComponent" name="X" id="X"/>
    <element xsi:type="archimate:ApplicationComponent" name="C" id="C"/>
    <element xsi:type="archimate:ApplicationComponent" name="D" id="D"/>
    <element xsi:type="archimate:ApplicationService" name="Z" id="Z"/>
    <element xsi:type="archimate:ApplicationService" name="W" id="W"/>
    <element xsi:type="archimate:ApplicationService" name="EU Sign" id="S1"/>
    <element xsi:type="archimate:ApplicationService" name="eu  sign" id="S2"/>
  </folder>
  <folder name="Technology" id="f-tech" type="technology">
    <element xsi:type="archimate:Node" name="N1" id="N1"/>
    <element xsi:type="archimate:Node" name="N2" id="N2"/>
    <element xsi:type="archimate:Node" name="N3" id="N3"/>
    <element xsi:type="archimate:Node" name="N4" id="N4"/>
    <element xsi:type="archimate:Node" name="N5" id="N5"/>
  </folder>
  <folder name="Implementation &amp; Migration" id="f-im" type="implementation_migration">
    <element xsi:type="archimate:Plateau" name="Target" id="PL"/>
  </folder>
  <folder name="Relations" id="f-rel" type="relations">
    <element xsi:type="archimate:AggregationRelationship" id="PLW" source="PL" target="W"/>
    <element xsi:type="archimate:CompositionRelationship" id="XC" source="X" target="C"/>
    <element xsi:type="archimate:CompositionRelationship" id="CD" source="C" target="D"/>
    <element xsi:type="archimate:ServingRelationship" id="CZ" source="C" target="Z"/>
    <element xsi:type="archimate:ServingRelationship" id="XW" source="X" target="W"/>
    <element xsi:type="archimate:CompositionRelationship" id="N12" source="N1" target="N2"/>
    <element xsi:type="archimate:CompositionRelationship" id="N23" source="N2" target="N3"/>
    <element xsi:type="archimate:CompositionRelationship" id="N34" source="N3" target="N4"/>
    <element xsi:type="archimate:CompositionRelationship" id="N45" source="N4" target="N5"/>
  </folder>
</archimate:model>
"""


@pytest.fixture
def analysis(tmp_path):
    d = tmp_path / "analysis"
    d.mkdir()
    (d / "a.archimate").write_bytes(ANALYSIS)
    return d


async def call(server, tool, **arguments):
    async with Client(server) as client:
        return await client.call_tool(tool, arguments)


@pytest.mark.anyio
async def test_relationships_of_through_mcp(analysis):
    result = await call(
        server_for(analysis), "relationships_of", model=str(analysis / "a.archimate"), id="X",
        types=["CompositionRelationship", "ServingRelationship"],
    )
    items = result.structured_content["items"]
    assert [(i["derived"], i.get("id"), i["type"]) for i in items] == [
        (False, "XC", "CompositionRelationship"), (False, "XW", "ServingRelationship"),
        (True, None, "CompositionRelationship"), (True, None, "ServingRelationship"),
    ]
    served = items[3]
    assert served["source"]["id"] == "X" and served["target"] == {
        "id": "Z", "kind": "element", "name": "Z", "type": "ApplicationService"}
    assert served["chain"] == ["XC", "CZ"]
    assert served["specialization"] is None


@pytest.mark.anyio
async def test_relationships_between_and_derive_from_relationship_through_mcp(analysis):
    server = server_for(analysis)
    model = str(analysis / "a.archimate")
    between = (await call(server, "relationships_between", model=model, id_a="D", id_b="X")).structured_content
    assert [(i["source"]["id"], i["target"]["id"], i["chain"]) for i in between["items"]] == [("X", "D", ["XC", "CD"])]
    derived = (await call(server, "derive_from_relationship", model=model, id="CD")).structured_content
    assert [i["chain"] for i in derived["items"]] == [["XC", "CD"]]


@pytest.mark.anyio
async def test_probable_duplicates_through_mcp(analysis):
    result = await call(server_for(analysis), "probable_duplicates", model=str(analysis / "a.archimate"))
    (group,) = result.structured_content["items"]
    assert group["type"] == "ApplicationService" and group["normalized_name"] == "eu sign"
    assert [e["id"] for e in group["elements"]] == ["S1", "S2"]


@pytest.mark.anyio
async def test_plateau_members_through_mcp(analysis):
    server = server_for(analysis)
    model = str(analysis / "a.archimate")
    default = (await call(server, "plateau_members", model=model, id="PL")).structured_content
    assert [(i["id"], i["membership"]) for i in default["items"]] == [("W", "explicit")]
    either = (await call(server, "plateau_members", model=model, id="PL", implicit="either")).structured_content
    assert [(i["id"], i["matched_end"]) for i in either["items"]] == [("XW", "target"), ("W", None)]
    for arguments in ({"id": "X"}, {"id": "PL", "implicit": "on"}):
        assert (await call(server, "plateau_members", model=model, **arguments)).is_error


# Scenario: maximum chain length above the server limit
@pytest.mark.anyio
async def test_maximum_chain_length_above_the_server_limit(analysis):
    result = await call(
        server_for(analysis, max_chain_length=4), "relationships_between", model=str(analysis / "a.archimate"),
        id_a="N1", id_b="N2", max_chain_length=5,
    )
    assert result.is_error
    assert "max_chain_length" in text(result)


# Scenario: default maximum chain length
@pytest.mark.anyio
async def test_default_maximum_chain_length(analysis):
    server = server_for(analysis, max_chain_length=3)
    model = str(analysis / "a.archimate")
    to_n4 = (await call(server, "relationships_between", model=model, id_a="N1", id_b="N4")).structured_content
    to_n5 = (await call(server, "relationships_between", model=model, id_a="N1", id_b="N5")).structured_content
    assert [i["chain"] for i in to_n4["items"]] == [["N12", "N23", "N34"]]
    assert to_n5["items"] == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("tool", "arguments", "reason"),
    [
        ("relationships_of", {"id": "X", "types": ["Serving"]}, "unknown ArchiMate 3.2 type"),
        ("relationships_of", {"id": "XC"}, "no element"),
        ("relationships_between", {"id_a": "X", "id_b": "nope"}, "nope"),
        ("derive_from_relationship", {"id": "nope"}, "nope"),
        ("relationships_of", {"id": "X", "max_chain_length": 0}, "max_chain_length"),
    ],
)
async def test_analysis_rejections(analysis, tool, arguments, reason):
    result = await call(server_for(analysis), tool, model=str(analysis / "a.archimate"), **arguments)
    assert result.is_error
    assert reason in text(result)


# Root spec scenario: model files stay unchanged
@pytest.mark.anyio
async def test_model_files_stay_unchanged(analysis):
    path = analysis / "a.archimate"
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    model = str(path)
    calls = {
        "get_element": {"id": "X"}, "get_relationship": {"id": "XC"}, "get_view": {"id": "nope"},
        "find_elements": {}, "find_relationships": {}, "find_views": {}, "list_specializations": {},
        "view_contents": {"id": "nope"}, "views_containing": {"id": "X"}, "probable_duplicates": {},
        "relationships_between": {"id_a": "X", "id_b": "D"}, "relationships_of": {"id": "X"},
        "derive_from_relationship": {"id": "XC"}, "describe_sql_schema": {},
        "query_sql": {"sql": "SELECT count(*) FROM elements"}, "plateau_members": {"id": "PL", "implicit": "either"},
    }
    assert set(calls) == TOOLS
    async with Client(server_for(analysis)) as client:
        for tool, arguments in calls.items():
            await client.call_tool(tool, {"model": model, **arguments})
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


# --- SQL tools


@pytest.mark.anyio
async def test_query_sql_through_mcp(analysis):
    result = await call(
        server_for(analysis), "query_sql", model=str(analysis / "a.archimate"),
        sql="SELECT type, count(*) AS n FROM elements GROUP BY type ORDER BY type", limit=2,
    )
    assert not result.is_error
    page = result.structured_content
    assert page["columns"] == ["type", "n"]
    assert page["items"] == [["ApplicationComponent", 3], ["ApplicationService", 4]]
    assert (page["total"], page["limit"], page["offset"]) == (4, 2, 0)


@pytest.mark.anyio
async def test_describe_sql_schema_through_mcp(analysis):
    result = await call(server_for(analysis), "describe_sql_schema", model=str(analysis / "a.archimate"))
    tables = {t["name"] for t in result.structured_content["tables"]}
    assert tables == {"elements", "relationships", "views", "view_members", "specializations", "properties",
                      "derived_relationships", "implicit_plateau_members", "concepts"}


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("sql", "reason"),
    [("DELETE FROM elements", "not authorized"), ("SELECT nme FROM elements", "nme"),
     ("SELECT 1; SELECT 2", "one statement")],
)
async def test_query_sql_rejections(analysis, sql, reason):
    result = await call(server_for(analysis), "query_sql", model=str(analysis / "a.archimate"), sql=sql)
    assert result.is_error
    assert reason in text(result)


@pytest.mark.anyio
async def test_query_sql_rejects_a_model_outside_the_allowed_directories(analysis, tmp_path):
    other = tmp_path / "other.archimate"
    other.write_bytes(ANALYSIS)
    result = await call(server_for(analysis), "query_sql", model=str(other), sql="SELECT 1")
    assert result.is_error


@pytest.mark.anyio
async def test_derived_relationships_in_sql_use_the_server_limit(analysis):
    server = server_for(analysis, max_chain_length=3)
    reach = "SELECT target_id FROM derived_relationships WHERE source_id = 'N1' AND type = 'CompositionRelationship' " \
            "ORDER BY target_id"
    result = await call(server, "query_sql", model=str(analysis / "a.archimate"), sql=reach)
    assert result.structured_content["items"] == [["N3"], ["N4"]]
