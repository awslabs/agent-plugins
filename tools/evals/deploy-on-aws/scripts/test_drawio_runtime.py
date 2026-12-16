"""Regression tests for the deploy-on-aws draw.io fixers under defusedxml.

`defusedxml.ElementTree` exports only the parsing entry points, not `Element`,
`ElementTree`, or `indent`, so the fixers must never resolve those names from it
(#154, #167, #304). The unified pipeline loads fixer modules by file path and must
register them in `sys.modules` before executing them, or their `@dataclass`
definitions fail to resolve postponed annotations.

The fixers are run the way the hook runs them: as separate processes, with the
plugin's own declared dependencies (scripts/requirements.txt) resolved into an
ephemeral `uv run` environment. Nothing from the plugin is imported into the test
process and the repo-wide pytest environment stays dependency-free.

Run: pytest tools/evals/deploy-on-aws/scripts/test_drawio_runtime.py
"""

import os
import shutil
import subprocess  # nosec B404 - runs the plugin's own scripts with a fixed argv
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[4] / "plugins/deploy-on-aws"
LIB = PLUGIN / "scripts/lib"
REQUIREMENTS = PLUGIN / "scripts/requirements.txt"
FIXERS = ("fix_icon_colors.py", "fix_nesting.py", "fix_step_badges.py", "post_process_drawio.py")

# Every fixer has something to rewrite: a black service icon (fix_icon_colors),
# a step badge overlapping it (fix_step_badges), and a Region group with
# container=1 holding a child (fix_nesting). Written unindented so the
# pretty-printer's output is observable.
FIXTURE = (
    '<mxfile host="Electron"><diagram name="Page-1"><mxGraphModel><root>'
    '<mxCell id="0"/><mxCell id="1" parent="0"/>'
    '<mxCell id="cloud" parent="1" vertex="1" style="shape=mxgraph.aws4.group;'
    'grIcon=mxgraph.aws4.group_aws_cloud_alt;fillColor=none;strokeColor=#232F3E;">'
    '<mxGeometry x="100" y="100" width="600" height="400" as="geometry"/></mxCell>'
    '<mxCell id="svc" parent="cloud" vertex="1" style="rounded=1;fillColor=#000000;'
    'strokeColor=#000000;fontColor=#000000;">'
    '<mxGeometry x="10" y="10" width="120" height="120" as="geometry"/></mxCell>'
    '<mxCell id="lambda" parent="svc" vertex="1" style="shape=mxgraph.aws4.resourceIcon;'
    'resIcon=mxgraph.aws4.lambda;fillColor=#000000;">'
    '<mxGeometry x="36" y="24" width="48" height="48" as="geometry"/></mxCell>'
    '<mxCell id="region" parent="cloud" vertex="1" style="shape=mxgraph.aws4.group;'
    'grIcon=mxgraph.aws4.group_region;container=1;fillColor=none;strokeColor=#00A4A6;dashed=1;">'
    '<mxGeometry x="200" y="20" width="300" height="300" as="geometry"/></mxCell>'
    '<mxCell id="db" parent="region" vertex="1" value="DB" style="rounded=1;whiteSpace=wrap;">'
    '<mxGeometry x="20" y="40" width="80" height="40" as="geometry"/></mxCell>'
    '<mxCell id="badge1" parent="1" vertex="1" value="1" style="ellipse;fillColor=#007CBD;'
    'fontColor=#FFFFFF;">'
    '<mxGeometry x="140" y="130" width="24" height="24" as="geometry"/></mxCell>'
    "</root></mxGraphModel></diagram></mxfile>\n"
)

# Runs inside the plugin environment: load each fixer the way post_process_drawio
# does and prove none of them monkeypatch names onto defusedxml.ElementTree.
EXPORT_PROBE = """
import importlib.util, sys
from pathlib import Path
import defusedxml.ElementTree as ET
lib = Path(sys.argv[1])
sys.path.insert(0, str(lib))  # as when a fixer runs as a script from scripts/lib
for name in sys.argv[2:]:
    spec = importlib.util.spec_from_file_location(name, lib / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
patched = [n for n in ("Element", "ElementTree", "indent") if hasattr(ET, n)]
print("patched:", patched)
raise SystemExit(1 if patched else 0)
"""


