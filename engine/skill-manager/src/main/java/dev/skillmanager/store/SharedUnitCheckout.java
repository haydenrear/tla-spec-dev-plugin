package dev.skillmanager.store;

import dev.skillmanager.bindings.ChildHomeMaterializer.SyncStatus;
import dev.skillmanager.bindings.ChildHomeMaterializer.UnitSync;
import dev.skillmanager.model.UnitKind;
import dev.skillmanager.source.GitOps;
import dev.skillmanager.source.SparseInstall;
import dev.skillmanager.wta.WtaClient;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

/** Bridge between an installed unit and its own branch in a persistent WTA store. */
public final class SharedUnitCheckout {
    private SharedUnitCheckout() {}

    public static boolean managed(Path unit) {
        if (!Files.isRegularFile(unit.resolve(".git"), LinkOption.NOFOLLOW_LINKS)) return false;
        Path common = GitOps.unitGitIdentity(unit).commonDir();
        return common != null && Files.isRegularFile(common.resolve("wta/shared"), LinkOption.NOFOLLOW_LINKS);
    }

    public static void cloneUnit(Path source, Path dest, SkillStore child, boolean portable) throws IOException {
        Files.createDirectories(dest.getParent());
        if (Files.exists(dest, LinkOption.NOFOLLOW_LINKS)) throw new IOException("occupied checkout " + dest);
        try {
            if (GitOps.hasWorktreeChanges(source)) {
                throw new IOException("commit or save local changes before cloning " + source);
            }
        } catch (GitOps.Unreadable e) {
            throw new IOException("cannot verify parent checkout " + source, e);
        }
        if (portable || !managed(source)) {
            // Copying a linked .git file would give the copy its parent's index.
            String head = GitOps.headHash(source);
            if (head == null || !GitOps.clone(dest, source.toString(), head) || !head.equals(GitOps.headHash(dest))) {
                throw new IOException("cannot create independent checkout of " + source);
            }
            String origin = GitOps.originUrl(source);
            // A private copy of an imported directory has no upstream.
            // Leaving git clone's local origin would make sync fetch from
            // the parent home and break the private copy when it moves.
            if (origin == null && managed(source) && !GitOps.removeCloneOrigin(dest)) {
                throw new IOException("cannot detach local snapshot from " + source);
            }
            if (origin != null && !origin.isBlank() && !GitOps.setOrigin(dest, origin)) {
                throw new IOException("cannot restore origin of " + dest);
            }
            return;
        }
        // One id across all repositories in this home. Read it back from the
        // durable marker on subsequent calls so moving the home doesn't rename it.
        String id = homeId(child);
        WtaClient.forStore(child).runOrThrow(withExclusions(source, List.of("add", "--store", source.toString(),
                "--parent-checkout", source.toString(), "--home-id", id, "--home", child.root().toString(),
                "--path", dest.toString())));
    }

    private static List<String> withExclusions(Path source, List<String> args) {
        var command = new ArrayList<>(args);
        SparseInstall.managedExclusions(source).ifPresent(paths ->
                paths.forEach(path -> command.add("--exclude-path=" + path)));
        return command;
    }

    public static String homeId(SkillStore child) throws IOException {
        Path marker = child.root().resolve(".wta-home.json");
        String id = UUID.randomUUID().toString();
        if (Files.exists(marker, LinkOption.NOFOLLOW_LINKS)) {
            if (!Files.isRegularFile(marker, LinkOption.NOFOLLOW_LINKS)) throw new IOException("invalid " + marker);
            var homes = dev.skillmanager.bindings.BindingJson.MAPPER.readTree(marker.toFile()).path("homes");
            if (!homes.isObject() || homes.size() != 1) throw new IOException("ambiguous home id in " + marker);
            id = homes.fieldNames().next();
        }
        return id;
    }

    /** A checkout is pinned to the reviewed commit, even if origin moves after resolution. */
    public static void importLocal(SkillStore home, Path source, Path dest) throws IOException {
        var result = WtaClient.forStore(home).runOrThrow(List.of("add", "--store-root",
                SharedStore.open().root().resolve("repositories").toString(), "--local-dir", source.toString(),
                "--home-id", homeId(home), "--home", home.root().toString(), "--path", dest.toString()));
        if (!result.ok() || !managed(dest) || !java.util.Objects.equals(result.result().get("head"), GitOps.headHash(dest))) {
            throw new IOException("could not verify local snapshot at " + dest);
        }
    }

