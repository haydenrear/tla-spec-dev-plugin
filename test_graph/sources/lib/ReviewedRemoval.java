import com.hayden.testgraphsdk.sdk.NodeContext;
import com.hayden.testgraphsdk.sdk.ProcessRecord;
import com.hayden.testgraphsdk.sdk.Procs;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.regex.Pattern;

/** Confirm only the plan just printed for this disposable fixture. */
final class ReviewedRemoval {
    /** Preserve a pre-worktree fixture without leaving an orphan registration. */
    static void restoreLegacyDirectory(NodeContext ctx, ProcessBuilder release, Path source, Path dest)
            throws java.io.IOException {
        String unit = dest.getFileName().toString();
        if (!Files.isRegularFile(dest.resolve(".git"))) return;
        if (run(ctx, "legacy-" + unit, release).exitCode() != 0 || Files.exists(dest))
            throw new java.io.IOException("cannot retire " + unit);
        if (Procs.run(ctx, "restore-" + unit, new ProcessBuilder("cp", "-R",
                source.toString(), dest.toString())).exitCode() != 0)
            throw new java.io.IOException("cannot seed " + unit);
    }

    static ProcessRecord run(NodeContext ctx, String label, ProcessBuilder pb) {
        ProcessRecord preview = Procs.run(ctx, label + "_preview", pb);
        if (preview.exitCode() != 0) return preview;
        try {
            var log = ctx.reportDir().resolve(preview.logPath());
            var match = Pattern.compile("--yes --plan ([0-9a-f]{16})\\b").matcher(Files.readString(log));
            if (!match.find()) throw new IllegalStateException("Missing removal plan in " + log);
            var command = new ArrayList<>(pb.command());
            command.addAll(List.of("--yes", "--plan", match.group(1)));
            return Procs.run(ctx, label, pb.command(command));
        } catch (java.io.IOException e) {
            throw new java.io.UncheckedIOException(e);
        }
    }
}
