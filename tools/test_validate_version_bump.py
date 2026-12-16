"""Tests for tools/validate-version-bump.py, run on a throwaway git repository.

Run: pytest tools/test_validate_version_bump.py
"""

import importlib.util
import json
import os
import shutil
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent / "validate-version-bump.py"
# The file name has hyphens, so it cannot be imported by name.
spec = importlib.util.spec_from_file_location("validate_version_bump", SCRIPT)
assert spec and spec.loader  # nosec B101
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)

GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
}


@pytest.fixture(autouse=True)
def repo(tmp_path, monkeypatch):
    """Run each test in an empty directory, with git cut off from the developer's setup.

    Inside a git hook, GIT_DIR is exported and would point git at the real repository.
    """
    for name in [n for n in os.environ if n.startswith(("GIT_", "GITHUB_"))]:
        monkeypatch.delenv(name)
    for name, value in GIT_ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def git(*args):
    """Run a git command that sets a test up, and so must succeed."""
    result = checker.git(*args)
    assert result.returncode == 0, result.stderr  # nosec B101
    return result


def write(path, text):
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)


def set_version(version, plugin="demo"):
    manifest = {"name": plugin, "version": version}
    write(f"plugins/{plugin}/.claude-plugin/plugin.json", json.dumps(manifest))


def make_repo(version="1.2.3"):
    """Make the current directory a repository whose `base` tag holds plugin `demo`."""
    git("init", "-q")
    set_version(version)
    write("plugins/demo/skills/demo/SKILL.md", "v1\n")
    write("plugins/demo/README.md", "v1\n")
    git("add", "-A")
    git("commit", "-qm", "base")
    git("tag", "base")


def check(base="base"):
    """The exit code of the script for the repository in the current directory."""
    return checker.main(["validate-version-bump.py", base])


def test_uncommitted_plugin_change_without_bump_fails(capsys, monkeypatch):
    make_repo()
    write("plugins/demo/skills/demo/SKILL.md", "v2\n")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")

    assert check() == 1  # nosec B101
    output = capsys.readouterr().out
    assert "plugins/demo changed (skills/demo/SKILL.md)" in output  # nosec B101
    assert "is still at version 1.2.3" in output  # nosec B101
    assert "::error file=plugins/demo/.claude-plugin/plugin.json," in output  # nosec B101


@pytest.mark.parametrize("started_from", [".", "plugins/demo"])
def test_committed_change_is_compared_with_the_base(capsys, monkeypatch, started_from):
    make_repo()
    write("plugins/demo/skills/demo/SKILL.md", "v2\n")
    git("commit", "-qam", "change without a bump")
    monkeypatch.chdir(started_from)

    assert check() == 1  # nosec B101
    assert "is still at version 1.2.3" in capsys.readouterr().out  # nosec B101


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
def test_changed_plugin_needs_a_higher_version(capsys, old, new, accepted):
    make_repo(old)
    write("plugins/demo/skills/demo/SKILL.md", "v2\n")
    set_version(new)

    assert check() == (0 if accepted else 1)  # nosec B101
    reported = "ERROR: plugins/demo changed" in capsys.readouterr().out
    assert reported is not accepted  # nosec B101


def test_docs_generated_manifests_new_and_removed_plugins_need_no_bump():
    make_repo()
    for doc in ["README.md", "readme.jp.md", "CHANGELOG.md", "CONTRIBUTING.pt-BR.md"]:
        write(f"plugins/demo/{doc}", "v2\n")
    write("plugins/demo/plugin.json", "{}\n")  # generated from the Claude files
    write("plugins/demo/mcp.json", "{}\n")
    set_version("0.1.0", plugin="added")  # a plugin the base does not have
    assert check() == 0  # nosec B101

    shutil.rmtree("plugins/demo")
    assert check() == 0  # nosec B101


@pytest.mark.parametrize("generated", ["plugin.json", "mcp.json"])
def test_generator_change_needs_bumps_only_for_changed_output(generated, capsys):
    make_repo()
    set_version("2.0.0", plugin="untouched")
    write(checker.GENERATOR, "# original generator\n")
    for plugin in ["demo", "untouched"]:
        write(f"plugins/{plugin}/{generated}", "{}\n")
    git("add", "-A")
    git("commit", "-qm", "record generated output")

    write(checker.GENERATOR, "# updated generator\n")
    assert check("HEAD") == 0  # nosec B101
    write(f"plugins/demo/{generated}", '{"name": "demo"}\n')
    assert check("HEAD") == 1  # nosec B101
    assert f"plugins/demo changed ({generated})" in capsys.readouterr().out  # nosec B101
    set_version("1.2.4")
    assert check("HEAD") == 0  # nosec B101


@pytest.mark.parametrize(
    "file", ["POWER.md", "AGENTS.md", "CLAUDE.md", "skills/README.md"]
)
def test_client_instructions_and_nested_docs_need_a_bump(file):
    make_repo()
    write(f"plugins/demo/{file}", "instructions\n")

    assert check() == 1  # nosec B101


def test_failed_untracked_file_listing_stops_the_check(monkeypatch):
    make_repo()
    real_git = checker.git

    def fail_ls_files(*args):
        if args[0] == "ls-files":
            return real_git("ls-files", "--invalid-option")
        return real_git(*args)

    monkeypatch.setattr(checker, "git", fail_ls_files)
    with pytest.raises(SystemExit, match="ERROR: git ls-files failed:"):
        check()


def test_new_file_that_is_not_added_yet_counts(capsys):
    make_repo()
    write("plugins/demo/skills/demo/references/new.md", "new\n")

    assert check() == 1  # nosec B101
    assert "(skills/demo/references/new.md)" in capsys.readouterr().out  # nosec B101


def test_manifest_that_is_not_utf8_is_reported(capsys):
    make_repo()
    write("plugins/demo/skills/demo/SKILL.md", "v2\n")
    manifest = Path("plugins/demo/.claude-plugin/plugin.json")
    manifest.write_bytes('{"version": "1.2.4"}'.encode("utf-16"))

    assert check() == 1  # nosec B101
    assert "has no valid semantic version" in capsys.readouterr().out  # nosec B101


def test_a_base_that_cannot_be_used_is_an_error_not_a_pass(capsys):
    make_repo()

    assert check("no-such-ref") == 2  # nosec B101
    # An option would reach git: --octopus makes `git merge-base` answer with HEAD.
    assert check("--octopus") == 2  # nosec B101
    assert check("--help") == 0  # nosec B101
    assert "Usage:" in capsys.readouterr().out  # nosec B101