def run_in_plugin_env(*args: str, cwd: Path) -> subprocess.CompletedProcess:
    """Run `python <args>` with the plugin's requirements, as the hook would."""
    uv = shutil.which("uv")
    if uv is None:
        pytest.fail("uv is required to run the deploy-on-aws fixer tests (mise provides it)")
    # The outer pytest run may itself be inside `uv run`; drop its venv marker so
    # the inner run resolves a fresh environment from requirements.txt alone.
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    return subprocess.run(  # nosec B603 - fixed argv built from repo paths, no shell
        [uv, "run", "--quiet", "--no-project", "--with-requirements", str(REQUIREMENTS),
         "python", *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )


def write_fixture(directory: Path) -> Path:
    path = directory / "fixture.drawio"
    path.write_text(FIXTURE, encoding="utf-8")
    return path


@pytest.mark.parametrize("fixer", FIXERS)
def test_fixer_runs_and_rewrites_under_declared_defusedxml(tmp_path, fixer):
    diagram = write_fixture(tmp_path)
    before = diagram.read_text(encoding="utf-8")

    run = run_in_plugin_env(str(LIB / fixer), str(diagram), cwd=tmp_path)

    assert run.returncode == 0, run.stdout + run.stderr  # nosec B101
    assert "Traceback" not in run.stderr, run.stderr  # nosec B101
    after = diagram.read_text(encoding="utf-8")
    assert "Written:" in run.stdout, run.stdout  # nosec B101
    assert after != before  # nosec B101
    if fixer != "post_process_drawio.py":
        # The standalone fixers pretty-print on write (the ET.indent replacement);
        # the unified pipeline writes compact XML, as it always has.
        assert "\n  <diagram" in after  # nosec B101
    # Still parseable by the shipped validator, which runs in the same environment.
    validate = run_in_plugin_env(str(LIB / "validate_drawio.py"), str(diagram), cwd=tmp_path)
    assert validate.returncode == 0, validate.stdout + validate.stderr  # nosec B101


def test_icon_colors_fixed_in_output(tmp_path):
    diagram = write_fixture(tmp_path)
    run = run_in_plugin_env(str(LIB / "fix_icon_colors.py"), str(diagram), cwd=tmp_path)
    assert run.returncode == 0, run.stdout + run.stderr  # nosec B101
    assert "fillColor=#ED7100" in diagram.read_text(encoding="utf-8")  # nosec B101


def test_region_container_flattened_in_output(tmp_path):
    diagram = write_fixture(tmp_path)
    run = run_in_plugin_env(str(LIB / "fix_nesting.py"), str(diagram), cwd=tmp_path)
    assert run.returncode == 0, run.stdout + run.stderr  # nosec B101
    after = diagram.read_text(encoding="utf-8")
    # The Region is demoted to decoration and its child is re-parented to the
    # Region's parent with absolute coordinates (child offset + Region origin).
    assert "group_region" in after and "container=0;" in after  # nosec B101
    assert "container=1" not in after  # nosec B101
    assert 'id="db" parent="cloud"' in after  # nosec B101
    assert 'x="220.0" y="60.0" width="80" height="40"' in after  # nosec B101


def test_unified_pipeline_dry_run_is_non_mutating(tmp_path):
    diagram = write_fixture(tmp_path)
    original = diagram.read_bytes()

    run = run_in_plugin_env(
        str(LIB / "post_process_drawio.py"), "--dry-run", str(diagram), cwd=tmp_path
    )

    assert run.returncode == 0, run.stdout + run.stderr  # nosec B101
    assert diagram.read_bytes() == original  # nosec B101


def test_fixers_do_not_patch_defusedxml_exports(tmp_path):
    run = run_in_plugin_env(
        "-c", EXPORT_PROBE, str(LIB),
        "fix_icon_colors", "fix_nesting", "fix_step_badges", "post_process_drawio",
        cwd=tmp_path,
    )
    assert run.returncode == 0, run.stdout + run.stderr  # nosec B101


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
