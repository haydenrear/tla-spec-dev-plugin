# Migrate TLA Spec Dev to repository homes

Upgrade the operator root once. Rebuild each project's generated home
from that root. Create tickets from the rebuilt project. Use Bash. Keep the same shell for steps 2–4 and stop on errors. This covers projects
that **consume** TLA Spec Dev. For the plugin source checkout itself, see
“Working on the plugin source” in the repository README.

## 1. Preserve work before replacing any home

Close sessions writing to the home. Start with `home="$HOME/.skill-manager"`.
Repeat this check with `home="$project/.skill-manager"` before replacing
each project home. Inspect every Git checkout, including linked worktrees.

```bash
find "$home" -name .git -prune -print
```

For each result set `repo` to the directory containing that `.git` entry.
Also inspect linked units pointing outside the home.

```bash
git -C "$repo" status --short --ignored
git -C "$repo" worktree list
git -C "$repo" stash list
git -C "$repo" remote -v
git -C "$repo" fetch --all
git -C "$repo" log --oneline HEAD --branches --not --remotes
```

**Stop for local work.** Review and commit intended edits, publish them
to the unit's own repository and verify the intended remote branch contains
the commit. For example, after pushing a reviewed branch, fetch that remote
and run `git -C "$repo" branch -r --contains HEAD`. Check every local
branch you need. A push of the outer project skips the ignored home.
Save stashes, unpublished refs, local configuration and valuable ignored
files separately. Avoid publishing secrets or generated caches.

Keep a private backup outside the checkout of the home, agent settings,
plugin registrations, manifest, lockfiles and graph bindings. A copied
worktree's `.git` file can point back into a shared store. Keep that store
and verify the remote commits independently. Finish dependent tickets
before retiring their parent. Keep the backup until the smoke test passes.

## 2. Upgrade the operator root

Use a fresh terminal outside a project. Install the released bootstrap CLI
first (for example, `brew upgrade haydenrear/skill-manager/skill-manager`
for an existing Homebrew install). A plugin download alone cannot upgrade
the bootstrap. Select the actual release launcher instead of an old home's
wrapper. This example uses the unpacked user installation. Substitute
`/opt/homebrew/bin/skill-manager` for Apple Silicon Homebrew if appropriate.

```bash
set -euo pipefail
cd "$HOME"
unset CLAUDE_HOME CLAUDE_CONFIG_DIR CODEX_HOME GEMINI_HOME SKILL_MANAGER_INSTALL_DIR
root="$HOME/.skill-manager"
export SKILL_MANAGER_HOME="$root"
export SKILL_MANAGER_CLI="$HOME/.local/bin/skill-manager"
sm="$SKILL_MANAGER_CLI"
"$sm" --version
"$sm" repo list
```

