"""The store shares objects. Each checkout owns its sparse patterns."""
import pytest

from .gitworld import W, g, run, scratch_env  # noqa: F401


def add(w, name, *args):
    return run(["add", "--store", str(w.store), "--url", w.remote.as_uri(),
                "--home-id", name, "--home", str(w.home(name)),
                "--path", str(w.checkout(name)), *args])


def test_sparse_checkout_and_full_sibling(tmp_path):
    w = W(tmp_path)
    g(w.remote, "config", "uploadpack.allowFilter", "true")
    sparse = w.checkout("partial")
    result = add(w, "partial", "--shared", "--exclude-path", "README.md")
    assert result["outcome"] == "ok", result
    assert not (sparse / "README.md").exists()
    assert (sparse / ".gitignore").is_file()
    assert not g(sparse, "status", "--porcelain")
    assert any(line.startswith("?") for line in g(sparse, "rev-list", "--objects", "--missing=print", "--all").splitlines())
    child = w.checkout("child")
    result = run(["add", "--shared", "--store", str(sparse), "--parent-checkout", str(sparse),
                  "--home-id", "child", "--home", str(w.home("child")), "--path", str(child),
                  "--exclude-path", "README.md"])
    assert result["outcome"] == "ok", result
    assert not (child / "README.md").exists()
    assert (child / ".gitignore").is_file()
    assert add(w, "full")["outcome"] == "ok"
    assert (w.checkout("full") / "README.md").is_file()
    assert not (sparse / "README.md").exists()
    assert g(sparse, "show", "HEAD:README.md").endswith("B")


@pytest.mark.parametrize("path", ["", "/abs", "../other", "a/*", "a\\b", ".git", "x\ny"])
def test_invalid_exclusion_refused_before_fetch(tmp_path, path):
    w = W(tmp_path)
    result = add(w, "invalid", "--exclude-path", path)
    assert result["cases"][0]["id"] == "WTA-USAGE-INVALID"
    assert not w.store.exists()
    assert not w.checkout("invalid").exists()
