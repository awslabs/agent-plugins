"""Tests for the Claude -> Agent Plugins translation in generate_agent_plugins_manifests.

Run: pytest tools/test_generate_agent_plugins_manifests.py
"""

import json

import generate_agent_plugins_manifests as generator
import pytest
from generate_agent_plugins_manifests import (
    SCHEMAS,
    portable_manifest,
    portable_mcp,
    portable_server,
)


def test_manifest_keeps_only_the_portable_fields():
    portable = {
        "name": "demo",
        "version": "1.2.3",
        "description": "A demo.",
        "author": {"name": "AWS", "email": "a@example.com", "url": "https://a.example"},
        "homepage": "https://example.com",
        "repository": "https://example.com/repo",
        "license": "Apache-2.0",
        "keywords": ["aws"],
    }
    claude = portable | {
        "author": portable["author"] | {"team": "x"},
        "mcpServers": "./.mcp.json",
        "hooks": "./hooks/hooks.json",
    }

    assert portable_manifest(claude) == {  # nosec B101
        "$schema": f"{SCHEMAS}/plugin.schema.json",
        **portable,
    }


@pytest.mark.parametrize(
    ("claude", "portable"),
    [
        (  # no type means stdio; Claude-only settings are dropped
            {
                "command": "uvx",
                "args": ["x@latest"],
                "timeout": 120000,
                "disabled": False,
            },
            {"type": "stdio", "command": "uvx", "args": ["x@latest"]},
        ),
        (
            {"type": "http", "url": "https://example.com/mcp", "headers": {"X-A": "b"}},
            {
                "type": "streamable-http",
                "url": "https://example.com/mcp",
                "headers": {"X-A": "b"},
            },
        ),
        (
            {"type": "sse", "url": "https://example.com/sse", "headers": {"X-A": "b"}},
            {"type": "sse", "url": "https://example.com/sse", "headers": {"X-A": "b"}},
        ),
        (  # plain http is for loopback hosts only
            {"type": "http", "url": "http://localhost:8080/mcp"},
            {"type": "streamable-http", "url": "http://localhost:8080/mcp"},
        ),
        (  # Claude's plugin variables become the portable ones; a bundled command is ./
            {
                "command": "${CLAUDE_PLUGIN_ROOT}/bin/server",
                "args": ["--config", "${CLAUDE_PLUGIN_ROOT}/config.json"],
                "env": {"CACHE": "${CLAUDE_PLUGIN_DATA}/cache"},
                "cwd": "${CLAUDE_PLUGIN_ROOT}/server",
            },
            {
                "type": "stdio",
                "command": "./bin/server",
                "args": ["--config", "${PLUGIN_ROOT}/config.json"],
                "env": {"CACHE": "${PLUGIN_DATA}/cache"},
                "cwd": "${PLUGIN_ROOT}/server",
            },
        ),
    ],
)
def test_server_translation(claude, portable):
    assert portable_server(claude) == portable  # nosec B101


@pytest.mark.parametrize(
    ("cwd", "portable"),
    [
        ("./sub/../work", "./sub/../work"),
        ("${CLAUDE_PLUGIN_ROOT}", "${PLUGIN_ROOT}"),
        ("${PLUGIN_DATA}/work", "${PLUGIN_DATA}/work"),
    ],
)
def test_cwd_keeps_contained_paths(cwd, portable):
    assert portable_server({"command": "uvx", "cwd": cwd})["cwd"] == portable  # nosec B101


@pytest.mark.parametrize(
    ("claude", "reason"),
    [
        ("uvx", "not an object"),
        ({"command": "uvx", "disabled": True}, "is disabled"),
        ({"type": "ws", "url": "wss://example.com"}, "no portable equivalent"),
        ({"url": "https://example.com/mcp"}, "a url but no type"),
        ({"args": ["x"]}, "no command"),
        ({"command": "uvx", "env": {"AWS_PROFILE": "${AWS_PROFILE}"}}, "expansion"),
        ({"command": "uvx", "args": ["${HOME}/x"]}, "expansion"),
        ({"command": "${CLAUDE_PLUGIN_DATA}/bin/server"}, "expansion"),
        ({"command": "/usr/local/bin/server"}, "neither a bare name"),
        ({"command": "./../server"}, "neither a bare name"),
        ({"command": "uvx", "cwd": "/opt/server"}, "cwd must be rooted"),
        ({"command": "uvx", "cwd": "work"}, "cwd must be rooted"),
        ({"command": "uvx", "cwd": "${PLUGIN_ROOT}other"}, "cwd must be rooted"),
        ({"command": "uvx", "cwd": "./../work"}, "cwd escapes"),
        ({"command": "uvx", "cwd": "${CLAUDE_PLUGIN_DATA}/..\\work"}, "cwd escapes"),
        ({"command": "uvx", "env": {"PLUGIN_ROOT": "/x"}}, "the client sets itself"),
        (
            {"type": "http", "url": "https://e.com", "headers": {"A": "${T}"}},
            "expansion",
        ),
        ({"type": "http", "url": "https://e.com/${CLAUDE_PLUGIN_ROOT}"}, "expansion"),
        ({"type": "http", "url": "example.com/mcp"}, "not an absolute"),
        ({"type": "http", "url": "http://example.com/mcp"}, "plain http"),
        ({"type": "http", "url": "https://user@example.com/mcp"}, "user information"),
        ({"type": "http", "url": "https://example.com/mcp#x"}, "a fragment"),
    ],
)
def test_server_without_a_portable_form_is_rejected(claude, reason):
    with pytest.raises(ValueError, match=reason):
        portable_server(claude)


