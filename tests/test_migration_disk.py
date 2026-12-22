import os
from pathlib import Path
import runpy

import pytest

disk = runpy.run_path(str(Path(__file__).parents[1] / "scripts/migration_disk.py"))


def test_shared_store_and_backup_count_once(tmp_path):
    home, store, backup = (tmp_path / name for name in ("home", "store", "backup"))
    home.mkdir()
    store.mkdir()
    (home / "tool").write_bytes(b"0123456789")
    (home / "shared").symlink_to(store)
    os.link(home / "tool", store / "linked")

    def measure():
        return disk["snapshot"]([home, store, store, backup], os.path.getsize)

    before = measure()
    assert before["private_bytes"] == 10
    backup.mkdir()
    (backup / "copy").write_bytes(b"123")
    assert disk["compare"](before, measure())["saved_private_bytes"] == -3
    (home / "tool").unlink()
    (store / "linked").unlink()
    delta = disk["compare"](before, measure())
    assert delta["saved_private_bytes"] == delta["saved_logical_bytes"] == 7
    assert delta["saved_allocated_bytes"] == before["allocated_bytes"] - (backup / "copy").stat().st_blocks * 512
    store.rmdir()
    with pytest.raises(ValueError, match="disappeared"):
        disk["compare"](before, measure())
    with pytest.raises(ValueError, match="same inventory"):
        disk["compare"](before, disk["snapshot"]([home], os.path.getsize))


@pytest.mark.parametrize("custom", [False, True])
def test_inventory_previews_graph_provider_with_manifest(tmp_path, custom):
    import json
    import subprocess
    import sys

    project = tmp_path / "project"
    graph = project / "test_graph"
    graph.mkdir(parents=True)
    (project / "skill-project.toml").write_text(
        '[plugins.tla-spec-dev]\nsource = "github:haydenrear/tla-spec-dev-plugin"\n')
    bindings = graph / "provider-bindings.json"
    old = "../.skill-manager/plugins/tla-spec-dev/skills/test-graph"
    row = {"kind": "custom" if custom else "workspace-relative", "path": old}
    bindings.write_text(json.dumps({"schema_version": "test-graph.provider-bindings.v1",
                                    "provider_candidates": [row]}) + "\n")
    projects = tmp_path / "projects.json"
    projects.write_text(json.dumps([{"roots": [str(project)]}]))
    script = Path(__file__).parents[1] / "scripts/inventory-homes.py"
    patches = tmp_path / "patches"
    result = json.loads(subprocess.check_output(
        [sys.executable, script, projects, "--patches", patches],
        env={**os.environ, "HOME": str(tmp_path)}))
    entry = result["homes"][-1]
    assert old in bindings.read_text()
    if custom:
        assert entry["review"] and "preview" not in entry
        return
    assert entry["repair_graph_bindings"]
    subprocess.run(["git", "apply", "--unidiff-zero", patches / entry["preview"]],
                   cwd=project, check=True)
    assert "[repos.tla-spec-dev]" in (project / "skill-project.toml").read_text()
    assert old.replace("/plugins/", "/repos/") in bindings.read_text()
