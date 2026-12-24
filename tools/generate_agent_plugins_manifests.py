"""Generate the portable Agent Plugins manifests from the Claude ones.

Agent Plugins (https://agent-plugins.org) is a vendor-neutral plugin format: a client
that implements it reads `plugin.json` and `mcp.json` at the plugin root and finds
skills in `skills/`. For every plugin with a Claude manifest this writes:

- plugins/<name>/plugin.json  from .claude-plugin/plugin.json
- plugins/<name>/mcp.json     from .mcp.json, with the servers that the portable
                              format can express

For marketplace plugins, also copy the Claude version into the existing Codex
manifest and Claude marketplace entry. Keep their client-specific fields.

`mise run build` runs it. Edit the Claude files, never the generated ones.
"""

import json
import posixpath
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
SCHEMAS = "https://agent-plugins.org/schemas/1.0.0"
# The portable manifest schema is closed: `$schema`, these fields, and `extensions`.
MANIFEST_FIELDS = (
    "name",
    "version",
    "description",
    "author",
    "homepage",
    "repository",
    "license",
    "keywords",
)
AUTHOR_FIELDS = ("name", "email", "url")
# Claude transport -> portable transport.
TRANSPORTS = {
    "stdio": "stdio",
    "http": "streamable-http",
    "streamable-http": "streamable-http",
    "sse": "sse",
}
CLAUDE_ROOT = "${CLAUDE_PLUGIN_ROOT}/"
# Portable clients expand ${PLUGIN_ROOT} and ${PLUGIN_DATA} and nothing else, and
# only in `args`, `env` values and `cwd`.
OTHER_PLACEHOLDER = re.compile(r"\$\{(?!PLUGIN_ROOT\}|PLUGIN_DATA\})")
NO_EXPANSION = "it needs a ${...} expansion that portable clients do not do"
# The hosts that may use plain http. The specification allows all of 127.0.0.0/8.
LOOPBACK = ("localhost", "127.0.0.1", "::1")


def portable_manifest(claude):
    """The portable `plugin.json` for a Claude plugin manifest."""
    manifest = {key: claude[key] for key in MANIFEST_FIELDS if key in claude}
    author = manifest.get("author")
    if isinstance(author, dict):
        manifest["author"] = {
            key: author[key] for key in AUTHOR_FIELDS if key in author
        }
    return {"$schema": f"{SCHEMAS}/plugin.schema.json", **manifest}


def expanded(value):
    """A value that clients expand, with Claude's plugin variables made portable."""
    text = json.dumps(value)
    text = text.replace("${CLAUDE_PLUGIN_ROOT}", "${PLUGIN_ROOT}")
    text = text.replace("${CLAUDE_PLUGIN_DATA}", "${PLUGIN_DATA}")
    if OTHER_PLACEHOLDER.search(text):
        raise ValueError(NO_EXPANSION)
    return json.loads(text)


def portable_cwd(value):
    cwd = expanded(value)
    if not isinstance(cwd, str) or not re.match(
        r"^(?:\./|\$\{PLUGIN_(?:ROOT|DATA)\}(?:/|\Z))", cwd
    ):
        raise ValueError("its cwd must be rooted at ./, ${PLUGIN_ROOT} or ${PLUGIN_DATA}")
    # Check both path separators. Clients also check containment after resolving symlinks.
    suffix = cwd.partition("/")[2].replace("\\", "/")
    relative = posixpath.normpath("./" + suffix)
    if relative == ".." or relative.startswith("../"):
        raise ValueError("its cwd escapes its configured root")
    return cwd


def portable_stdio(server):
    command = server.get("command")
    if not isinstance(command, str) or not command:
        raise ValueError("it has no command")
    # Clients never expand `command`: a bundled executable is a ./ path instead.
    if command.startswith(CLAUDE_ROOT):
        command = "./" + command.removeprefix(CLAUDE_ROOT)
    if "$" in command:
        raise ValueError(NO_EXPANSION)
    bundled = command.startswith("./") and ".." not in command.split("/")
    if not bundled and re.search(r"[/\\]", command):
        raise ValueError("its command is neither a bare name nor a ./ path")
    env = server.get("env")
    for name in env if isinstance(env, dict) else ():
        if name in ("PLUGIN_ROOT", "PLUGIN_DATA"):
            raise ValueError(f"it sets {name}, which the client sets itself")
        if "${" in name:
            raise ValueError(NO_EXPANSION)
    fields = {"command": command}
    for key in ("args", "env"):
        if key in server:
            fields[key] = expanded(server[key])
    if "cwd" in server:
        fields["cwd"] = portable_cwd(server["cwd"])
    return fields


def portable_remote(server):
    url = server.get("url")
    if not isinstance(url, str):
        raise ValueError("it has no url")
    fields = {key: server[key] for key in ("url", "headers") if key in server}
    if "${" in json.dumps(fields):  # clients expand nothing in `url` and `headers`
        raise ValueError(NO_EXPANSION)
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("its url is not an absolute http or https URL")
    if parts.username is not None or "#" in url:
        raise ValueError("its url has user information or a fragment")
    if parts.scheme == "http" and parts.hostname not in LOOPBACK:
        raise ValueError("its url uses plain http for a host that is not loopback")
    return fields


