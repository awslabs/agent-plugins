"""End-to-end test of tools/validate-version-bump.py on a throwaway git repository.

Run: pytest tools/test_validate_version_bump.py
"""

import json
import os
import shutil
import subprocess  # nosec B404 # nosemgrep: gitlab.bandit.B404 - runs git and the script under test
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent / "validate-version-bump.py"
# Git must act on the throwaway repository and ignore the developer's setup. Inside a
# git hook, GIT_DIR is exported and would point these commands at the real repository.
ENV = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GITHUB_"))}
ENV |= {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
}


def run(cwd, *argv, check=False):
    # Every caller passes a literal argument list; no shell.
    # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit
    return subprocess.run(  # nosec B603
        argv, cwd=cwd, env=ENV, capture_output=True, text=True, check=check
    )


def git(repo, *args):
    """Run a git command that sets a test up, and so must succeed."""
    return run(repo, "git", *args, check=True)


def write(repo, path, text):
    file = repo / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)


def set_version(repo, version, plugin="demo"):
    manifest = {"name": plugin, "version": version}
    write(repo, f"plugins/{plugin}/.claude-plugin/plugin.json", json.dumps(manifest))


def make_repo(repo, version="1.2.3"):
    """A repository whose `base` tag holds plugin `demo` at the given version."""
    git(repo, "init", "-q")
    set_version(repo, version)
    write(repo, "plugins/demo/skills/demo/SKILL.md", "v1\n")
    write(repo, "plugins/demo/README.md", "v1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    git(repo, "tag", "base")
    return repo


def check(cwd, base="base"):
    return run(cwd, sys.executable, str(SCRIPT), base)


def test_uncommitted_plugin_change_without_bump_fails(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plugins/demo/skills/demo/SKILL.md", "v2\n")

    result = check(repo)

    assert result.returncode == 1, result.stdout  # nosec B101
    assert "plugins/demo changed (skills/demo/SKILL.md)" in result.stdout  # nosec B101
    assert "is still at version 1.2.3" in result.stdout  # nosec B101


@pytest.mark.parametrize("started_from", [".", "plugins/demo"])
def test_committed_change_is_compared_with_the_base(tmp_path, started_from):
    repo = make_repo(tmp_path)
    write(repo, "plugins/demo/skills/demo/SKILL.md", "v2\n")
    git(repo, "commit", "-qam", "change without a bump")

    result = check(repo / started_from)

    assert result.returncode == 1, result.stdout  # nosec B101
    assert "is still at version 1.2.3" in result.stdout  # nosec B101


@pytest.mark.parametrize(
    ("old", "new", "accepted"),
    [
        ("1.2.3", "1.2.4", True),
        ("1.9.0", "1.10.0", True),  # numeric, not alphabetical
        ("1.0.0-rc.9", "1.0.0-rc.10", True),
        ("1.0.0-rc.1", "1.0.0", True),  # a release outranks its pre-release
        ("1.2.3", "1.2.3", False),
        ("1.2.3", "1.2.2", False),
        ("1.2.3", "1.2.3-rc.1", False),
        ("1.2.3", "1.2.4+build", False),  # the manifest schema has no build metadata
        ("1.2.3", "next", False),
    ],
)
def test_changed_plugin_needs_a_higher_version(tmp_path, old, new, accepted):
    repo = make_repo(tmp_path, old)
    write(repo, "plugins/demo/skills/demo/SKILL.md", "v2\n")
    set_version(repo, new)

    result = check(repo)

    # A script that crashes also exits with 1, so look at what it said too.
    assert result.stderr == ""  # nosec B101
    assert result.returncode == (0 if accepted else 1), result.stdout  # nosec B101
    assert ("ERROR: plugins/demo changed" in result.stdout) is not accepted  # nosec B101


def test_docs_generated_manifests_new_and_removed_plugins_need_no_bump(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plugins/demo/README.md", "v2\n")  # top-level docs
    write(repo, "plugins/demo/plugin.json", "{}\n")  # generated from the Claude files
    write(repo, "plugins/demo/mcp.json", "{}\n")
    set_version(repo, "0.1.0", plugin="added")  # a plugin the base does not have
    assert check(repo).returncode == 0  # nosec B101

    shutil.rmtree(repo / "plugins/demo")
    assert check(repo).returncode == 0  # nosec B101


def test_new_file_that_is_not_added_yet_counts(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plugins/demo/skills/demo/references/new.md", "new\n")

    result = check(repo)

    assert result.returncode == 1, result.stdout  # nosec B101
    assert "(skills/demo/references/new.md)" in result.stdout  # nosec B101


def test_manifest_that_is_not_utf8_is_reported_without_a_traceback(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "plugins/demo/skills/demo/SKILL.md", "v2\n")
    manifest = repo / "plugins/demo/.claude-plugin/plugin.json"
    manifest.write_bytes('{"version": "1.2.4"}'.encode("utf-16"))

    result = check(repo)

    assert result.stderr == ""  # nosec B101
    assert result.returncode == 1, result.stdout  # nosec B101
    assert "has no valid semantic version" in result.stdout  # nosec B101


def test_a_base_that_cannot_be_used_is_an_error_not_a_pass(tmp_path):
    repo = make_repo(tmp_path)

    assert check(repo, base="no-such-ref").returncode == 2  # nosec B101
    # An option would reach git: --octopus makes `git merge-base` answer with HEAD.
    assert check(repo, base="--octopus").returncode == 2  # nosec B101
    assert "Usage:" in check(repo, base="--help").stdout  # nosec B101
