///usr/bin/env jbang "$0" "$@" ; exit $?
//SOURCES ../../sdk/java/src/main/java/com/hayden/testgraphsdk/sdk/*.java

import com.hayden.testgraphsdk.sdk.*;

public class HomeCli {
    static final NodeSpec SPEC = NodeSpec.of("worktree.homes.cli")
            .kind(NodeSpec.Kind.ASSERTION)
            .tags("worktree-homes", "wta")
            .timeout("420s");

    public static void main(String[] args) {
        Node.run(args, SPEC, ctx -> {
            ProcessRecord run = Procs.run(ctx, "cli", new ProcessBuilder(
                    "uv", "run", "--project", "../wta", "--frozen", "python",
                    "sources/worktree-homes/exercise.py", "cli"));
            boolean passed = run.exitCode() == 0;
            return (passed ? NodeResult.pass(SPEC.id()) : NodeResult.fail(SPEC.id(), "See cli process log"))
                    .process(run).assertion("cli", passed);
        });
    }
}
