///usr/bin/env jbang "$0" "$@" ; exit $?
//SOURCES ../../sdk/java/src/main/java/com/hayden/testgraphsdk/sdk/*.java
//SOURCES ../lib/SmEnv.java

import com.hayden.testgraphsdk.sdk.Node;
import com.hayden.testgraphsdk.sdk.NodeContext;
import com.hayden.testgraphsdk.sdk.NodeResult;
import com.hayden.testgraphsdk.sdk.NodeSpec;
import com.hayden.testgraphsdk.sdk.ProcessRecord;
import com.hayden.testgraphsdk.sdk.Procs;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;

/**
 * A child checkout keeps the consumer's relative links to the provider in
 * that same home. Sync a real upstream link change, check the recorded and
 * actual revisions, repeat, and check refusal over an agent's own edit.
 */
public class ScaffoldTreeDoesNotStrandTheBaseline {

    static final NodeSpec SPEC = NodeSpec.of("sync.settles.scaffold.tree.does.not.strand.baseline")
            .kind(NodeSpec.Kind.ASSERTION)
            .tags("sync", "home", "child-home", "rederivable", "his-4")
            .timeout("900s");

    /** The unit under test. Named for what it carries, not for what breaks. */
    private static final String UNIT = "scaffolded-unit";

    /** Sibling provider in each home. */
    private static final String PROVIDER = "scaffold-provider";

    /** Relative SDK link emitted by the scaffolder. */
    private static final String SCAFFOLD_DIR = "test_graph/build-logic";

    /** Upstream changes this tracked link to a second provider directory. */
    private static final String OPEN_LINK = "shared-docs";

    public static void main(String[] args) {
        Node.run(args, SPEC, ctx -> {
            try {
                return check(ctx);
            } catch (IOException | InterruptedException e) {
                return NodeResult.error(SPEC.id(), e);
            }
        });
    }

