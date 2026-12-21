#!/usr/bin/env bash
# THE ONE COMMAND.
#
#   evals/run.sh                       every case
#   evals/run.sh --case catch-the-drift        one of them
#   evals/run.sh --case 'git-*' --runs 2       any claude-plugin-eval flag
#
# What it does, and why each part is here rather than in a README somebody has
# to follow by hand. Every one of the five was learned from a run that scored 0
# for a reason that was not the agent's.
#
# 1. STAGES A VIEW OF THIS CHECKOUT THAT EXCLUDES THE APPEND-ONLY RECORD.
#    `claude plugin eval` refuses a plugin directory over 20,000 entries:
#
#      a plugin directory holds more than 20000 entries to check for eval
#      directories -- point the case at a smaller plugin directory
#
#    Measured on 2.1.275 at 994f650c: this checkout is 70,741 entries, and the
#    refusal fires. It is not close. There is no ignore file, no flag and no
#    manifest key that excludes anything from that count (the traversal skips
#    `.git`, `.svn`, `.hg` and nothing else), so the only way to hand the CLI a
#    small plugin directory is to hand it a different directory. This stages
#    one, made fresh on every run so it cannot drift from what it was built
#    from.
#
#    UPDATED 2026-09-23: it is built from a COMMIT, not from the working tree.
#    Copying the tree with an exclude list staged everything `.gitignore` hides,
#    because `tar` does not read it -- 360,230 entries by then, of which
#    294,611 were `test_graph/build` and ~56,500 `examples/*/evidence`. Built
#    from `git archive HEAD`, the same checkout is 30,849, and 8,640 once
#    `specs/.history` is dropped. See "the view" below.
#
#    The previous answer was a committed symlink shim carrying one skill's
#    surface. It could not grow to the nested skills -- it named
#    `skills/spec-double-2` explicitly, and there are six -- and a committed
#    directory that has to be edited whenever a skill is added goes stale
#    silently. A staged copy carries whatever the checkout carries.
#
# 2. STAGES THE HOOKS. `evals/hooks/hooks.json` is copied to
#    `<view>/hooks/hooks.json`.
#
#    SI-16 CHANGED WHAT THAT COPY DOES, and the old wording here is retired.
#    This used to say "staging keeps the shipped plugin hookless", which was
#    true while the repository shipped no hooks. It now DOES: absorbing skt
#    lifted its two hooks to the repository root, so `hooks/hooks.json` is a
#    COMMITTED FILE and this `cp` OVERWRITES it inside the view.
#
#    That is deliberate and is left as an overwrite, not a merge. An eval run
#    must load the fixture-placing hooks and only those; merging skt's
#    SessionStart in would add a `skt status` spawn to every case and move
#    scores in a ticket that is not about evals. The consequence to know is
#    that AN EVAL RUN DOES NOT EXERCISE THE SHIPPED HOOKS -- so this suite is
#    not evidence about them. Their evidence is <home>/logs/skt/hook.log and
#    the sktHooks graph (SI-16-DF-02).
#
#    The original reason the fixture hooks stay uncommitted still stands: a
#    fixture hook's blocking exit 2 would be able to refuse somebody's ordinary
#    session. skt's two shipped hooks never exit non-zero by contract.
#
# 3. PUTS THE CHECKOUT'S CLI FIRST ON PATH. Without `evals/bin` first, the run
#    grades whichever `tla-spec-dev` the operator has installed. Measured: a
#    run's `which -a tla-spec-dev` returned the installed wrapper three times
#    and nothing else. A plugin `bin/` directory does not reach the eval's
#    PATH, and `execution.env` refuses `PATH` ("only EVAL_* keys can be set
#    from case.yaml"), so the operator's shell is the only channel -- which is
#    what this script is.
#
# 4. DERIVES `--allow-tools` FROM THE CASES IT IS ABOUT TO RUN. A tool named in
#    a case's `allowed_tools:` is still refused unless the operator ALSO grants
#    it. `--allow-tools Bash` against a case declaring `[Bash, Write, Edit]`
#    produced `not granted (missing --allow-tools grant, or a malformed
#    entry): Write, Edit` and a score of 0 -- an agent that could read the
#    program and could not write one line of the spec, reported as a failure to
#    model. A README cannot keep that in step; this reads the cases.
#
# 5. HARVESTS THE RESULTS BACK. The CLI writes its report next to the plugin,
#    which is the throwaway view, so the report would vanish with it.
#
# 6. Stage the CLI from the same Git archive as the plugin. The historical
#    toolchain.lock.toml remains available through an explicit --toolchain-ref.
set -euo pipefail

