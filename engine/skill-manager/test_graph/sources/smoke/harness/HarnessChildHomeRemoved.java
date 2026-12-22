///usr/bin/env jbang "$0" "$@" ; exit $?
//SOURCES ../../../sdk/java/src/main/java/com/hayden/testgraphsdk/sdk/*.java
//SOURCES ../../lib/SmEnv.java
//SOURCES ../../lib/ReviewedRemoval.java

import com.hayden.testgraphsdk.sdk.Node;
import com.hayden.testgraphsdk.sdk.NodeResult;
import com.hayden.testgraphsdk.sdk.NodeSpec;
import com.hayden.testgraphsdk.sdk.Procs;
import com.hayden.testgraphsdk.sdk.ProcessRecord;

import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;

/**
 * Teardown for a harness instance created with --child-home-dir.
 * Removing bindings releases the harness claim. The remaining child store
 * still protects its parent until a separately reviewed close-out.
 */
public class HarnessChildHomeRemoved {
    static final NodeSpec SPEC = NodeSpec.of("harness.child.home.removed")
            .kind(NodeSpec.Kind.ASSERTION)
            .dependsOn("harness.child.home.materialized", "harness.command.coverage")
            .tags("harness", "child-home", "rm", "issue-75")
            .timeout("60s");

    public static void main(String[] args) {
        Node.run(args, SPEC, ctx -> {
            String home = ctx.get("env.prepared", "home").orElse(null);
            String harnessName = ctx.get("harness.transitive.installed", "harnessName").orElse(null);
            String targetDir = ctx.get("harness.child.home.materialized", "childHomeDir").orElse(null);
            String childHome = ctx.get("harness.child.home.materialized", "childSkillManagerHome").orElse(null);
            if (home == null || harnessName == null || targetDir == null || childHome == null) {
                return NodeResult.fail("harness.child.home.removed", "missing upstream context");
            }
            Path repoRoot = Path.of(System.getProperty("user.dir")).resolve("..").normalize();
            Path sm = repoRoot.resolve("skill-manager");
            String instanceId = "child-smoke-instance";

            ProcessBuilder rmPb = new ProcessBuilder(sm.toString(), "harness", "rm", instanceId);
            SmEnv.apply(ctx, rmPb, home);
            ProcessRecord rmProc = Procs.run(ctx, "rm-child-home-harness", rmPb);
            int rmRc = rmProc.exitCode();

            Path sandbox = Path.of(home, "harnesses", "instances", instanceId);
            boolean sandboxGone = !Files.exists(sandbox);

            Path childHomeRecord = Path.of(home, "child-homes", instanceId, "child-home.json");
            boolean childHomeRecordGone = !Files.exists(childHomeRecord);

            Path target = Path.of(targetDir);
            boolean childAgentProjectionsGone = !existsNoFollow(target.resolve(".codex/skills/pip-cli-skill"))
                    && !existsNoFollow(target.resolve(".claude/skills/pip-cli-skill"))
                    && !existsNoFollow(target.resolve(".gemini/skills/pip-cli-skill"))
                    && !existsNoFollow(target.resolve(".claude/plugins/hello-plugin"));

            boolean childStoreStays = Files.isDirectory(Path.of(childHome))
                    && Files.isRegularFile(Path.of(childHome, "installed/pip-cli-skill.json"))
                    && Files.isRegularFile(Path.of(childHome, "installed/" + harnessName + ".json"));

            boolean ledgersCleaned = true;
            Path installedDir = Path.of(home, "installed");
            try (var stream = Files.newDirectoryStream(installedDir, "*.projections.json")) {
                for (Path f : stream) {
                    if (Files.readString(f).contains("harness:" + instanceId + ":")) {
                        ledgersCleaned = false;
                    }
                }
            }

            // Removing bindings leaves the independently editable child store.
            // Its live Git registrations must still protect the parent.
            ProcessBuilder blocked = new ProcessBuilder(
                    sm.toString(), "remove", "pip-cli-skill", "--dry-run");
            SmEnv.apply(ctx, blocked, home);
            ProcessRecord before = Procs.run(ctx, "parent-before-child-close", blocked);
            boolean protectedParent = before.exitCode() != 0
                    && Files.readString(Procs.logFile(ctx, "parent-before-child-close"))
                            .contains("close or reparent child");
            if (!protectedParent || !childStoreStays || rmRc != 0
                    || !target.getFileName().toString().startsWith("sm-child-harness-project-")
                    || !target.resolve(".skill-manager").equals(Path.of(childHome))) {
                return NodeResult.fail("harness.child.home.removed", "expected protected scratch child");
            }
            ProcessBuilder close = new ProcessBuilder(sm.toString(), "home", "close-out", "--home", childHome);
            SmEnv.apply(ctx, close, home);
            ProcessRecord closed = ReviewedRemoval.run(ctx, "close-child", close);
            boolean childRetired = closed.exitCode() == 0 && !existsNoFollow(Path.of(childHome));

            ProcessBuilder dryRunRemovePb = new ProcessBuilder(
                    sm.toString(), "remove", "pip-cli-skill", "--dry-run");
            SmEnv.apply(ctx, dryRunRemovePb, home);
            ProcessRecord dryRunRemoveProc = Procs.run(ctx, "remove-after-child-home-rm", dryRunRemovePb);
            String dryRunRemoveLog = Files.isRegularFile(Procs.logFile(ctx, "remove-after-child-home-rm"))
                    ? Files.readString(Procs.logFile(ctx, "remove-after-child-home-rm")) : "";
            boolean staleClaimReleased = dryRunRemoveProc.exitCode() == 0
                    && !dryRunRemoveLog.contains("child skill-manager home");

            boolean pass = rmRc == 0 && childRetired
                    && sandboxGone
                    && childHomeRecordGone
                    && childAgentProjectionsGone
                    && childStoreStays
                    && ledgersCleaned
                    && staleClaimReleased;
            NodeResult result = pass
                    ? NodeResult.pass("harness.child.home.removed")
                    : NodeResult.fail("harness.child.home.removed",
                            "rmRc=" + rmRc
                                    + " sandboxGone=" + sandboxGone
                                    + " childHomeRecordGone=" + childHomeRecordGone
                                    + " childAgentProjectionsGone=" + childAgentProjectionsGone
                                    + " childStoreStays=" + childStoreStays
                                    + " ledgersCleaned=" + ledgersCleaned
                                    + " staleClaimReleased=" + staleClaimReleased);
            return result
                    .process(rmProc)
                    .process(before)
                    .process(closed)
                    .process(dryRunRemoveProc)
                    .assertion("parent_protected_while_child_registered", protectedParent)
                    .assertion("reviewed_child_close_out", childRetired)
                    .assertion("harness_rm_ok", rmRc == 0)
                    .assertion("sandbox_removed", sandboxGone)
                    .assertion("child_home_registry_removed", childHomeRecordGone)
                    .assertion("child_agent_projections_removed", childAgentProjectionsGone)
                    .assertion("child_store_survives_teardown", childStoreStays)
                    .assertion("parent_ledgers_released_child_home_bindings", ledgersCleaned)
                    .assertion("plain_remove_no_longer_sees_child_home_claim", staleClaimReleased)
                    .metric("rmExitCode", rmRc)
                    .metric("dryRunRemoveExitCode", dryRunRemoveProc.exitCode());
        });
    }

    private static boolean existsNoFollow(Path path) {
        return Files.exists(path, LinkOption.NOFOLLOW_LINKS);
    }
}