def test_mcp_lists_only_portable_servers(capsys):
    claude = {
        "mcpServers": {
            "on": {"command": "uvx"},
            "off": {"command": "uvx", "disabled": True},
        }
    }

    assert portable_mcp(claude, "demo") == {  # nosec B101
        "$schema": f"{SCHEMAS}/mcp.schema.json",
        "mcpServers": {"on": {"type": "stdio", "command": "uvx"}},
    }
    assert "'off' is not in mcp.json" in capsys.readouterr().out  # nosec B101
    assert portable_mcp({"mcpServers": {}}, "demo") is None  # nosec B101


def test_mcp_reports_omitted_field_names_for_each_transport(capsys):
    servers = {
        "local": {"command": "uvx", "disabled": False, "timeout": 42},
        "remote": {
            "type": "http",
            "url": "https://example.com/mcp",
            "oauth": {"scope": "example"},
            "headersHelper": "./headers",
            "env": {"EXAMPLE": "value"},
        },
    }
    portable_mcp({"mcpServers": servers}, "demo")
    assert capsys.readouterr().out.splitlines() == [  # nosec B101
        "demo: MCP server 'local' omits fields: timeout",
        "demo: MCP server 'remote' omits fields: env, headersHelper, oauth",
    ]


def write(root, path, payload):
    file = root / "plugins" / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(payload if isinstance(payload, str) else json.dumps(payload))


def test_main_writes_current_files_and_removes_stale_ones(tmp_path, monkeypatch):
    monkeypatch.setattr(generator, "ROOT", tmp_path)
    write(
        tmp_path,
        "demo/.claude-plugin/plugin.json",
        {"name": "demo", "version": "1.0.0"},
    )
    servers = {"on": {"command": "uvx"}, "off": {"command": "uvx", "disabled": True}}
    write(tmp_path, "demo/.mcp.json", {"mcpServers": servers})
    write(tmp_path, "plain/.claude-plugin/plugin.json", {"name": "plain"})
    write(tmp_path, "plain/mcp.json", "left over from when it had servers")

    generator.main()

    plugins = tmp_path / "plugins"
    assert (plugins / "demo/plugin.json").read_bytes() == (  # nosec B101
        b'{\n  "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",\n'
        b'  "name": "demo",\n  "version": "1.0.0"\n}\n'
    )
    mcp = json.loads((plugins / "demo/mcp.json").read_text())
    assert list(mcp["mcpServers"]) == ["on"]  # nosec B101
    assert (plugins / "plain/plugin.json").is_file()  # nosec B101
    assert not (plugins / "plain/mcp.json").exists()  # nosec B101


@pytest.mark.parametrize(
    ("path", "payload", "message"),
    [
        ("demo/.mcp.json", "{,}", r"plugins/demo/\.mcp\.json: "),
        ("demo/.mcp.json", "[]", "expected a JSON object"),
        ("demo/.claude-plugin/plugin.json", {"mcpServers": {}}, r"in \.mcp\.json"),
        ("gone/plugin.json", {"name": "gone"}, "plugins/gone/plugin.json: delete"),
    ],
)
def test_main_stops_on_input_it_cannot_use(
    tmp_path, monkeypatch, path, payload, message
):
    monkeypatch.setattr(generator, "ROOT", tmp_path)
    write(tmp_path, "demo/.claude-plugin/plugin.json", {"name": "demo"})
    write(tmp_path, path, payload)

    with pytest.raises(SystemExit, match=message):
        generator.main()