    public static void install(SkillStore home, Path source, Path dest) throws IOException {
        install(home, source, dest, GitOps.originUrl(source), GitOps.headHash(source));
    }

    public static void install(SkillStore home, Path source, Path dest, String origin, String commit)
            throws IOException {
        if (origin == null || origin.isBlank() || commit == null) {
            throw new IOException("cannot establish origin and commit of " + source);
        }
        var result = WtaClient.forStore(home).runOrThrow(withExclusions(source, List.of("add", "--store-root",
                SharedStore.open().root().resolve("repositories").toString(), "--url", origin,
                "--from", commit, "--shared", "--home-id", homeId(home), "--home",
                home.root().toString(), "--path", dest.toString())));
        if (!result.ok() || !commit.equals(result.result().get("head"))) {
            throw new IOException("checkout did not reach reviewed commit " + commit + " at " + dest);
        }
    }

    /** Check the digest before any unbinding. WTA checks again at the deletion boundary. */
    public static boolean confirm(SkillStore home, Path dir, List<String> command,
                                  boolean yes, String plan, boolean dryRun) throws IOException {
        var result = WtaClient.forStore(home).runOrThrow(List.of("release", "--checkout", dir.toString()));
        var preview = result.announcement().orElseThrow(() -> new IOException("missing release plan"));
        if (!dryRun && yes && preview.plan().equals(plan)) return true;
        dev.skillmanager.wta.WtaCaseRendering.announcement(result, command).forEach(System.err::println);
        if (yes || plan != null) throw new IOException("confirmation requires --yes and the current --plan");
        return false;
    }

    public static void release(SkillStore home, Path dir, String digest) throws IOException {
        if (digest == null || digest.isBlank()) throw new IOException("missing release plan for " + dir);
        var result = WtaClient.forStore(home).runOrThrow(List.of("release", "--checkout",
                dir.toString(), "--yes", "--plan", digest));
        if (!result.ok()) throw new IOException("checkout was not released: " + dir);
    }

    static boolean hasRetirementRisk(SkillStore home, Path path) throws IOException {
        // Announce only. WTA refuses an intermediate checkout with live children.
        var plan = WtaClient.forStore(home).runOrThrow(List.of("release", "--checkout", path.toString()));
        var state = plan.announcement().orElseThrow(() ->
                new IOException("missing checkout retirement plan for " + path));
        // Even if the branch tip reached the parent, its reflog may still hold
        // a discarded commit. Never clear that alarm with a clean status.
        return state.worktrees().size() != 1 || !state.stores().isEmpty()
                || state.worktrees().stream().anyMatch(w -> w.onlyHere() == null || w.onlyHere().count() != 0
                        || w.changes() == null || w.changes() != 0 || w.untracked() == null || w.untracked() != 0
                        || w.staged() == null || w.staged() != 0)
                || state.branches().stream().anyMatch(b -> b.onlyHere() == null || b.onlyHere().count() != 0)
                || state.inside() == null || state.inside().stream().anyMatch(d -> !d.items().isEmpty());
    }

    public static UnitSync sync(SkillStore child, String name, UnitKind kind, Path source, Path dest,
                                boolean merge, boolean apply) throws IOException {
        if (!managed(source) || !managed(dest)) {
            return new UnitSync(name, kind, SyncStatus.HELD_BACK, dest, List.of(), List.of(),
                    "shared checkout requires a registered parent and child, refusing a file copy");
        }
        var args = new ArrayList<>(List.of("sync", "--source", source.toString(), "--checkout", dest.toString()));
        if (!apply) args.add("--check");
        if (merge) args.add("--merge");
        var result = WtaClient.forStore(child).runOrThrow(args).result();
        return new UnitSync(name, kind, SyncStatus.valueOf((String) result.get("status")), dest,
                List.of(), List.of(), (String) result.get("detail"));
    }
}
