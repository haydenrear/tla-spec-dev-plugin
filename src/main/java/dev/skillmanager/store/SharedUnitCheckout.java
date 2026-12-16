package dev.skillmanager.store;

import dev.skillmanager.bindings.ChildHomeMaterializer.SyncStatus;
import dev.skillmanager.bindings.ChildHomeMaterializer.UnitSync;
import dev.skillmanager.model.UnitKind;
import dev.skillmanager.source.GitOps;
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
            if (origin != null && !origin.isBlank() && !GitOps.setOrigin(dest, origin)) {
                throw new IOException("cannot restore origin of " + dest);
            }
            return;
        }
        // One id across all repositories in this home. Read it back from the
        // durable marker on subsequent calls so moving the home doesn't rename it.
        Path marker = child.root().resolve(".wta-home.json");
        String id = UUID.randomUUID().toString();
        if (Files.exists(marker, LinkOption.NOFOLLOW_LINKS)) {
            if (!Files.isRegularFile(marker, LinkOption.NOFOLLOW_LINKS)) throw new IOException("invalid " + marker);
            var homes = dev.skillmanager.bindings.BindingJson.MAPPER.readTree(marker.toFile()).path("homes");
            if (!homes.isObject() || homes.size() != 1) throw new IOException("ambiguous home id in " + marker);
            id = homes.fieldNames().next();
        }
        WtaClient.forStore(child).runOrThrow(List.of("add", "--store", source.toString(),
                "--parent-checkout", source.toString(), "--home-id", id, "--home", child.root().toString(),
                "--path", dest.toString()));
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