here=$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo=$(CDPATH= cd -- "$here/.." && pwd)

# A path the eval sandbox can reach. The operator's home is not one: the same
# command succeeded in an ordinary shell and failed inside a run, and
# /private/tmp is where the CLI keeps its own temporaries.
view="${SI10_VIEW:-/private/tmp/tla-spec-dev-eval-view}"

# ---------------------------------------------------------------- the view
#
# THE VIEW IS A COMMIT, NOT THE WORKING TREE.
#
# This used to `tar` the working tree with an exclude list, and the exclude list
# was the defect. `tar` does not read `.gitignore`, so every ignored byte on
# disk was staged and counted: measured 2026-09-23, the working-tree view held
# 360,230 entries against the CLI's hard 20,000 ceiling. 294,611 of those were
# `test_graph/build` and ~56,500 were `examples/*/evidence` -- run output, not
# repository content. `git status` reported ZERO untracked files in the latter,
# because every one of them is ignored. An exclude list can only ever name the
# residue somebody already tripped over; three were added that way before this.
#
# `git archive <commit>` enumerates TRACKED CONTENT AT THAT COMMIT and nothing
# else, so ignored residue cannot enter the view however much of it is on disk.
# Measured on the same checkout: 30,849 entries, and 8,640 once `specs/.history`
# is dropped -- 11,360 under the ceiling, against 360,230 before.
#
# WHY IT REFUSES A DIRTY OR UNPUSHED CHECKOUT. A score is a claim about a
# COMMIT. If the view is built from work that is uncommitted, or committed and
# unpushed, then nobody else can reconstruct what was graded and the run record
# names a sha that does not contain what ran. The refusal is overridable with
# SI10_ALLOW_DIRTY=1, which says so loudly in the output and in the record,
# because iterating on a case locally is a real thing to want -- but it is never
# the default and never silent.
echo "eval: staging a plugin view of $repo"

# "Unpushed" asks whether ANYBODY ELSE CAN FETCH THIS COMMIT, which is not the
# same as whether it is on this branch's configured upstream. Measured
# 2026-09-23: this branch's `@{u}` is `origin/epic/self-improvement-substrate`
# in the ARCHIVED tla-spec-dev repository, while delivery happens on
# `tla-spec-dev-plugin/main`. Checking `@{u}..` therefore reported 13 unpushed
# commits for a tip that was published and fetchable -- refusing a run that
# should have been allowed, for a reason that was about remote bookkeeping
# rather than reproducibility.
#
# `git branch -r --contains HEAD` answers the question directly: it lists every
# remote-tracking ref that already contains this commit. Empty means no remote
# has it and the sha in the record names something only this disk holds.
dirty=$(git -C "$repo" status --porcelain 2>/dev/null)
on_remote=$(git -C "$repo" branch -r --contains HEAD 2>/dev/null | sed 's/^[ *]*//' | grep -v '^$' || true)
if [ -n "$on_remote" ]; then
    unpushed=""
else
    unpushed=$(git -C "$repo" log --oneline -10 "$(git -C "$repo" rev-parse HEAD)" --not --remotes 2>/dev/null || true)