    private static NodeResult check(NodeContext ctx) throws IOException, InterruptedException {
        Path scratch = Files.createTempDirectory("sync-settles-");
        Path home = scratch.resolve("home");
        Files.createDirectories(home);

        Path provider = scaffoldProvider(scratch);
        Path work = scaffoldUnit(scratch, provider);
        Path bare = scratch.resolve(UNIT + ".git");

        List<String> failures = new ArrayList<>();

        // 1. Install BOTH units into a root home. The provider is what the
        //    consumer's store links point at, so it has to be in the store for
        //    the materializer to recognise them as store links at all.
        ProcessRecord installProvider = sm(ctx, "install-provider", home, "install",
                provider.toString(), "--yes");
        ProcessRecord install = sm(ctx, "install", home, "install", "git+file://" + bare, "--yes");
        if (installProvider.exitCode() != 0 || install.exitCode() != 0) {
            return NodeResult.fail(SPEC.id(),
                    "fixture install failed (provider exit " + installProvider.exitCode()
                            + ", unit exit " + install.exitCode() + ") — the node proves nothing "
                            + "about sync if the subject was never installed");
        }

        // Resolve both checkouts through the public project command.
        Path project = scratch.resolve("project");
        Files.createDirectories(project);
        Files.writeString(project.resolve("skill-project.toml"), """
                [project]
                name = "sync-settles-project"

                [skills.provider]
                source = "%s"

                [skills.consumer]
                source = "%s"
                """.formatted(home.resolve("skills").resolve(PROVIDER),
                        home.resolve("skills").resolve(UNIT)));

        ProcessRecord resolve = sm(ctx, "project-resolve", home, "project", "resolve",
                "--skip-gateway", "--project-dir", project.toString());
        if (resolve.exitCode() != 0) {
            return NodeResult.fail(SPEC.id(),
                    "project resolve exited " + resolve.exitCode() + "; without a materialized "
                            + "child home the link targets cannot be verified");
        }

        Path child = project.resolve(".skill-manager");
        Path store = child.resolve("skills").resolve(UNIT);

        Path childProvider = child.resolve("skills").resolve(PROVIDER);
        if (!linkedTo(store.resolve(SCAFFOLD_DIR), childProvider.resolve("project_sdk_sources/build-logic"))
                || !linkedTo(store.resolve(OPEN_LINK), childProvider.resolve("shared-docs"))
                || !capture(store, "git", "status", "--porcelain").isBlank()) {
            return NodeResult.fail(SPEC.id(), "expected clean child links into its own provider");
        }

        String baselineBefore = recordedGitHash(child);

        // Upstream changes both the document and the tracked link.
        Files.writeString(work.resolve("SKILL.md"), """
                ---
                name: %s
                description: sync-settles graph fixture, second revision
                ---

                Upstream moved after the scaffold tree was materialized.
                """.formatted(UNIT));
        Files.delete(work.resolve(OPEN_LINK));
        Files.createSymbolicLink(work.resolve(OPEN_LINK),
                Path.of("..", PROVIDER, "shared-docs-v2"));
        git(work, "add", "-A");
        git(work, "commit", "-m", "upstream moves after the scaffold tree exists");
        git(work, "push", "origin", "main");
        String upstreamHead = capture(work, "git", "rev-parse", "HEAD");

        // 4. The sync an agent runs. NOT --merge: --merge is the remedy the
        //    product PRINTS once it is already stuck, and a node that reaches
        //    for it is asserting the workaround rather than the behaviour.
        ProcessRecord sync = sm(ctx, "sync", child, "sync", UNIT, "--yes");

        if (sync.exitCode() != 0) {
            failures.add("sync exited " + sync.exitCode()
                    + " for a clean child checkout");
        }

        String baselineAfter = recordedGitHash(child);
        if (baselineAfter == null) {
            failures.add("installed record carries no gitHash after sync");
        } else if (!baselineAfter.equals(upstreamHead)) {
            // LINK 3, the load-bearing one.
            failures.add("installed baseline was stranded: record says " + shortHash(baselineAfter)
                    + " (was " + shortHash(baselineBefore) + "), upstream HEAD is "
                    + shortHash(upstreamHead) + ". A merge that lands without its record makes "
                    + "every later sync report 'commits ahead of the installed baseline' forever");
        }

        String head = capture(store, "git", "rev-parse", "HEAD");
        if (!head.equals(baselineAfter == null ? "" : baselineAfter)) {
            failures.add("the store's HEAD (" + shortHash(head) + ") and the installed record ("
                    + shortHash(baselineAfter) + ") disagree — that gap is exactly what makes "
                    + "the state permanent rather than transient");
        }

        String errors = recordedErrors(child);
        if (errors != null && errors.contains("MERGE_CONFLICT")) {
            failures.add("sync recorded a MERGE_CONFLICT for a clean child checkout: " + errors);
        }

        String stashes = capture(store, "git", "stash", "list");
        if (!stashes.isBlank()) {
            failures.add("sync left a stash behind: " + stashes);
        }

        // THE OTHER FAILURE, and worth pinning: excluding a tree from the merge
        // must not become licence to delete it, or to quietly put the symlink
        // back. Both were MEASURED before the fix -- the tree was reverted to a
        // link into the store in one shape and deleted outright in another.
        if (!linkedTo(store.resolve(SCAFFOLD_DIR), childProvider.resolve("project_sdk_sources/build-logic"))) {
            failures.add("scaffold link no longer resolves inside the child home");
        }
        if (!linkedTo(store.resolve(OPEN_LINK), childProvider.resolve("shared-docs-v2"))) {
            failures.add("upstream link change did not reach the child home");
        }

        ProcessRecord second = sm(ctx, "sync-again", child, "sync", UNIT, "--yes");
        if (second.exitCode() != 0) {
            failures.add("a second sync with nothing changed exited " + second.exitCode()
                    + "; the home never reaches a settled state");
        }

        // ------------------------------------------------------------------
        // PHASE 2 — THE NEGATIVE CONTROL.
        //
        // Verify that a real edit in the child still blocks the update.
        // ------------------------------------------------------------------
        Files.writeString(store.resolve("SKILL.md"),
                Files.readString(store.resolve("SKILL.md")) + "\nAN AGENT WROTE THIS\n");

        Files.writeString(work.resolve("README.md"), "upstream moves again\n");
        git(work, "add", "-A");
        git(work, "commit", "-m", "upstream moves again");
        git(work, "push", "origin", "main");

        ProcessRecord guarded = sm(ctx, "sync-with-agent-edit", child, "sync", UNIT, "--yes");
        if (guarded.exitCode() == 0) {
            failures.add("a sync ran straight over an agent's edit to SKILL.md — excluding the "
                    + "materialized paths must narrow the question, not answer 'clean' whenever "
                    + "one of them is present");
        }
        if (!Files.readString(store.resolve("SKILL.md")).contains("AN AGENT WROTE THIS")) {
            failures.add("the agent's edit is gone from the child copy");
        }

        // And the remedy the product printed for THAT refusal has to work.
        ProcessRecord remedy = sm(ctx, "printed-remedy", child, "sync", UNIT, "--merge", "--yes");
        if (remedy.exitCode() != 0) {
            failures.add("the printed remedy (`sync --merge`) exited " + remedy.exitCode()
                    + " — a remedy that does not clear the state it is printed for is how this "
                    + "defect stayed alive for nine days");
        }
        if (!Files.readString(store.resolve("SKILL.md")).contains("AN AGENT WROTE THIS")) {
            failures.add("the printed remedy destroyed the agent's edit it was supposed to merge");
        }

        // One named assertion per check above, each read from the failure that check recorded.
        NodeResult result = failures.isEmpty()
                ? NodeResult.pass(SPEC.id())
                : NodeResult.fail(SPEC.id(), String.join(" | ", failures));
        String[][] checks = {
                {"sync_exits_zero", "sync exited"},
                {"installed_baseline_not_stranded", "installed baseline was stranded"},
                {"installed_record_carries_a_gitHash", "carries no gitHash"},
                {"store_head_matches_installed_record", "the store's HEAD"},
                {"no_merge_conflict_recorded", "MERGE_CONFLICT"},
                {"no_stash_left_behind", "sync left a stash"},
                {"scaffold_link_stays_local", "scaffold link no longer"},
                {"open_link_tracks_upstream", "upstream link change"},
                {"second_sync_settles", "second sync with nothing changed"},
                {"agent_edit_refused_by_sync", "ran straight over an agent's edit"},
                {"agent_edit_survives_refusal", "the agent's edit is gone"},
                {"printed_remedy_exits_zero", "the printed remedy (`sync --merge`) exited"},
                {"printed_remedy_keeps_agent_edit", "the printed remedy destroyed"}};
        for (String[] check : checks) {
            result = result.assertion(check[0], failures.stream().noneMatch(f -> f.contains(check[1])));
        }
        return result;
    }