For a versioned download, verify the CLI archive checksum against the
[release](https://github.com/haydenrear/tla-spec-dev-plugin/releases) before unpacking it.
Use matching plugin and CLI releases (tested with 0.31.1). Clear any
project-specific agent home overrides before changing the root. Choose
one path based on the inventory.

- **Legacy** `plugins/tla-spec-dev` only. After the preservation checks,
  run `"$sm" uninstall tla-spec-dev --keep-mcp`, then
  `"$sm" install github:haydenrear/tla-spec-dev-plugin`.
- **Missing**. Run just the install command.
- **Already a repository**. Review `"$sm" sync tla-spec-dev --dry-run --skip-mcp`
  and the projects it would affect. For a home tracking main, run
  `"$sm" sync tla-spec-dev --git-latest --skip-mcp` if an update is needed.
  Preserve explicit revision pins until their owners approve a change.

If uninstall reports a project claim, stop. Inspect the named project,
its registration and child home. Use `"$sm" project remove --help` to
review retirement of obsolete registrations. A removal plan may include
a child home. Keep live claims intact until the project is ready to move.
Never bypass a refusal by deleting locks or worktrees.

```bash
"$sm" home shims --home "$root"
"$sm" repo provision tla-spec-dev
"$sm" repo show tla-spec-dev
"$root/bin/cli/skill-manager" --version
(cd "$root/repos/tla-spec-dev" && "$root/bin/cli/skt" engine --version)
```

Check the selected release, Git revision and runner. Verify the enabled
Claude and Codex user plugin points at the new version under each agent's
`plugins/cache/skill-manager/tla-spec-dev/`. Check Gemini's `skills/skt`
link. Restart agent sessions to load new hooks. Preserve caches still
referenced by project installations.

## 3. Rebuild a consumer project

Work in the primary checkout. Set `project` to its absolute path, e.g. `project="$HOME/IdeaProjects/my-app"`. Review
`git worktree list` and repeat step 1 for the old project home. Skip
retirement on a new project. For a home already holding repositories,
scope the CLI and the agent directories to the project before release.
Use a subshell to keep the bootstrap source unchanged.

```bash
(
  cd "$project"
  test "$(pwd -P)" = "$(git rev-parse --show-toplevel)"
  test "$(pwd -P)" != "$HOME"
  test "$(git worktree list --porcelain | sed -n '1s/^worktree //p')" = "$(pwd -P)"
  if test -L .skill-manager; then echo "Inspect linked home first"; exit 1; fi
  export SKILL_MANAGER_HOME="$PWD/.skill-manager"
  export CLAUDE_HOME="$PWD/.claude" CLAUDE_CONFIG_DIR="$PWD/.claude"
  export CODEX_HOME="$PWD/.codex" GEMINI_HOME="$PWD/.gemini"
  "$sm" repo list
  "$sm" repo release tla-spec-dev --home "$SKILL_MANAGER_HOME" --dry-run
)
```

Verify the worktree, branch and home ID, then repeat the subshell with the
printed confirmation command replacing the preview. Review each named
repository separately. Managed releases require a name and
`--yes --plan DIGEST`. Stop on refusal. Never delete a registered
worktree by hand.

For the remaining generated home, move it to a **new, private backup
path outside the project**. This frees the original path for a fresh
bootstrap. Delete the retired copy only after validation. If the home
is a symlink, inspect its owner and stop before moving anything.

```bash
cd "$project"
test "$(pwd -P)" = "$(git rev-parse --show-toplevel)"
test "$(pwd -P)" != "$HOME"
test "$(git worktree list --porcelain | sed -n '1s/^worktree //p')" = "$(pwd -P)"
old="$project/.skill-manager"
if test -L "$old"; then echo "Inspect linked home first"; exit 1; fi
if test -d "$old"; then
  mkdir -p "$HOME/.local/share/skill-manager/retired"
  saved=$(mktemp -d "$HOME/.local/share/skill-manager/retired/home.XXXXXXXX")
  mv "$old" "$saved/.skill-manager"
  echo "Retained $saved"
fi
```

In `skill-project.toml`, replace the old `[plugins.tla-spec-dev]` table.
Merge the cache key into any existing table. Keep other dependencies.
For a pinned project, choose an approved revision containing
`skill-manager-repo.toml` and carry the pin forward. This example tracks main.

```toml
[repos.tla-spec-dev]
source = "github:haydenrear/tla-spec-dev-plugin"

[cache]
skill-script = "lazy"
```

Update project references from `.skill-manager/plugins/tla-spec-dev`
to `.skill-manager/repos/tla-spec-dev`, including graph provider bindings.
Ignore generated homes and agent state. Commit the reviewed manifest and
binding changes before creating a ticket, so `HEAD` includes them.

```bash
bash "$root/repos/tla-spec-dev/skills/git-issue-workflow/scripts/bootstrap-home.sh" \
  --root "$project" --source "$root" --cache skill-script=lazy

select_home() {
  cd "$1"
  export SKILL_MANAGER_HOME="$PWD/.skill-manager"
  export CLAUDE_HOME="$PWD/.claude" CLAUDE_CONFIG_DIR="$PWD/.claude"
  export CODEX_HOME="$PWD/.codex" GEMINI_HOME="$PWD/.gemini"
  export PATH="$SKILL_MANAGER_HOME/bin/cli:$PATH"
  test -x "$SKILL_MANAGER_HOME/bin/cli/skt"
  test -x "$SKILL_MANAGER_HOME/bin/cli/skill-manager"
  test "$(command -v skill-manager)" = "$SKILL_MANAGER_HOME/bin/cli/skill-manager"
  test "$(command -v skt)" = "$SKILL_MANAGER_HOME/bin/cli/skt"
}
select_home "$project"
skill-manager project resolve --project-dir "$PWD" --skip-gateway --json
```

Expect the project's own `childHome`, no held-back units, import violations
or vendored problems. Review any repairs first. For declared vendored links
use `--repair-vendored` on resolve, then repeat without it. For a Test Graph
project using the bundled SDK, rebuild the generated links in each checkout.

```bash
if test -f test_graph/provider-bindings.json; then
  provider="$SKILL_MANAGER_HOME/repos/tla-spec-dev/skills/test-graph"
  python3 "$provider/scripts/prepare-bindings.py" -R test_graph
  for part in sdk build-logic standard-nodes; do
    test "test_graph/$part" -ef "$provider/project_sdk_sources/$part"
  done
fi
```

## 4. Verify Moon from a project and a ticket

The dependency already declares Moon. No global Moon install or new
workspace in the consumer is required. Provision once in **each** new
home. A clone can inherit launchers while skipping their npm targets.

```bash
probe_moon() {
  skill-manager repo list
  skill-manager repo provision tla-spec-dev
  (cd "$SKILL_MANAGER_HOME/repos/tla-spec-dev" && skt moon run discovery:test)
}
probe_moon
parent_repo="$SKILL_MANAGER_HOME/repos/tla-spec-dev"
parent_sha=$(git -C "$parent_repo" rev-parse HEAD)
base=$(git rev-parse HEAD)
id="MOON-SMOKE-$$"
ticket="$(dirname "$project")/$id"
if test -e "$ticket" || test -L "$ticket"; then exit 1; fi
skt ticket new "$id" --base HEAD --path "$ticket" --cache skill-script=lazy
(
  select_home "$ticket"
  test "$(git rev-parse HEAD)" = "$base"
  if test "$SKILL_MANAGER_HOME" -ef "$project/.skill-manager"; then echo "Home isolation failed"; exit 1; fi
  child_repo="$SKILL_MANAGER_HOME/repos/tla-spec-dev"
  if test "$child_repo" -ef "$parent_repo"; then echo "Home isolation failed"; exit 1; fi
  test "$(git -C "$child_repo" rev-parse HEAD)" = "$parent_sha"
  probe_moon
)
```

Expect separate checkout paths, matching commits and a **cached** ticket
run with the same task hash. The project can already hit a warm root cache.
If the ticket misses, compare `skill-manager repo show tla-spec-dev` in
both homes for runner version and shared store. Check task inputs before
forcing a rebuild. Smoke-test any other required tool launchers separately,
especially those using virtual environments.

Back in the project shell, preview cleanup.

```bash
skt ticket close "$id" --dry-run
```

Review the paths, branches and home IDs. Only if they belong to this
disposable ticket, run the exact `--yes --plan` command printed by SKT.
The first plan can close only the ticket home. If the checkout remains,
repeat the preview and review the **new** plan for the checkout and
ticket branch. Never reuse the first digest. Check `git worktree list`
and rerun `probe_moon` in the parent.
If anything fails, keep the old home and preserve new edits. Release
the failed home's registered checkouts before restoring a retired legacy
home at its original path. Re-create released repository worktrees through
Skill Manager instead of restoring stale Git pointers.