fi
if [ -n "$dirty" ] || [ -n "$unpushed" ]; then
    if [ "${SI10_ALLOW_DIRTY:-0}" = "1" ]; then
        echo "eval: WARNING -- SI10_ALLOW_DIRTY=1. The view is built from HEAD, so"
        echo "eval:            uncommitted work is NOT in it and unpushed commits are"
        echo "eval:            not reachable by anyone else. This score is not"
        echo "eval:            reproducible from the recorded sha."
        [ -n "$dirty" ]    && echo "eval:            uncommitted: $(printf '%s' "$dirty" | wc -l | tr -d ' ') path(s)"
        [ -n "$unpushed" ] && echo "eval:            on no remote: $(printf '%s' "$unpushed" | wc -l | tr -d ' ') commit(s) only this disk holds"
    else
        echo "eval: REFUSING -- a score is a claim about a commit, and this checkout" >&2
        echo "eval:   does not match one that anybody else can fetch." >&2
        [ -n "$dirty" ] && {
            echo "eval:   uncommitted changes:" >&2
            printf '%s\n' "$dirty" | sed 's/^/eval:     /' >&2
        }
        [ -n "$unpushed" ] && {
            echo "eval:   this commit is on NO remote -- nobody else can fetch it:" >&2
            printf '%s\n' "$unpushed" | sed 's/^/eval:     /' >&2
        }
        echo "eval:   fix: commit and push, or re-run with SI10_ALLOW_DIRTY=1 to grade" >&2
        echo "eval:        HEAD anyway and have the record say the score is not" >&2
        echo "eval:        reproducible." >&2
        exit 1
    fi
fi

view_commit=$(git -C "$repo" rev-parse HEAD)
echo "eval: the view is commit $view_commit"
rm -rf "$view"
mkdir -p "$view"
# Exclude closed plugin history at the source. Keep the embedded engine intact.
git -C "$repo" archive "$view_commit" ':!specs/.history' | tar -xf - -C "$view"

# Keep engine history, reports and its sandbox probe outside plugin discovery.
engine_cache=$(mktemp -d "${TMPDIR:-/tmp}/tla-eval-engine.XXXXXXXX")
trap 'rm -rf "$engine_cache"' EXIT
mv "$view/engine/skill-manager" "$engine_cache/skill-manager"

entries=$(find "$view" | wc -l | tr -d ' ')
echo "eval: the view holds $entries entries (the limit is 20000)"
if [ "$entries" -ge 20000 ]; then
    # WARN, NEVER REFUSE. The run that follows will fail with the CLI's own
    # message, which is more informative than anything this script could say;
    # what this line adds is where the entries went.
    echo "eval: WARNING -- the view is over the 20000-entry limit and the run below will be refused."
    echo "eval:            the biggest directories in it are:"
    (cd "$view" && for d in */ .[!.]*/; do [ -d "$d" ] && echo "  $(find "$d" | wc -l | tr -d ' ') $d"; done | sort -rn | head -5) || true
fi

mkdir -p "$view/hooks"
cp "$here/hooks/hooks.json" "$view/hooks/hooks.json"

# ------------------------------------------------------------- the grant
# Read the cases this invocation will actually run, and grant exactly the gated
# tools they declare. `--case` is a glob, so the filter here is the same glob.
#
# SI-21: `--case` is REPEATABLE, and this used to keep only the last one. Every
# `--case` was still appended to `args` and passed to the CLI, so a three-case
# invocation ran three cases and derived its grant from ONE of them -- and a
# short grant is scored 0.00 and reported as a skill failure, which is the exact
# defect lib/grant.py was written to prevent. Measured: `--case A --case B
# --case C` printed `cases selected: C`. Now every glob is collected and a case
# matching ANY of them is selected.
case_globs=()
toolchain_ref=''
baseline_ref=''
args=()
while [ $# -gt 0 ]; do
    case "$1" in
        --case) case_globs+=("${2:-*}"); shift 2 ;;
        --case=*) case_globs+=("${1#--case=}"); shift ;;
        # CONSUMED HERE, NOT PASSED ON: `claude plugin eval` has no such flag,
        # and passing it through would fail the run with an unknown-option error
        # that says nothing about toolchains.
        --toolchain-ref) toolchain_ref="${2:-}"; shift 2 ;;
        --baseline-ref) baseline_ref="${2:-}"; shift 2 ;;
        --baseline-ref=*) baseline_ref="${1#--baseline-ref=}"; shift ;;
        --toolchain-ref=*) toolchain_ref="${1#--toolchain-ref=}"; shift ;;
        *) args+=("$1"); shift ;;
    esac
