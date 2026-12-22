"""Recognize the legacy home custody verdict before removing a checkout."""


def permits_removal(doc: object) -> bool:
    # WTA returns zero for a successful announcement, even with edits.
    # Older home gates supplied blocker lists without a boolean.
    if not isinstance(doc, dict) or "wta" in doc or "outcome" in doc:
        return False
    if doc.get("error") or doc.get("exitCode", 0) != 0:
        return False
    if any(doc.get(key, True) is not True for key in ("safe", "clean")):
        return False
    repos = doc.get("repos", [])
    return (
        ("safe" in doc or "clean" in doc or "blockers" in doc)
        and doc.get("blockers", []) == []
        and doc.get("trees", []) == []
        and isinstance(repos, list)
        and all(isinstance(repo, dict) and repo.get("blocked") is False for repo in repos)
    )