    private static boolean linkedTo(Path link, Path expected) throws IOException {
        return Files.isSymbolicLink(link) && Files.isDirectory(link) && Files.isSameFile(link, expected);
    }

    // ----------------------------------------------------------- the fixture

    /** The unit the consumer's store links point into. It only has to be in the store. */
    private static Path scaffoldProvider(Path root) throws IOException {
        Path dir = root.resolve("src").resolve(PROVIDER);
        Files.createDirectories(dir.resolve("project_sdk_sources").resolve("build-logic"));
        Files.createDirectories(dir.resolve("shared-docs"));
        Files.writeString(dir.resolve("SKILL.md"), """
                ---
                name: %s
                description: holds the scaffold source trees the consumer links to
                ---
                """.formatted(PROVIDER));
        Files.writeString(dir.resolve("skill-manager.toml"), """
                [skill]
                name = "%s"
                version = "0.1.0"
                description = "holds the scaffold source trees the consumer links to"
                """.formatted(PROVIDER));
        Files.writeString(dir.resolve("project_sdk_sources").resolve("build-logic")
                .resolve("build.gradle.kts"), "// scaffold source, v1\n");
        Files.createDirectories(dir.resolve("shared-docs-v2"));
        Files.writeString(dir.resolve("shared-docs-v2/NOTE.md"), "shared v2\n");
        Files.writeString(dir.resolve("shared-docs").resolve("NOTE.md"), "shared v1\n");
        return dir;
    }