done

[ ${#case_globs[@]} -eq 0 ] && case_globs=('*')
# `case_glob` is kept for the messages below, which speak about a single
# selection. `all_cases` is the honest test for "the whole suite": exactly one
# glob, and it is `*`. Three explicit --case flags are not a full-suite run.
case_glob="${case_globs[0]}"
if [ ${#case_globs[@]} -eq 1 ] && [ "${case_globs[0]}" = '*' ]; then
    all_cases=1
else
    all_cases=0
fi
[ ${#case_globs[@]} -gt 1 ] && case_glob="${case_globs[*]}"

grant=$(python3 "$here/lib/grant.py" "$view" "${case_globs[@]}") || grant=""

# SI-21: a `type: regex` grader is compiled by the harness's JavaScript engine.
# Three of mine used Python inline flags `(?is)`, every grader in the case threw
# at scoring time, and the case came back 0.00 -- a red row with a score, not an
# error, and billed. This says so BEFORE the money is spent. It never refuses
# (GOAL-no-new-gates) and `|| true` keeps its own failure off the run.
python3 "$here/lib/check_graders.py" "$view" || true

# #389 (SI-22-DF-08): an unparseable `case.yaml` drops out of the corpus
# SILENTLY -- the runner prints one unnamed line mid-run and the totals look
# normal, so 57 of 58 reads exactly like 58 of 58. It already cost this repo a
# case that had been measured at 1.00 and then broken by its own ticket's last
# commit, merged without anyone noticing. Parsing costs nothing and needs no
# billing. It never refuses (GOAL-no-new-gates) and `|| true` keeps its own
# failure off the run.
python3 "$here/lib/check_cases_parse.py" "$view" || true

if [ -n "$grant" ]; then
    echo "eval: granting $grant (derived from the cases' allowed_tools)"
    # shellcheck disable=SC2206
    grant_args=(--allow-tools $grant)
else
    grant_args=()
fi

# A Bash-granted run needs a scratch HOME on a machine with Docker Desktop: the
# sandbox refuses while `~/.docker` holds a symlink, and `~/.docker` here holds
# 18 of Docker's own CLI shims. Overriding HOME fixes the sandbox and breaks
# authentication, because the login credential is in the keychain and the
# keychain path is HOME-relative -- so the home has to symlink
# `Library/Keychains`. evals/README.md builds one in six lines. It is not built
# here: it copies a credential file and links a keychain, which is the
# operator's call to make, once, rather than something a run script does behind
# them.
if [[ " $grant " == *" Bash "* ]] && [ -z "${EVAL_HOME:-}" ]; then
    echo "eval: NOTE -- a Bash-granted case may need EVAL_HOME (see evals/README.md, 'The home')."
fi

# --------------------------------------------------------- the toolchain pin
record_dir="$repo/evals/results/toolchain"
mkdir -p "$record_dir" "$view/toolchain"
record="$record_dir/$(date -u +%Y%m%dT%H%M%SZ).json"
ref="${toolchain_ref:-${SI14_TOOLCHAIN_REF:-}}"
if [ -n "$ref" ]; then
    echo "eval: explicit legacy CLI override $ref"
    python3 "$here/lib/toolchain.py" materialise --ref "$ref" --check-drift \
        --stage-into "$view" --record "$record"
else
    echo "eval: using the embedded CLI from $view_commit"
    export SI14_TOOLCHAIN_CACHE="$engine_cache"
    python3 "$here/lib/stage_engine.py" "$engine_cache" "$view_commit" "$record"
fi
cp "$record" "$view/toolchain/RECORD.json"
for unit_name in skt skill-manager unit-authoring; do
    [ -d "$view/skills/$unit_name" ] || { echo "Missing skill $unit_name" >&2; exit 1; }
done

# The entry count above was taken BEFORE the toolchain was staged, so re-check:
# a view that crosses 20,000 is refused by the CLI with a message about plugin
# directory size, which reads as a repository problem rather than as this.
# STAGE THE uv CACHE INTO THE VIEW, so the hook needs no environment at all.
# Four attempts failed because the cache kept being addressed through something
# the SessionStart hook cannot see: run.sh's exported UV_CACHE_DIR (the agent's
# sandbox does not inherit it), $HOME in a hook (that is the operator's), and
# SI10_CHECKOUT (not visible either -- the guard fell through printing neither
# success nor its own warning, which is how two runs looked identical).
#
# The view is the one thing place.sh can always resolve, from its own location.
# 126 entries against a 20,000 ceiling and ~8,700 already used, so it costs
# nothing to carry.

# THE BASELINE ARM (MRC-20). `--baseline-ref <ref>` swaps the view's SKILL
# SURFACE for another commit's and leaves the cases alone, so one set of cases
# runs against two sets of skills and the difference is the skills.
#
#   evals/run.sh --case 'w-mr-*'                               the treatment arm
#   evals/run.sh --case 'w-mr-*' --baseline-ref origin/main    the baseline arm
#
# `--ablation with-without` is not this, and cannot stand in for it: its second
# arm loads NO plugin, so the SessionStart hook that places every fixture does
# not fire and the baseline is handed an empty workspace (see the README). The
# arm here keeps the plugin, its hooks and its cases, and replaces `skills/`
# and the two shipped skt hooks with the ref's. A skill the ref does not have
# is ABSENT from the view, which is the point: on `origin/main` there is no
# `mono-repo` skill.
#
# What it does NOT swap, said here because a score would otherwise claim it:
#   * `evals/bin/skt` execs the CHECKOUT's skt, not the view's. The `w-mr-*`
#     cases hand over recordings and a run's skt has no home to report on, so
#     nothing they grade depends on it; a case that runs skt for real would.
#   * the skill-manager CLI is whatever the toolchain pin (or
#     `--toolchain-ref`) names, in both arms.
arm='treatment'
if [ -n "$baseline_ref" ]; then
    baseline_sha=$(git -C "$repo" rev-parse --verify "$baseline_ref^{commit}" 2>/dev/null) || {
        echo "eval: REFUSING -- --baseline-ref $baseline_ref is not a commit in $repo (git fetch?)" >&2
        exit 1
    }
    rm -rf "$view/skills" "$view/hooks/skt-session-start.sh" "$view/hooks/skt-post-tool.sh"
    git -C "$repo" archive "$baseline_sha" skills hooks/skt-session-start.sh hooks/skt-post-tool.sh \
        | tar -xf - -C "$view"
    arm="baseline@$baseline_sha"
    echo "eval: BASELINE ARM -- skills/ and the skt hooks are $baseline_ref ($baseline_sha);"
    echo "eval:   the cases, graders and fixture hooks are still $view_commit."
    echo "eval:   skills in the view: $(ls "$view/skills" | tr '\n' ' ')"
fi
mkdir -p "$view/toolchain"
printf '%s\n' "$arm" > "$view/toolchain/ARM"

# The eval plugin view is a Git archive. Its untracked home is absent,
# and the hook sees a sealed HOME. Stage only the compiler used by SANY/TLC.
for compiler in "${TLA2TOOLS_JAR:-}" "$repo/.skill-manager/bin/cli/.spec-double-compiler/tla2tools.jar" \
        "${SKILL_MANAGER_HOME:-$HOME/.skill-manager}/bin/cli/.spec-double-compiler/tla2tools.jar"; do
    [ -f "$compiler" ] || continue
    mkdir -p "$view/toolchain"
    cp "$compiler" "$view/toolchain/tla2tools.jar"
    echo "eval: staged tla2tools.jar for model checks"
    break
done

entries_after=$(find "$view" | wc -l | tr -d ' ')
echo "eval: the view holds $entries_after entries after staging the toolchain"
if [ "$entries_after" -ge 20000 ]; then
    echo "eval: WARNING -- staging the toolchain pushed the view over the 20000-entry limit."
fi

export SI10_CHECKOUT="$repo"
eval_bin="$repo/evals/bin"
if [ -z "$ref" ]; then eval_bin="$engine_cache/bin:$eval_bin"; fi
# The macOS /usr/bin/git dispatcher can fail in a read-only eval sandbox.
if command -v xcrun >/dev/null && native_git=$(xcrun --find git 2>/dev/null); then
    mkdir -p "$engine_cache/git-bin"
    # The sandbox can execute native Git, but a PATH search can skip a
    # symlink whose target metadata it cannot read. Use a local executable.
    python3 - "$native_git" "$engine_cache/git-bin/git" <<'PYTHON'
import shlex, sys
from pathlib import Path
git = Path(sys.argv[2])
with git.open("x") as wrapper:
    wrapper.write('#!/bin/sh\nexec ' + shlex.quote(sys.argv[1]) + ' "$@"\n')
git.chmod(0o755)
PYTHON
    cp "$engine_cache/git-bin/git" "$view/toolchain/git"
    eval_bin="$eval_bin:$engine_cache/git-bin"
fi
export PATH="$eval_bin:$PATH"
# Bash can reset PATH after the runner starts. Pass only our controlled prefix
# to the SessionStart hook, keeping the rest of the agent environment intact.
printf '%s\n' "$eval_bin" > "$view/toolchain/path-prefix"
# Resolve the trusted data parsers before entering a network-free eval home.
uv run --no-project --python '>=3.11' --with pyyaml python -I -c \
    'import sys, tomllib, yaml; print(sys.executable)' > "$view/toolchain/state-python"
export CLAUDE_CODE_WALNUT_SPIRE=1

# --------------------------------------------- the skill scripts' dependencies
#
# EA-DF-15, resolved. Every script under `skills/` with a `# /// script` header
# runs via `uv run --script`, which resolves dependencies at INVOCATION time.
# A sandboxed run has no network, so uv reaches for pypi.org, is denied, and the
# script never starts -- the run scores anyway, and a plausible number comes out.
#
# THE ANSWER IS WHEELS, NOT A CACHE, and that cost five wrong attempts to learn:
# a uv cache is not relocatable (its environments are keyed to the path they were
# built at), and four different ways of naming a cache to the agent all failed
# because the agent's sandbox inherits neither the runner's environment nor its
# HOME. What works is a FILE in the agent's own home, written by place.sh, and
# wheels it can point at.
#
# `setup-eval-home.sh` downloads them. This stages them where place.sh can find
# them -- the view, which is the one path a hook can always resolve.
if [ -d "$repo/.toolchain/uv-wheels" ]; then
    rm -rf "$view/.uv-wheels"
    cp -R "$repo/.toolchain/uv-wheels" "$view/.uv-wheels" 2>/dev/null \
        && echo "eval: staged $(ls "$view/.uv-wheels" | wc -l | tr -d ' ') wheel(s) into the view for offline uv"
else
    echo 'eval: WARNING -- no offline uv wheels; any `uv run --script` skill script' >&2
    echo 'eval:   will fail in the sandbox. Build them: evals/setup-eval-home.sh' >&2
fi

# ------------------------------------------- the orientation hook's interpreter
#
# EA-DF-14. skt's SessionStart hook is what tells a session `next  skt check`,
# and it resolves skt through a python of at least 3.11. macOS ships 3.9.6 at
# /usr/bin/python3, which the gate REJECTS, and the hook then exits 0 with no
# output -- deliberately, because "a broken orientation hook must not break the
# session it orients". The cost is that a session on a stock macOS PATH gets NO
# orientation and no sign that any was attempted.
#
# Measured here: both SessionStart hooks fired, place.sh returned 1098 bytes and
# skt's returned ZERO, and the agent then spent nine Bash calls rediscovering
# what the hook would have handed it in one line.
#
# `pick_python` honours SKT_PYTHON before it scans PATH, so this names an
# interpreter rather than reordering PATH for the whole run.
if [ -z "${SKT_PYTHON:-}" ]; then
    for _c in python3.14 python3.13 python3.12 python3.11; do
        _p=$(command -v "$_c" 2>/dev/null) || continue
        SKT_PYTHON="$_p"; break
    done
fi
if [ -n "${SKT_PYTHON:-}" ]; then
    export SKT_PYTHON
    echo "eval: SKT_PYTHON=$SKT_PYTHON (the orientation hook needs >= 3.11; the system python3 is 3.9)"
else
    echo 'eval: WARNING -- no python >= 3.11 found, so skt SessionStart will inject nothing' >&2
    echo 'eval:   and every case grades an agent with no orientation. Not refusing.' >&2
fi
# THE SCRATCH HOME, FOUND RATHER THAN DEMANDED. `evals/setup-eval-home.sh`
# builds one at .toolchain/evalhome and everything about why it is needed is
# documented there. Using it when it exists means a future run needs no
# incantation and nobody rediscovers the Docker refusal at the cost of a
# confusing 0.00 -- which has now happened twice.
#
# IT LIVES OUTSIDE THE CHECKOUT. It holds symlinks into the operator's home, so
# inside the repository anything that copies the checkout and dereferences links
# copies the operator's home too -- measured on 2026-09-25 as a 57 GB fixture
# directory that filled a 926 GB disk and errored both skt graphs. See
# setup-eval-home.sh.
: "${EVAL_HOME:=${XDG_STATE_HOME:-$HOME/.local/state}/tla-spec-dev/evalhome}"
if [ -d "$EVAL_HOME" ]; then
    export HOME="$EVAL_HOME"
    echo "eval: HOME -> $EVAL_HOME (scratch home; see evals/setup-eval-home.sh)"
else
    echo 'eval: NOTE -- no scratch eval home. On a machine with Docker Desktop the' >&2
    echo 'eval:   Bash sandbox refuses every Bash-granting case (60 of 64) with a' >&2
    echo 'eval:   credential-store message that reads like a broken substrate.' >&2
    echo 'eval:   Build one once:  evals/setup-eval-home.sh' >&2
fi

# --------------------------------------------- the CLI's interpreter and cache
#
# WHY A skill-manager CASE COULD NOT REACH skill-manager. The CLI is
# `jbang SkillManager.java`, and SkillManager.java declares `//JAVA 21+`. jbang
# looks for a JDK under the CURRENT HOME, and a sandboxed run's HOME is a fresh
# ephemeral directory, so it found none, decided it had to fetch one, and asked
# api.foojay.io for JDK 17. The sandbox has no network. The agent reported it
# exactly: "it doesn't start here. It tries to download JDK 17, and the sandbox
# blocks that request."
#
# Every skill-manager case in this lane was therefore grading an agent that
# could not run skill-manager. That is an instrument failing in the direction
# this project says it may not: the run still scores.
#
# THE FIX IS NOT TO OPEN THE NETWORK. This machine already carries twelve JDKs;
# nothing needed downloading, only finding. Pointing jbang at one removes the
# request instead of permitting it, which is both the smaller change and the
# stronger isolation -- the sandbox keeps no network at all.
#
# JBANG_DIR is the other half, and it is what keeps this isolated. Left unset,
# jbang reads and WRITES the operator's ~/.jbang: an eval run would mutate a
# directory outside the repository, and its contents would differ between
# machines and between runs. Pinned here to `.toolchain/jbang`, beside the
# pinned checkout it serves, gitignored, and reproducible by deleting it.
#
# The cache is primed HERE, operator-side, before the sandbox starts -- the
# dependency fetch is a real download and it happens once, outside the run,
# under the operator's own network. A sandboxed run then needs nothing.
#
# NOTHING HERE REFUSES. No JDK, or a priming failure, warns on one line and
# carries on: the non-skill-manager cases do not need any of it, and an eval
# that blocks is a gate wearing a lab coat.
if [ -z "${JAVA_HOME:-}" ] || [ ! -x "${JAVA_HOME:-}/bin/java" ]; then
    if [ -x /usr/libexec/java_home ]; then
        JAVA_HOME=$(/usr/libexec/java_home -v 21 2>/dev/null || /usr/libexec/java_home 2>/dev/null || true)
    fi
fi
if [ -n "${JAVA_HOME:-}" ] && [ -x "$JAVA_HOME/bin/java" ]; then
    export JAVA_HOME
    export JBANG_DIR="${JBANG_DIR:-$repo/.toolchain/jbang}"
    mkdir -p "$JBANG_DIR"
    echo "eval: java -- $("$JAVA_HOME/bin/java" -version 2>&1 | head -1)"
    echo "eval:   JAVA_HOME=$JAVA_HOME"
    echo "eval:   JBANG_DIR=$JBANG_DIR (isolated; the operator's ~/.jbang is untouched)"
    # Prime it. `--version` is the cheapest call that resolves every dependency
    # and builds the jar, and it prints the CLI's own account of which commit it
    # is, which is the line a run record wants anyway.
    if sm_version=$(skill-manager --version 2>/dev/null | head -1); then
        echo "eval:   the CLI starts: $sm_version"
    else
        echo "eval:   WARNING -- skill-manager did not start even with a JDK; skill-manager" >&2
        echo "eval:   cases will grade an agent that cannot run it. Not refusing." >&2
    fi
else
    echo 'eval: WARNING -- no JDK 21+ found, so skill-manager cannot start and any' >&2
    echo "eval:   skill-manager case grades an agent that cannot run it. Not refusing." >&2
fi

echo "eval: running"
set +e
# `${arr[@]+"${arr[@]}"}` FOR BOTH ARRAYS. macOS ships bash 3.2.57, where an
# EMPTY array expanded under `set -u` is an "unbound variable" error. This was a
# latent defect here before SI-14 and it fired the moment a run selected no
# cases -- `--case` with a typo in it, say:
#
#   evals/run.sh: line 250: grant_args[@]: unbound variable
#
# which reads as a broken runner rather than as "that glob matched nothing".
# A real home exceeds plugin discovery limits. Exercise only fixed, trusted
# lifecycle operations before the paid run. No transcript is ever executed.
if [ -z "$ref" ] && [ -z "$baseline_ref" ]; then
    python3 -I "$here/lib/home_controls.py" "$repo" "$engine_cache/bin/skill-manager" \
        "$engine_cache/skill-manager" "$view/toolchain/home-controls.json" "${case_globs[@]}" ||
        echo "eval: UNDECIDED home controls failed, see the command above" >&2
fi

# ONE INVOCATION PER SELECTOR (SI-21). `claude plugin eval` honours only the
# LAST `--case` it is given: a run passing four of them printed one table with
# one case in it. This script used to append every `--case` to `args` and hand
# them all over, so `--case A --case B` silently ran B and dropped A -- the
# selector was accepted, acknowledged, and discarded. Looping here makes what
# runs match what was asked for and what the selection line above reports.
#
# Only this call is in the loop. Staging the view and materialising the
# toolchain are done once, above, because they are expensive and identical
# across selectors.
status=0
for _sel in "${case_globs[@]}"; do
    _sel_args=()
    # A bare `*` is "the whole suite", which the CLI expresses by being passed
    # no --case at all.
    [ "$_sel" = '*' ] || _sel_args=(--case "$_sel")
    claude plugin eval "$view" \
        --ablation none \
        --runs 1 \
        --trust-plugin \
        ${grant_args[@]+"${grant_args[@]}"} \
        ${_sel_args[@]+"${_sel_args[@]}"} \
        ${args[@]+"${args[@]}"}
    _rc=$?
    # Keep the FIRST non-zero: a later green selector must not erase an earlier
    # red one.
    [ "$_rc" -ne 0 ] && [ "$status" -eq 0 ] && status=$_rc
done
set -e

python3 "$here/lib/undecided.py" "$view" "${case_globs[@]}" || true

# -------------------------------------------------------------- harvest
# Which arm a result belongs to is written INTO each result directory, so a
# harvested score cannot be read as the other arm's.
for _r in "$view"/evals/results/*/; do
    [ -d "$_r" ] && printf '%s\n' "$arm" > "$_r/ARM"
done

if [ -d "$view/evals/results" ]; then
    mkdir -p "$repo/evals/results"
    cp -R "$view/evals/results/." "$repo/evals/results/" 2>/dev/null || true
    echo "eval: results harvested into $repo/evals/results"
fi
exit "$status"
