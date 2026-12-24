"""Fail when a change touches a plugin without raising its version.

Clients cache an installed plugin under its version, so a change released under an
unchanged version never reaches the users who already have that plugin.

Usage: validate-version-bump.py [BASE]

BASE is the revision the change merges into (default: upstream/main, then
origin/main). Fetch the base remote first to compare against the same revision
as CI. The working tree is compared with the merge base of BASE and HEAD, so
uncommitted changes count. A plugin whose files changed must declare a higher
version than it had at the merge base. Top-level README, CHANGELOG and
CONTRIBUTING Markdown files, including localized variants such as README.jp.md,
are exempt. Generated portable manifests count only if their generator changed.
"""

import json
import os
import re
import subprocess  # nosec B404 # nosemgrep: gitlab.bandit.B404 - runs git only
import sys
from pathlib import Path

# The Claude manifest is where a plugin's version is set; `mise run build` keeps the
# other manifests and the marketplace entry equal to it.
MANIFEST = ".claude-plugin/plugin.json"
GENERATOR = "tools/generate_agent_plugins_manifests.py"
GENERATED = {"plugin.json", "mcp.json"}
DOCS = re.compile(r"(?:README|CHANGELOG|CONTRIBUTING)(?:\.[\w-]+)?\.md", re.IGNORECASE)
# The versions that schemas/plugin.schema.json accepts: no build metadata.
SEMVER = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z.-]+))?")
FIX = (
    'Raise "version" in {manifest} (patch for fixes, minor for new functionality, '
    "major for breaking changes), then run `mise run build` to sync the other "
    "manifests and commit the updated files."
)


def git(*args):
    # Fixed executable and argument list, no shell.
    return subprocess.run(  # nosec B603 B607
        ["git", *args],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def merge_base(refs):
    """Merge base of HEAD and the first of refs that has one, else None."""
    for ref in refs:
        found = git("merge-base", ref, "HEAD")
        if found.returncode == 0:
            return found.stdout.strip()
    return None


def version_in(text):
    """The "version" of a manifest given as JSON text, else None."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data.get("version") if isinstance(data, dict) else None


def semver_key(version):
    """Sort key in semver.org precedence order, or None if version is not semver."""
    match = SEMVER.fullmatch(version) if isinstance(version, str) else None
    if not match:
        return None
    core = tuple(int(part) for part in match.group(1, 2, 3))
    if match[4] is None:
        return core, (1,)  # a release ranks above its own pre-releases
    # Numeric identifiers compare as numbers and rank below alphanumeric ones.
    pre = [(0, int(i), "") if i.isdigit() else (1, 0, i) for i in match[4].split(".")]
    return core, (0, *pre)


def changed_plugins(base):
    """Map each plugin to the files that differ from base and call for a new version."""
    diff = git(
        "diff", "--name-only", "--no-renames", "-z", base, "--", "plugins", GENERATOR
    )
    if diff.returncode != 0:
        sys.exit(f"ERROR: git diff failed: {diff.stderr.strip()}")
    # git diff leaves out files that are new and not yet added.
    untracked = git(
        "ls-files", "--others", "--exclude-standard", "-z", "--", "plugins", GENERATOR
    )
    if untracked.returncode != 0:
        sys.exit(f"ERROR: git ls-files failed: {untracked.stderr.strip()}")
    paths = (diff.stdout + untracked.stdout).split("\0")
    generator_changed = GENERATOR in paths
    changed = {}
    for path in paths:
        if not path.startswith("plugins/"):
            continue
        _, plugin, *rest = path.split("/")
        top_level = rest[0] if len(rest) == 1 else ""
        if not rest or DOCS.fullmatch(top_level):
            continue
        if top_level in GENERATED and not generator_changed:
            continue
        changed.setdefault(plugin, []).append("/".join(rest))
    return changed


def main(argv):
    if argv[1:] and argv[1].startswith("-"):
        print(__doc__.strip())
        return 0 if argv[1] in ("-h", "--help") else 2
    root = git("rev-parse", "--show-toplevel").stdout.strip()
    if not root:
        print("ERROR: not inside a git repository.")
        return 2
    os.chdir(root)  # the paths below are relative to the repository root

    refs = argv[1:2] or ["upstream/main", "origin/main"]
    base = merge_base(refs)
    if base is None:
        print(f"ERROR: HEAD has no merge base with {' or '.join(refs)}.")
        if argv[1:]:
            print("Check that the revision exists and that the clone is not shallow.")
        else:
            print("Pass the revision this change merges into as an argument.")
        return 2

    failures = 0
    for plugin, files in sorted(changed_plugins(base).items()):
        manifest = f"plugins/{plugin}/{MANIFEST}"
        if not Path(manifest).is_file():
            continue  # plugin removed, or a directory that is not a Claude plugin
        new = version_in(Path(manifest).read_text(encoding="utf-8", errors="replace"))
        old = version_in(git("show", f"{base}:{manifest}").stdout)  # None if new

        new_key, old_key = semver_key(new), semver_key(old)
        if new_key is None:
            problem = f"has no valid semantic version (found {json.dumps(new)})"
        elif old_key is None or new_key > old_key:
            print(f"OK: {plugin} {old or '(new)'} -> {new}")
            continue
        elif new == old:
            problem = f"is still at version {old}"
        else:
            problem = f"went from version {old} to {new}, which is not higher"

        failures += 1
        more = f" and {len(files) - 1} more" if len(files) > 1 else ""
        message = (
            f"plugins/{plugin} changed ({files[0]}{more}) but {problem}. "
            + FIX.format(manifest=manifest)
        )
        print(f"ERROR: {message}")
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::error file={manifest},title=Plugin version not bumped::{message}")

    if not failures:
        print("Every changed plugin has a higher version.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