    private static Path scaffoldUnit(Path root, Path provider)
            throws IOException, InterruptedException {
        Path work = root.resolve("src").resolve(UNIT);
        Files.createDirectories(work);

        Files.writeString(work.resolve("SKILL.md"), """
                ---
                name: %s
                description: sync-settles graph fixture
                ---

                A unit whose test_graph project carries a scaffolded store link.
                """.formatted(UNIT));
        Files.writeString(work.resolve("skill-manager.toml"), """
                [skill]
                name = "%s"
                version = "0.1.0"
                description = "sync-settles graph fixture"
                """.formatted(UNIT));
        Files.writeString(work.resolve("README.md"), "revision 1\n");

        Path tg = work.resolve("test_graph");
        Files.createDirectories(tg);
        // The unit declares the scaffold tree not-content, in the scaffolder's
        // own words -- captured from ensure_provider_binding_ignores rather than
        // invented, because a hand-written "plausible" .gitignore would be
        // testing the fixture. Note it does NOT untrack build-logic below:
        // .gitignore has no effect on an already-tracked path, which is exactly
        // the real units' state and the reason the mode clash survives.
        Files.writeString(tg.resolve(".gitignore"), """
                **/__pycache__/**

                # TEST-GRAPH-MANAGED-BINDINGS-BEGIN
                # Generated runtime links; provider-bindings.json is the durable record.
                /build-logic
                /sdk
                /standard-nodes
                # TEST-GRAPH-MANAGED-BINDINGS-END
                """);
        Files.writeString(tg.resolve("build.gradle.kts"), "// fixture test_graph project\n");

        // Both relative links should resolve within whichever home owns the checkout.
        Files.createSymbolicLink(tg.resolve("build-logic"),
                Path.of("..", "..", PROVIDER, "project_sdk_sources", "build-logic"));
        Files.createSymbolicLink(work.resolve(OPEN_LINK),
                Path.of("..", PROVIDER, "shared-docs"));

        git(work, "init", "--initial-branch=main");
        git(work, "config", "user.email", "sync-settles@test.invalid");
        git(work, "config", "user.name", "sync-settles");
        // -f, because the generated .gitignore already covers build-logic and
        // the real units carry it TRACKED from before the managed-bindings
        // migration. That is the state the measured index stages describe.
        git(work, "add", "-A", "-f");
        git(work, "commit", "-m", "fixture " + UNIT);

        Path bare = root.resolve(UNIT + ".git");
        git(root, "clone", "--bare", work.toString(), bare.toString());
        git(work, "remote", "add", "origin", bare.toString());
        git(work, "fetch", "origin");
        git(work, "branch", "--set-upstream-to=origin/main", "main");
        return work;
    }

    // ------------------------------------------------------------- plumbing

    private static ProcessRecord sm(NodeContext ctx, String label, Path home, String... args) {
        List<String> argv = new ArrayList<>();
        argv.add(SmEnv.cli().toString());
        argv.addAll(List.of(args));
        ProcessBuilder pb = new ProcessBuilder(argv);
        SmEnv.apply(ctx, pb, home.toString());
        return Procs.run(ctx, label, pb);
    }

    private static String recordedGitHash(Path home) throws IOException {
        return field(home, "gitHash");
    }

    private static String recordedErrors(Path home) throws IOException {
        return field(home, "errors");
    }

    /** Deliberately string-scraped: the node must not depend on a JSON library. */
    private static String field(Path home, String key) throws IOException {
        Path record = home.resolve("installed").resolve(UNIT + ".json");
        if (!Files.isRegularFile(record)) return null;
        String json = Files.readString(record);
        int at = json.indexOf("\"" + key + "\"");
        if (at < 0) return null;
        int colon = json.indexOf(':', at);
        if (colon < 0) return null;
        int end = json.indexOf('\n', colon);
        if (end < 0) end = json.length();
        String raw = json.substring(colon + 1, end).trim();
        // Strip a trailing comma FIRST, then the surrounding quotes. Doing it
        // in one pass with a single-character class leaves the closing quote
        // behind on `"abc",` and the value silently stops matching anything --
        // which produced a red on this node whose message printed the two
        // hashes as identical. A comparison that cannot fail loudly when its
        // own parser is wrong is not a comparison.
        if (raw.endsWith(",")) raw = raw.substring(0, raw.length() - 1).trim();
        if (raw.startsWith("\"") && raw.endsWith("\"") && raw.length() >= 2) {
            raw = raw.substring(1, raw.length() - 1);
        }
        return raw;
    }

    private static String shortHash(String hash) {
        if (hash == null || hash.isBlank()) return "(none)";
        return hash.length() > 8 ? hash.substring(0, 8) : hash;
    }

    private static void git(Path cwd, String... argv) throws IOException, InterruptedException {
        List<String> cmd = new ArrayList<>();
        cmd.add("git");
        cmd.addAll(List.of(argv));
        Process p = new ProcessBuilder(cmd).directory(cwd.toFile())
                .redirectErrorStream(true).start();
        if (!p.waitFor(120, java.util.concurrent.TimeUnit.SECONDS)) {
            p.destroyForcibly();
            throw new IOException("git " + String.join(" ", argv) + " timed out in " + cwd);
        }
        if (p.exitValue() != 0) {
            String out = new String(p.getInputStream().readAllBytes());
            throw new IOException("git " + String.join(" ", argv) + " failed in " + cwd + ": " + out);
        }
    }

    private static String capture(Path cwd, String... argv) throws IOException, InterruptedException {
        Process p = new ProcessBuilder(List.of(argv)).directory(cwd.toFile()).start();
        String out = new String(p.getInputStream().readAllBytes()).trim();
        p.waitFor(120, java.util.concurrent.TimeUnit.SECONDS);
        return out;
    }
}
