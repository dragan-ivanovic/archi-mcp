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
    "list_specializations", "view_contents", "views_containing",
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


def server_for(*dirs):
    policy = PathPolicy.from_allowed_dirs([str(d) for d in dirs], log=io.StringIO())
    return build_server(ModelStore(policy), max_chain_length=5)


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
    command = f'"{sys.executable}" -m archimate_mcp.server --allowed-dir "{models}" 2>"{stderr_log}" | tee "{captured}"'
    params = StdioServerParameters(command="/bin/sh", args=["-c", command])
    async with Client(params) as client:
        result = await client.call_tool("get_element", {"model": str(models / "m.archimate"), "id": "s1"})
    assert not result.is_error
    assert "only the first" in stderr_log.read_text()
    lines = [line for line in captured.read_text().splitlines() if line.strip()]
    assert lines, "the server wrote nothing to stdout"
    for line in lines:
        assert json.loads(line)["jsonrpc"] == "2.0"
