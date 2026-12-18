package dev.skillmanager.commands;

import dev.skillmanager.app.RemoveUseCase;
import dev.skillmanager.effects.DryRunInterpreter;
import dev.skillmanager.effects.LiveInterpreter;
import dev.skillmanager.effects.Program;
import dev.skillmanager.effects.ProgramInterpreter;
import dev.skillmanager.mcp.GatewayConfig;
import dev.skillmanager.store.SkillStore;
import dev.skillmanager.util.Log;
import picocli.CommandLine.Command;
import picocli.CommandLine.Option;
import picocli.CommandLine.Parameters;

import java.util.List;
import java.util.concurrent.Callable;

@Command(name = "remove", aliases = "rm",
        description = "Remove an installed unit (skill or plugin) from the store. Lower-level "
                + "than `uninstall` — by default does not unlink agent symlinks or unregister MCP "
                + "servers. Use `uninstall` for the full cleanup.")
public final class RemoveCommand implements Callable<Integer> {

    @Parameters(index = "0", description = "Unit name (skill or plugin); ./<unit> for the unit installed alone when a mono-repo member shares its name")
    String name;

    @Option(names = "--from", description = "Also unlink from the given agent(s)", split = ",")
    List<String> unlink;

    @Option(names = "--dry-run",
            description = "Print the effects the program would run without mutating filesystem or gateway.")
    boolean dryRun;

    @Option(names = {"-y", "--yes"}, description = "Confirm the displayed checkout release plan.")
    boolean yes;

    @Option(names = "--plan", description = "Digest returned by the checkout release preview.")
    String plan;

    @Override
    public Integer call() throws Exception {
        SkillStore store = SkillStore.defaultStore();
        store.init();
        // MRC-10: a member's directory is a path inside its mono-repo's one
        // checkout. Removing it alone would delete part of a repository.
        var apart = dev.skillmanager.store.MonoRepos.apartRefusal(store, name, "remove");
        if (apart.isPresent()) {
            Log.error("%s", apart.get());
            return 1;
        }
        // MAN2-6: `./<unit>` names the unit installed alone in this home
        // when a member shares its bare name. From here on it is that unit.
        dev.skillmanager.store.UnitLocator locator = new dev.skillmanager.store.UnitLocator(store);
        var ownRefusal = locator.ownRefusal(name);
        if (ownRefusal.isPresent()) {
            Log.error("%s", ownRefusal.get());
            return 1;
        }
        String requested = name;
        name = locator.ownNameOrNull(name);
        // MRC-12 (#475): a mono-repo leaves whole. Its members are
        // unprojected, its checkout goes by what this home holds (a git
        // worktree is removed and pruned, never the primary clone it belongs
        // to), and the primary itself is refused while a worktree of it
        // exists, a home links to it, or it holds commits no remote has.
        if (dev.skillmanager.store.MonoRepos.isInstalled(store, name)) {
            var removed = dev.skillmanager.effects.MonoRepoRemover.remove(
                    store, GatewayConfig.resolve(store, null), name, dryRun, false, yes, plan);
            if (removed.exitCode() == 0) Log.ok("%s: %s", name, removed.detail());
            else Log.error("%s", removed.detail());
            return removed.exitCode();
        }
        if (!store.containsUnit(name)) {
            Log.warn("unit not found: %s", name);
            return 1;
        }
        GatewayConfig gw = GatewayConfig.resolve(store, null);
        Program<RemoveUseCase.Report> program = RemoveUseCase.buildProgram(
                store, gw, name, unlink == null ? List.of() : unlink, /*unregisterMcp=*/true);
        var command = new java.util.ArrayList<>(java.util.List.of("env", "SKILL_MANAGER_HOME=" + store.root(),
                "skill-manager", "remove", requested));
        if (unlink != null && !unlink.isEmpty()) command.addAll(List.of("--from", String.join(",", unlink)));
        program = RemoveUseCase.confirmedProgram(store, program, command,
                yes, plan, dryRun);
        if (program == null) return 0;
        ProgramInterpreter interpreter = dryRun ? new DryRunInterpreter() : new LiveInterpreter(store, gw);
        RemoveUseCase.Report report = interpreter.run(program);
        return report.errorCount() == 0 ? 0 : 4;
    }
}