def portable_server(server):
    """One `.mcp.json` server in the portable format.

    Raises ValueError, with the reason, when the portable format cannot express it.
    """
    if not isinstance(server, dict):
        raise ValueError("it is not an object")
    if server.get("disabled"):
        raise ValueError("it is disabled, and a portable server is always enabled")
    if "url" in server and "type" not in server:
        raise ValueError("it has a url but no type")
    kind = server.get("type", "stdio")
    transport = TRANSPORTS.get(kind) if isinstance(kind, str) else None
    if transport is None:
        raise ValueError(f"its type {kind!r} has no portable equivalent")
    portable = portable_stdio if transport == "stdio" else portable_remote
    return {"type": transport} | portable(server)


def portable_mcp(claude_mcp, plugin):
    """The portable `mcp.json` for a Claude `.mcp.json`, or None with no servers."""
    claude_servers = claude_mcp.get("mcpServers")
    if not isinstance(claude_servers, dict):
        claude_servers = {}
    servers = {}
    for name, server in claude_servers.items():
        try:
            servers[name] = portable_server(server)
        except ValueError as reason:
            print(f"{plugin}: MCP server {name!r} is not in mcp.json: {reason}")
            continue
        dropped = sorted(server.keys() - servers[name].keys() - {"disabled"})
        if dropped:
            print(f"{plugin}: MCP server {name!r} omits fields: {', '.join(dropped)}")
    if not servers:
        return None
    return {"$schema": f"{SCHEMAS}/mcp.schema.json", "mcpServers": servers}


def read_json(path):
    """The JSON object in a file. Exits, naming the file, when there is none."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        sys.exit(f"{path.relative_to(ROOT)}: {error}")
    if not isinstance(data, dict):
        sys.exit(f"{path.relative_to(ROOT)}: expected a JSON object")
    return data


def write_json(path, payload, *, sort_keys=True):
    # Sort generated files but keep the key order of hand-maintained manifests.
    # dprint rejects escaped characters outside the Basic Multilingual Plane.
    text = json.dumps(payload, indent=2, sort_keys=sort_keys, ensure_ascii=False)
    path.write_bytes((text + "\n").encode("utf-8"))


def version_updates(versions):
    """Collect changes to existing manifests without writing partial updates."""
    marketplace_path = ROOT / ".claude-plugin" / "marketplace.json"
    marketplace = read_json(marketplace_path)
    updates = {}
    for entry in marketplace["plugins"]:
        name = entry["name"]
        version = versions.get(name)
        if not isinstance(version, str) or not version:
            sys.exit(f"{name}: missing Claude plugin version")

        if entry.get("version") != version:
            entry["version"] = version
            updates[marketplace_path] = marketplace

        # Claude and Codex have separate catalogs. A plugin may be Claude-only.
        codex_path = ROOT / "plugins" / name / ".codex-plugin" / "plugin.json"
        if codex_path.is_file():
            codex = read_json(codex_path)
            if codex.get("version") != version:
                codex["version"] = version
                updates[codex_path] = codex
    return updates


def main():
    manifests = sorted(ROOT.glob("plugins/*/.claude-plugin/plugin.json"))
    versions = {}
    portable = {}
    for claude_manifest in manifests:
        plugin_dir = claude_manifest.parents[1]
        claude = read_json(claude_manifest)
        versions[plugin_dir.name] = claude.get("version")
        if claude.get("mcpServers", "./.mcp.json") != "./.mcp.json":
            sys.exit(
                f"{claude_manifest.relative_to(ROOT)}: declare MCP servers in "
                ".mcp.json, the file that the portable mcp.json is generated from"
            )
        portable[plugin_dir / "plugin.json"] = portable_manifest(claude)

        claude_mcp = plugin_dir / ".mcp.json"
        mcp = None
        if claude_mcp.is_file():
            mcp = portable_mcp(read_json(claude_mcp), plugin_dir.name)
        portable[plugin_dir / "mcp.json"] = mcp

    # A plugin removed without its generated files would stay a loadable package.
    generated = [*ROOT.glob("plugins/*/plugin.json"), *ROOT.glob("plugins/*/mcp.json")]
    orphans = sorted(
        str(path.relative_to(ROOT))
        for path in generated
        if path.parent / ".claude-plugin" / "plugin.json" not in manifests
    )
    if orphans:
        sys.exit(
            f"{', '.join(orphans)}: delete, there is no Claude manifest to generate from"
        )

    # Finish reading all inputs before writing or removing any files.
    updates = version_updates(versions)
    for path, payload in portable.items():
        if payload is None:
            path.unlink(missing_ok=True)
        else:
            write_json(path, payload)
    for path, payload in updates.items():
        write_json(path, payload, sort_keys=False)
    print(f"Generated Agent Plugins manifests for {len(manifests)} plugins.")


if __name__ == "__main__":
    main()
