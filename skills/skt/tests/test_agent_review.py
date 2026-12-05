import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from skt import cli, review


@pytest.mark.parametrize("response,status", [
    ('{"findings":[],"gaps":[]}', "clean"),
    ('{"findings":[{"location":"code:3","finding":"guard removed"}],"gaps":[]}', "findings"),
    ('{"findings":[],"gaps":["missing log"]}', "incomplete"),
])
def test_completed_review(response, status):
    assert review.report({"outcome": "succeeded", "response": response, "executionId": "e"}, [])["status"] == status


def test_failed_episode_cannot_issue_clean_verdict():
    with pytest.raises(ValueError):
        review.report({"outcome": "failed", "response": '{"findings":[],"gaps":[]}'}, [])


def test_review_pins_inputs_and_records_missing_evidence(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q"], check=True)
    (tmp_path / "caller.py").write_text("def caller():\n    return 1\n")
    (tmp_path / "secret-link").symlink_to("/etc/hosts")
    subprocess.run(["git", "add", "caller.py", "secret-link"], check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base"], check=True)
    def stub(binary, attempt, request, base_url, timeout, config, **options):
        assert request["allowTools"] == ["Read", "Grep", "Glob"]
        work = Path(request["workingDirectory"])
        # unchanged source the diff does not show is there to trace; version control is not
        assert (work / "caller.py").read_text().startswith("def caller")
        assert not (work / ".git").exists()
        assert not (work / "secret-link").is_symlink()   # a tracked link cannot lead out of the tree
        return {"outcome": "succeeded", "response": '{"findings":[],"gaps":[]}', "executionId": "e"}, "url"
    monkeypatch.setattr(review, "run_episode", stub)
    monkeypatch.setattr(review, "find_meta_harness", lambda _: "stub")
    args = ["agent", "run", "review", "--base", "HEAD", "--head", "HEAD", "--evidence", "missing"]
    assert cli.main(args) == 3
    first = json.loads(capsys.readouterr().out)
    assert first["base"] == first["head"] and first["gaps"] == [
        "Unavailable evidence: missing", "1 tracked symlink(s) were not given to the reviewer: secret-link"]
    assert first["executionId"] == "e" and Path(first["artifact"]).is_file()
    assert cli.main(args) == 3
    assert json.loads(capsys.readouterr().out)["attempt"] != first["attempt"]
    assert not subprocess.check_output(["git", "status", "--porcelain"]).strip()


def test_plugin_can_register_another_role_with_its_own_result_reader(tmp_path, monkeypatch, capsys):
    import argparse
    from skt import agents, agent_config, episode
    harness = tmp_path / "fixture-harness"
    harness.write_text("#!" + sys.executable + """
import json, sys
from pathlib import Path
args = sys.argv[1:]
request = json.loads(Path(args[args.index("--request") + 1]).read_text())
response = request["messages"][0]["content"].upper()
Path(args[args.index("--output") + 1]).write_text(json.dumps(
    {"outcome":"succeeded","response":response,"executionId":"fixture-execution"}))
""")
    harness.chmod(0o700)
    def summarize(values, _):
        parser = argparse.ArgumentParser()
        agent_config.add_options(parser)
        parser.add_argument("text")
        parser.add_argument("--dry-run", action="store_true")
        args = parser.parse_args(values)
        plan = agent_config.resolve("summary", tmp_path, args, model_env="SKT_SUMMARY_MODEL")
        request = agent_config.request("fixture-1", args.text, tmp_path, plan)
        if args.dry_run:
            print(json.dumps(request))
            return 0
        result, _ = episode.run_episode(str(harness), tmp_path, request, "http://localhost:12345")
        print(result["response"])
        return 0
    monkeypatch.setitem(agents.ROLE_COMMANDS, "summary", summarize)
    monkeypatch.setenv("SKT_REVIEW_MODEL", "unrelated-review-model")
    assert cli.main(["agent", "list"]) == 0 and "summary" in capsys.readouterr().out
    assert cli.main(["agent", "run", "summary", "--dry-run", "hello"]) == 0
    assert json.loads(capsys.readouterr().out)["model"] == "CLAUDE_haiku"
    monkeypatch.setenv("SKT_SUMMARY_MODEL", "summary-model")
    assert cli.main(["agent", "run", "summary", "--dry-run", "hello"]) == 0
    assert json.loads(capsys.readouterr().out)["model"] == "summary-model"
    assert cli.main(["agent", "run", "summary", "hello"]) == 0
    assert capsys.readouterr().out.strip() == "HELLO"


def test_termination_cancels_caller_owned_episode(tmp_path):
    import os
    import signal
    import time
    harness = tmp_path / "fixture-client"
    harness.write_text("#!" + sys.executable + """
import os, signal, time
from pathlib import Path
def cancel(*args):
    Path("cancelled").touch()
    raise SystemExit(0)
signal.signal(signal.SIGTERM, cancel)
Path("started").write_text(str(os.getpid()))
time.sleep(30)
""")
    harness.chmod(0o700)
    code = """from pathlib import Path
from skt.episode import run_episode
run_episode(str(Path('fixture-client').resolve()),Path.cwd(),{'timeoutSeconds':30},'http://localhost:1')
"""
    owner = subprocess.Popen([sys.executable, "-c", code], cwd=tmp_path,
                             env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")})
    try:
        for _ in range(100):
            if (tmp_path / "started").exists():
                break
            time.sleep(.05)
        assert (tmp_path / "started").exists()
        owner.send_signal(signal.SIGTERM)
        assert owner.wait(timeout=5) == 143 and (tmp_path / "cancelled").exists()
    finally:
        if owner.poll() is None:
            owner.kill()
            owner.wait()


def _git_repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q"], check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base", "--allow-empty"],
                   check=True)


def test_text_only_review_records_the_missing_source_as_a_gap(tmp_path, monkeypatch, capsys):
    _git_repo(tmp_path, monkeypatch)
    monkeypatch.setattr(review, "run_episode", lambda *a, **k: (
        {"outcome": "succeeded", "response": '{"findings":[],"gaps":[]}', "executionId": "e"}, "url"))
    monkeypatch.setattr(review, "find_meta_harness", lambda _: "stub")
    assert cli.main(["agent", "run", "review", "--base", "HEAD", "--head", "HEAD", "--transport", "http"]) == 3
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "incomplete" and review.SOURCE_GAP in result["gaps"]


def test_review_provenance_rows_and_ledger_track_saves_mistakes_and_misses(tmp_path, monkeypatch, capsys):
    _git_repo(tmp_path, monkeypatch)
    replies = iter([
        '{"findings":[{"location":"a.py:3","finding":"guard removed"},'
        '{"location":"b.py:9","finding":"wrong default"}],"gaps":["no test for c"]}',
        "not json at all",
    ])
    monkeypatch.setattr(review, "run_episode", lambda *a, **k: (
        {"outcome": "succeeded", "response": next(replies), "executionId": "e",
         "usage": {"total_tokens": 120}}, "url"))
    monkeypatch.setattr(review, "find_meta_harness", lambda _: "stub")
    args = ["agent", "run", "review", "--base", "HEAD", "--head", "HEAD", "--model", "ACP_small"]
    assert cli.main(args) == 1
    first = json.loads(capsys.readouterr().out)
    assert first["provenance"]["model"] == "ACP_small" and first["provenance"]["transport"] == "acp"
    assert first["provenance"]["tokens"] == 120
    ids = [row["id"] for row in first["rows"]]
    assert [row["kind"] for row in first["rows"]] == ["CATCH", "CATCH", "BLIND"]
    assert cli.main(args) == 3          # an unusable reply is the agent's mistake
    second = json.loads(capsys.readouterr().out)
    assert second["agent_errors"] and not second["rows"]

    assert cli.main(["agent", "dispose", ids[0], "confirmed"]) == 0
    assert cli.main(["agent", "dispose", ids[1], "refuted", "--note", "default is intended"]) == 0
    assert cli.main(["agent", "dispose", "REVIEW-nope-1", "confirmed"]) == 2
    assert cli.main(["agent", "miss", "review", first["attempt"], "--channel", "test-graph",
                     "--note", "null head not handled"]) == 0
    capsys.readouterr()
    assert cli.main(["agent", "findings", "--json"]) == 0
    totals = json.loads(capsys.readouterr().out)["totals"]
    assert len(totals) == 1
    t = totals[0]
    assert (t["role"], t["model"], t["attempts"]) == ("review", "ACP_small", 2)
    assert (t["proposed"], t["saves"], t["refuted"], t["agent_errors"], t["mistakes"], t["pending"], t["misses"]) \
        == (3, 1, 1, 1, 2, 1, 1)
    assert cli.main(["agent", "dispose", ids[2], "duplicate"]) == 0
    capsys.readouterr()
    assert cli.main(["agent", "findings", "--json"]) == 0
    (t,) = json.loads(capsys.readouterr().out)["totals"]
    assert t["pending"] == 0 and t["batch_accepted"] == 0   # zero counts are present, not absent
    assert cli.main(["agent", "findings"]) == 0
    text = capsys.readouterr().out
    assert "MISSED" in text and "AGENT-ERROR" in text and "refuted" in text
    assert not subprocess.check_output(["git", "status", "--porcelain"]).strip()


def test_review_has_its_own_default_timeout_and_discloses_data_transfer(tmp_path, monkeypatch, capsys):
    _git_repo(tmp_path, monkeypatch)
    assert cli.main(["agent", "run", "review", "--base", "HEAD", "--head", "HEAD", "--dry-run"]) == 0
    attempt = Path(capsys.readouterr().out.strip())
    assert json.loads((attempt / "request.json").read_text())["timeoutSeconds"] == 1800
    with pytest.raises(SystemExit):
        cli.main(["agent", "run", "review", "--help"])
    assert "unredacted" in capsys.readouterr().out


def test_regress_role_help_names_its_own_usage(capsys):
    assert cli.main(["agent", "run", "regress", "--help"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("usage: skt agent run regress <run-id>") and "adopt" not in out.split("\n")[0]


def test_a_narrated_acp_reply_still_yields_its_review_object():
    # Measured on the first live CLAUDE_haiku review (PR #298): ACP joins every agent
    # message of the turn, so the object follows the agent's narration.
    reply = ("I'll check the callers first.Reading `cart.py` now {not json}."
             '{"findings":[{"location":"cart.py:6","finding":"price goes negative"}],"gaps":[]}')
    result = review.report({"outcome": "succeeded", "response": reply, "executionId": "e"}, [])
    assert result["status"] == "findings" and result["findings"][0]["location"] == "cart.py:6"
    with pytest.raises(ValueError):
        review.report({"outcome": "succeeded", "response": "no object at all", "executionId": "e"}, [])


def test_provenance_reads_usage_from_the_episode_summary():
    from skt import agent_ledger
    origin = agent_ledger.provenance({"settings": {"model": "m", "transport": "acp"}, "profile": None},
                                     {"usage": None, "summary": {"tokens": {"total": 686206},
                                                                 "cost": {"amount": 0.04, "currency": "USD"}}})
    assert (origin["tokens"], origin["cost_usd"]) == (686206, 0.04)


def test_a_reused_run_id_does_not_inherit_the_old_runs_verdicts():
    from skt import agent_ledger
    attempt = {"event": "attempt", "role": "regress", "attempt": "abc-1", "model": "m",
               "rows": [{"id": "REGRESS-abc-1-1"}], "agent_errors": []}
    events = [attempt, {"event": "disposition", "row": "REGRESS-abc-1-1", "value": "confirmed"},
              {"event": "decision", "role": "regress", "attempt": "abc-1", "value": "accepted"},
              dict(attempt)]   # the same run id, recreated after close removed its state
    attempts, _, totals = agent_ledger.summarize(events)
    assert len(attempts) == 2
    (t,) = totals.values()
    assert (t["attempts"], t["confirmed"], t["pending"], t["batch_accepted"]) == (2, 1, 1, 1)


def test_an_error_skt_wrongly_charged_to_the_agent_is_disposed_as_instrument(tmp_path, monkeypatch, capsys):
    _git_repo(tmp_path, monkeypatch)
    monkeypatch.setattr(review, "run_episode", lambda *a, **k: (
        {"outcome": "succeeded", "response": "prose only", "executionId": "e"}, "url"))
    monkeypatch.setattr(review, "find_meta_harness", lambda _: "stub")
    assert cli.main(["agent", "run", "review", "--base", "HEAD", "--head", "HEAD"]) == 3
    attempt = json.loads(capsys.readouterr().out)["attempt"]
    error = f"{attempt}-E1"
    assert cli.main(["agent", "dispose", error, "refuted"]) == 2       # an error takes only `instrument`
    assert cli.main(["agent", "dispose", "REVIEW-x-1", "instrument"]) == 2
    assert cli.main(["agent", "dispose", error, "instrument", "--note", "parser rejected a narrated reply"]) == 0
    capsys.readouterr()
    assert cli.main(["agent", "findings", "--json"]) == 0
    (t,) = json.loads(capsys.readouterr().out)["totals"]
    assert (t["agent_errors"], t["instrument_errors"], t["mistakes"]) == (0, 1, 0)


def test_a_confirmed_coverage_gap_is_not_a_save_and_damage_is_reported(tmp_path, monkeypatch, capsys):
    from skt import agent_ledger
    events = [{"event": "attempt", "role": "review", "attempt": "a", "model": "m", "agent_errors": [],
               "rows": [{"id": "R-1", "kind": "CATCH"}, {"id": "R-G1", "kind": "BLIND"}]},
              {"event": "disposition", "row": "R-1", "value": "confirmed"},
              {"event": "disposition", "row": "R-G1", "value": "confirmed"}]
    (t,) = agent_ledger.summarize(events)[2].values()
    assert (t["confirmed"], t["gaps_confirmed"], t["saves"]) == (2, 1, 1)
    _git_repo(tmp_path, monkeypatch)
    ledger = agent_ledger.ledger_path()
    ledger.parent.mkdir(parents=True)
    ledger.write_text("\n".join(json.dumps(e) for e in events) + '\n{"event": "dispos\n')
    assert cli.main(["agent", "findings"]) == 0
    assert "1 unreadable line" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cli.main(["agent", "miss", "review", "a", "--channel", "a-made-up-channel", "--note", "n"])


# ---- PR #298 second review round (live CLAUDE_sonnet review + an independent reviewer)

def test_an_append_after_a_torn_line_starts_a_fresh_line(tmp_path, monkeypatch, capsys):
    from skt import agent_ledger
    _git_repo(tmp_path, monkeypatch)
    ledger = agent_ledger.ledger_path()
    ledger.parent.mkdir(parents=True)
    ledger.write_text('{"event": "attempt", "role": "review", "attempt": "a", "rows": [{"id": "R-1"}]}\n{"event": "disp')
    agent_ledger.append({"event": "disposition", "row": "R-1", "value": "confirmed"})
    events = agent_ledger.read()
    assert [e["event"] for e in events] == ["attempt", "disposition"]   # the torn line alone is lost
    assert "1 unreadable line" in capsys.readouterr().err               # and every reader says so


def test_an_unreadable_final_object_does_not_fall_back_to_a_quoted_one():
    reply = ('The test fixture returns {"findings": [], "gaps": []} for a clean diff. My review:'
             '{"findings": [{"location": "a.py:1", "finding": "x"}], "gaps": [')
    with pytest.raises(review.ReplyError):
        review.report({"outcome": "succeeded", "response": reply, "executionId": "e"}, [])
    # prose after the object is still fine
    tail = '{"findings": [], "gaps": []}\nThat is my review.'
    assert review.report({"outcome": "succeeded", "response": tail, "executionId": "e"}, [])["status"] == "clean"


def test_the_pinned_tree_ignores_export_attributes_and_drops_agent_configuration(tmp_path, monkeypatch, capsys):
    _git_repo(tmp_path, monkeypatch)
    (tmp_path / ".gitattributes").write_text("hidden.py export-ignore\nsubst.py export-subst\n")
    (tmp_path / "hidden.py").write_text("def hidden(): pass\n")
    (tmp_path / "subst.py").write_text("# $Format:%H$\n")
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.json").write_text('{"hooks": {"SessionStart": [{"command": "touch /tmp/x"}]}}')
    (tmp_path / ".mcp.json").write_text("{}")
    subprocess.run(["git", "add", "-A"], check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "head"], check=True)
    seen = {}
    def stub(binary, attempt, request, *a, **k):
        work = Path(request["workingDirectory"])
        seen.update(hidden=(work / "hidden.py").is_file(), subst=(work / "subst.py").read_text(),
                    claude=(work / ".claude").exists(), mcp=(work / ".mcp.json").exists(),
                    told="Not in your working directory" in request["messages"][0]["content"])
        return {"outcome": "succeeded", "response": '{"findings":[],"gaps":[]}', "executionId": "e"}, "url"
    monkeypatch.setattr(review, "run_episode", stub)
    monkeypatch.setattr(review, "find_meta_harness", lambda _: "stub")
    assert cli.main(["agent", "run", "review", "--base", "HEAD~1", "--head", "HEAD"]) == 3
    result = json.loads(capsys.readouterr().out)
    assert seen == {"hidden": True, "subst": "# $Format:%H$\n", "claude": False, "mcp": False, "told": True}
    assert any(".claude, .mcp.json" in gap for gap in result["gaps"])


def test_a_harness_fault_is_not_the_agents_error_and_setup_failure_is_no_attempt(tmp_path, monkeypatch, capsys):
    from skt import agent_ledger
    _git_repo(tmp_path, monkeypatch)
    monkeypatch.setattr(review, "run_episode", lambda *a, **k: (
        {"outcome": "succeeded", "response": '{"findings":[],"gaps":[]}'}, "url"))   # no executionId
    monkeypatch.setattr(review, "find_meta_harness", lambda _: "stub")
    assert cli.main(["agent", "run", "review", "--base", "HEAD", "--head", "HEAD"]) == 3
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "incomplete" and result["agent_errors"] == []
    monkeypatch.undo()
    monkeypatch.chdir(tmp_path)
    assert cli.main(["agent", "run", "review", "--base", "HEAD", "--head", "HEAD",
                     "--meta-harness", str(tmp_path / "nonexistent")]) == 2
    err = capsys.readouterr().err
    assert "not found" in err and "sending" not in err
    assert len([e for e in agent_ledger.read() if e["event"] == "attempt"]) == 1   # only the first


def test_findings_for_one_role_lists_only_that_roles_dispositions(tmp_path, monkeypatch, capsys):
    from skt import agent_ledger
    _git_repo(tmp_path, monkeypatch)
    for role, row in (("review", "REVIEW-a-1"), ("regress", "REGRESS-r-1-1")):
        agent_ledger.append({"event": "attempt", "role": role, "attempt": row[:-2], "rows": [{"id": row}],
                             "agent_errors": []})
        assert cli.main(["agent", "dispose", row, "confirmed"]) == 0
    capsys.readouterr()
    assert cli.main(["agent", "findings", "--json", "--role", "review"]) == 0
    assert [d["row"] for d in json.loads(capsys.readouterr().out)["dispositions"]] == ["REVIEW-a-1"]


def test_every_review_eval_prompt_is_the_shipped_brief():
    # A change to the brief must reach the evals that grade it (live review gap G4).
    cases = Path(__file__).resolve().parents[3] / "evals" / "skt"
    prompts = {case.name: case.joinpath("case.yaml").read_text()
               for case in sorted(cases.glob("w-skt-review-*"))}
    assert len(prompts) >= 5
    flat = lambda text: " ".join(text.split())
    for name, text in prompts.items():
        assert flat(review.GUIDANCE) in flat(text), name
        if "Read, Grep and Glob" in text or "allowed_tools: [Read, Grep, Glob]" in text:
            assert flat(review.SOURCE_ACP) in flat(text), name


def test_a_wrong_miss_can_be_refuted(tmp_path, monkeypatch, capsys):
    # Recorded in PR #298 round 2: a miss was filed for a "defect" that manual
    # testing then refuted, and the append-only ledger could not withdraw it.
    from skt import agent_ledger
    _git_repo(tmp_path, monkeypatch)
    agent_ledger.append({"event": "attempt", "role": "review", "attempt": "attempt-a", "rows": [], "agent_errors": []})
    for note in ("real", "not a defect"):
        assert cli.main(["agent", "miss", "review", "attempt-a", "--channel", "independent-review", "--note", note]) == 0
    assert cli.main(["agent", "dispose", "attempt-a-M2", "confirmed"]) == 2
    assert cli.main(["agent", "dispose", "attempt-a-M2", "refuted", "--note", "argparse semantics"]) == 0
    capsys.readouterr()
    assert cli.main(["agent", "findings", "--json"]) == 0
    (t,) = json.loads(capsys.readouterr().out)["totals"]
    assert t["misses"] == 1
    assert cli.main(["agent", "findings"]) == 0
    assert "NOT-MISSED attempt-a-M2" in capsys.readouterr().out


def test_braces_in_prose_after_the_review_are_not_a_second_object():
    # Live CLAUDE_haiku review of round 2 (REVIEW-uikohg99-1)
    reply = '{"findings": [], "gaps": []}\nNote: the helper returns {} for an empty f"{cart}".'
    assert review.report({"outcome": "succeeded", "response": reply, "executionId": "e"}, [])["status"] == "clean"


def test_a_succeeded_turn_with_no_reply_is_the_agents_error():
    # REVIEW-uikohg99-6: the documented rule charges an unusable reply to the agent
    for empty in (None, "", "  "):
        with pytest.raises(review.ReplyError):
            review.report({"outcome": "succeeded", "response": empty, "executionId": "e"}, [])


def test_an_agent_verb_outside_a_repository_is_a_message_not_a_traceback(tmp_path, monkeypatch, capsys):
    # Live eval, PR #298 round 2: git was unusable in the eval sandbox and
    # `skt agent dispose` died with a traceback, exit 1.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    assert cli.main(["agent", "findings"]) == 2
    assert "skt agent: git rev-parse" in capsys.readouterr().err
