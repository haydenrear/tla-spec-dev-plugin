import subprocess
from wta.cli import execute


def test_project_creation_and_confirmed_retirement(tmp_path):
    repo, path = tmp_path / "project", tmp_path / "ticket"
    subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
    def git(*args):
        return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()
    git("-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "--allow-empty", "-qm", "base")
    args = ["add-project", "--store", str(repo), "--path", str(path), "--from", "main", "--branch"]
    for bad in ("home/x/main", "-b", "../bad"):
        assert execute(args + [bad])[0].findings and not path.exists()
    result, _ = execute(args + ["feature/MRC-35"])
    assert result.result.get("head") == git("rev-parse", "main"), result
    assert execute(args + ["another"])[0].findings
    close = ["close-out", "--worktree", str(path)]
    preview, _ = execute(close)
    assert path.is_dir() and preview.result["plan"]
    (path / "operator.txt").write_text("save this")
    assert execute(close + ["--yes", "--plan", preview.result["plan"]])[0].findings
    assert (path / "operator.txt").read_text() == "save this"
    fresh, _ = execute(close)
    done, _ = execute(close + ["--yes", "--plan", fresh.result["plan"]])
    assert not path.exists(), done
    assert "feature/MRC-35" not in git("branch", "--list")


def test_direct_operator_file_invalidates_home_confirmation(tmp_path):
    home = tmp_path / ".skill-manager"
    home.mkdir()
    args = ["close-out", "--home", str(home)]
    first, _ = execute(args)
    note = home / "operator.txt"
    note.write_text("first")
    for previous, content in ((first, "first"), (execute(args)[0], "other")):
        note.write_text(content)
        refused, _ = execute(args + ["--yes", "--plan", previous.result["plan"]])
        assert refused.findings and note.read_text() == content
        assert "WTA-PLAN-CHANGED" in str(refused.findings)
    fresh, _ = execute(args)
    assert str(note) in str(fresh.result["notes"])
    execute(args + ["--yes", "--plan", fresh.result["plan"]])
    assert not home.exists()


def test_migrate_keeps_local_refs_and_announces_original_without_moving_edits(tmp_path):
    clone = tmp_path / "original"
    remote = tmp_path / "remote.git"
    home = tmp_path / "home"
    home.mkdir()
    def git(repo, *args):
        return subprocess.check_output(["git", "-C", repo, "-c", "user.name=test",
            "-c", "user.email=t@example.invalid", *args], text=True).strip()
    git(tmp_path, "init", "-q", "-b", "main", clone)
    git(clone, "commit", "-qm", "root", "--allow-empty")
    git(tmp_path, "clone", "-q", "--bare", clone, remote)
    git(clone, "remote", "add", "origin", remote)
    git(clone, "switch", "-qc", "local-only")
    git(clone, "commit", "-qm", "local", "--allow-empty")
    tip = git(clone, "rev-parse", "HEAD")
    git(clone, "switch", "-q", "main")
    (clone / "operator.txt").write_text("keep me")
    args = ["add", "--shared", "--store-root", str(tmp_path / "stores"), "--url", str(remote),
            "--home", str(home), "--home-id", "root", "--path", str(home / "unit"), "--import-clone", str(clone)]
    report, _ = execute(args)
    assert not report.findings, report
    result = report.result
    assert git(result["store"], "rev-parse", result["import_refs"] + "/heads/local-only") == tip
    assert git(home / "unit", "rev-parse", "HEAD") == git(clone, "rev-parse", "HEAD")
    assert result["release"]["plan"] and "operator.txt" in str(result["release"])
    assert (clone / "operator.txt").read_text() == "keep me"
    assert execute(args)[0].findings


def test_plain_directory_import_is_a_snapshot(tmp_path):
    src, home = tmp_path / "src", tmp_path / "home"
    src.mkdir()
    home.mkdir()
    (src / ".gitignore").write_text("ignored.txt\n")
    (src / "ignored.txt").write_text("original")
    dest = home / "skills" / "alpha"
    args = ["add", "--local-dir", str(src), "--store-root", str(tmp_path / "stores"),
            "--home-id", "root", "--home", str(home), "--path", str(dest)]
    result, _ = execute(args)
    assert result.result.get("head"), result
    assert (dest / ".git").is_file() and not (src / ".git").exists()
    sync = ["sync-local", "--source", str(src), "--checkout", str(dest)]
    (src / "new.txt").write_text("updated")
    before = (dest / ".git").read_bytes()
    outcome, _ = execute(sync)
    assert outcome.result.get("head"), outcome
    assert (dest / "new.txt").read_text() == "updated" and (dest / ".git").read_bytes() == before
    (dest / "ignored.txt").write_text("local edit")
    assert execute(sync)[0].findings
    assert (src / "ignored.txt").read_text() == "original"
    assert execute(args)[0].findings
    assert (dest / "ignored.txt").read_text() == "local edit"


def test_add_project_resolves_head_from_each_linked_parent(tmp_path):
    main = tmp_path / "main"
    subprocess.run(["git", "init", "-q", "-b", "main", main], check=True)

    def git(root, *args):
        return subprocess.check_output(["git", "-C", root, *args], text=True).strip()

    git(main, "config", "user.email", "test@example.invalid")
    git(main, "config", "user.name", "test")
    git(main, "commit", "--allow-empty", "-qm", "primary")
    original = git(main, "rev-parse", "HEAD")
    parent = tmp_path / "epic"
    git(main, "worktree", "add", "-qb", "epic", str(parent))
    for name in ("ticket", "subticket"):
        git(parent, "commit", "--allow-empty", "-qm", f"before {name}")
        expected = git(parent, "rev-parse", "HEAD")
        child = tmp_path / name
        result, _ = execute(["add-project", "--store", str(parent), "--path", str(child),
                             "--from", "HEAD", "--branch", f"feature/{name}"])
        assert result.result.get("head") == expected, result
        assert git(child, "rev-parse", "HEAD") == expected
        assert git(main, "rev-parse", "HEAD") == original
        parent = child
