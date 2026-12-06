"""SKT-CO-01 (#301): CloseTicketDryRun conforms to DryRunCloseIsFaithful.

A rehearsed close writes nothing and answers what the guarded close answers.
"""

import importlib.util
from pathlib import Path


def load_adapters():
    path = Path(__file__).resolve().parents[1] / "production_adapters.py"
    spec = importlib.util.spec_from_file_location("sktco01_production_adapters", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_rehearsed_close_is_faithful(tmp_path: Path) -> None:
    result = load_adapters().CloseTicketDryRunAdapter().apply(tmp_path)

    short, ready = result["short_of_guard"], result["at_guard"]
    assert short["unchanged"] and ready["unchanged"], "a dry run changed the tree"
    assert short["dry_exit"] != 0 and short["dry_exit"] == short["real_exit"], short
    assert ready["dry_exit"] == 0 and ready["real_exit"] == 0, ready
    assert result["accepted"] is True
