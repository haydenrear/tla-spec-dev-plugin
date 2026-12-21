# Nested worktrees on APFS

On 2026-12-21, the isolated 0.31.0 package used its bundled WTA. The plugin
project at f4fd8921 used a fresh source home, Moon 2.6.8 and a separate shared
store. We provisioned Moon per home. No operator installation was switched.

Starting at the primary checkout, make a distinct empty commit in the caller
before each of three successive `skt ticket new <id> --base HEAD` commands.
Select each new ticket's home before continuing. Compare the revision, check
`skill-manager repo env --dir "$PWD" --json` for that ticket's project path,
and verify the home against the primary. Run `skt moon run discovery:test`
and `skt engine --version` after runner provisioning. Compare each restored
JAR to the primary's. Both targets hit at every level. Editing the deepest
ticket's SkillManager.java changed the build hash from 722e2daf to d09f316e
and forced a rebuild. Restoring the source restored the first hash and hit.
The primary source and final JAR stayed intact.

| Ticket | Private home MiB | Whole checkout MiB |
| --- | ---: | ---: |
| SELF-11 | 98.03 | 632.57 |
| SELF-12 | 97.95 | 632.49 |
| SELF-13 | 98.59 | 633.13 |
| SELF-14, read-only sibling | 53.43 | 587.34 |

The sibling used `--cache-profile cheap` and ran the linked py.test. It was
verified without a build. The writable tickets used the project default
`skill-script=lazy`. The earlier source-backed trial with eager script
environments used 2583.94, 2583.99 and 2583.85 MiB. The difference is about
1.91 GiB per ticket until those tools are built. It is not a fleet estimate.

Whole-checkout figures include the home once, exclude the primary and shared
stores, and sum APFS private regular-file sizes without following symlinks.
At rollout measure the same inventory twice, including stores and rollback
copies, as described in the repository README. Check the
[findings](nested-worktrees.yaml) before treating cache hits as evidence.
