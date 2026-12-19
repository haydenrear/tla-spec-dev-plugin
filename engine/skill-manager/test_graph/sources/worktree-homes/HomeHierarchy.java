///usr/bin/env jbang "$0" "$@" ; exit $?
//SOURCES ../../sdk/java/src/main/java/com/hayden/testgraphsdk/sdk/*.java

import com.hayden.testgraphsdk.sdk.*;

public class HomeHierarchy {
    static final NodeSpec SPEC = NodeSpec.of("worktree.homes.hierarchy")
            .kind(NodeSpec.Kind.ASSERTION)
            .tags("worktree-homes", "wta")
            .timeout("180s");

    public static void main(String[] args) {
        Node.run(args, SPEC, ctx -> {
            ProcessRecord run = Procs.run(ctx, "hierarchy", new ProcessBuilder(
                    "uv", "run", "--project", "../wta", "--frozen", "python",
                    "sources/worktree-homes/exercise.py", "hierarchy"));
            boolean passed = run.exitCode() == 0;
            return (passed ? NodeResult.pass(SPEC.id()) : NodeResult.fail(SPEC.id(), "See hierarchy process log"))
                    .process(run).assertion("hierarchy", passed);
        });
    }
}
