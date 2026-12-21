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
