# The fork: what it adds, syncing upstream, the cutover

`fortunehan/shepherdr` is Shepherdr 3.2 (`eliasstravik/shepherdr`, the `upstream` remote) with a few customizations
carried from the 3.1 fork ("v2", `~/Codes/Lab/shepherdr_v2`). This page is what to read before syncing upstream and on
the day the Mac switches from 3.1.46 to it.

Rules every customization keeps:

- Its code is in new files. An upstream file gets only a thin hook: an import and a one- or two-line call into the
  new file. The tables below list every hook, so a sync knows where conflicts can be.
- Nothing that risks a ban (AGENTS.md): no plan usage, no agent sign-ins, config or private endpoints. Claude and
  Codex usage, the Magpie and cdnd launchers, and answering Codex's approvals by key were not ported for that reason.
- Fork settings are under `fork.*` in `~/.config/shepherdr/settings.json`, never under an upstream key.
- Upstream is merged in (a merge commit), never rebased onto.

Line numbers are as of main at `95faf685` (3.2.31 plus the fork). They drift: search for the call when they don't
match.

## The customizations

| # | Customization | Task | On main |
| --- | --- | --- | --- |
| 01 | Local gate: this Mac's browser uses the web app without Tailscale | SHEP2-5 | yes |
| 02 | Forge dispatch layer (GitHub only; what 04 plugs into) | SHEP2-6 | yes |
| 03 | Fork settings keys under `fork.*` | SHEP2-7 | yes |
| 04 | Azure DevOps pull request flow | SHEP2-8 | yes |
| 05 | Output follows the person's language | SHEP2-9 | yes |
| 06 | gh through git's GitHub proxy, with a timeout | SHEP2-10, SHEP2-17 | yes |
| 07 | Whole-word branch names | SHEP2-11 | yes |
| 08 | Artifact mark up: many numbered notes | SHEP2-12 | yes |
| 09 | Tasks panel dependency lines | SHEP2-13 | yes |
| 10 | Task counts line at the top | SHEP2-14 | yes |
| 11 | Open in VS Code, iTerm2 or Finder | SHEP2-16 | yes |

### 01 Local gate

A program started by hand (`bun ~/.local/share/shepherdr/service/local-gate.ts`, `--port N`) that listens on
`127.0.0.1:7790` only, reads the service's token itself and passes HTTP and sockets to the service. It refuses
another user's connection, a wrong Host, cross-site requests (except a page link and an artifact page's own files),
a write or socket from another Origin, and a write without `x-shepherdr: 1`. What it does and its limits:
[local-gate.md](local-gate.md).

- New: `service/local-gate.ts`, `service/local-gate.test.ts`, `docs/local-gate.md`.
- Hooks:

| Upstream file | Line | Hook |
| --- | --- | --- |
| `service/auth.ts` | 18 | `export function pageLink` (was not exported) |
| `service/auth.ts` | 30 | `export function pageFile` (was not exported) |

The gate copies upstream's browser rules: every sync compares it with upstream's (see [Syncing upstream](#syncing-upstream)).

### 02 Forge dispatch layer

`forge.py` decides which forge a repo is on (GitHub, Azure DevOps, else upstream's local merge) and carries every
pull-request call the task engine makes. GitHub calls run upstream's own `github.py`, `ghnews.py` and `systemic.py`
unchanged. Every call site, and the raw `gh(...)` lines deliberately left in place: [fork-forge.md](fork-forge.md).

- New: `mods/tasks/bin/shepherdr_task/forge.py`, `test/test_forge.py`, `docs/fork-forge.md`.
- Hooks (each module keeps upstream's `from .github import ...` and rebinds names right after it):

| Upstream file | Line | Hook |
| --- | --- | --- |
| `mods/tasks/bin/shepherdr_task/commands.py` | 27-28 | `from .forge import (already_merged, ..., watch_main)` |
| `mods/tasks/bin/shepherdr_task/tick.py` | 34-35 | `from .forge import (already_merged, ..., watch_main)` |
| `mods/tasks/bin/shepherdr_task/tick.py` | 461 | `prefetch()`: `forge.required_checks(t)` |
| `mods/tasks/bin/shepherdr_task/tick.py` | 465 | `prefetch()`: `forge.pr_comments(...)` |
| `mods/tasks/bin/shepherdr_task/stack.py` | 13 | `from .forge import github, pr_push` |
| `mods/tasks/bin/shepherdr_task/proof.py` | 12 | `from .forge import pr_view` |
| `mods/tasks/bin/shepherdr_task/__init__.py` | 17-18 | module list: `forge` |

### 03 Fork settings

Settings › Fork in the web app (Everywhere and each space): `fork.language` (kept per space), `fork.slug_max` and
`fork.fix_rounds` (kept per repo). The service accepts these three keys and refuses other unknown ones as before.
`shepherdr-task` reads them in the layers Everywhere < machine < space < repo.

| Key | Default | Range | Used by |
| --- | --- | --- | --- |
| `fork.language` | empty: follows the person | a language name | 05 |
| `fork.slug_max` | 40 | 10-100 | 07 |
| `fork.fix_rounds` | 3 | 0-10 | 04 |

- New: `service/fork-settings.ts` (+ test), `web/shared/fork-types.ts`, `web/plugins/fork/client.tsx`,
  `web/demo/fork.ts`, `mods/tasks/bin/shepherdr_task/fork_settings.py`, `test/test_fork_settings.py`.
- Hooks:

| Upstream file | Line | Hook |
| --- | --- | --- |
| `service/next.ts` | 14 | `import { forkConfigOf, isForkKey, setFork } from "./fork-settings.ts"` |
| `service/next.ts` | 166 | `configOf()`: `fork: forkConfigOf(f)` |
| `service/next.ts` | 211 | `setConfig()`: `if (isForkKey(key)) return writeSettings(setFork(...))` |
| `web/shared/types.ts` | 1593 | `Config.fork?: ForkConfig` |
| `web/plugins.json` | 2 | `"fork"` in the plugin list |
| `web/demo/serve.ts` | 16, 224 | the demo saves `fork.*` keys (`forkDemo`) |

### 04 Azure DevOps pull request flow

For a repo whose origin is on `dev.azure.com` or `visualstudio.com`: ready pushes nothing. With Merge "ask", Accept
hands off to the task's agent (started again with the message when it is gone), which opens the pull request with
the ado-push-pr skill into the task's base, auto-complete on, and records it with `shepherdr-task pr <task> --url
<its URL>`. With "checks" or "auto" the hand-off comes right after ready. The task then reads Merging ("Waiting for
Azure DevOps"). A failing check or a conflict goes back to the agent to fix and `git push`, at most `fork.fix_rounds`
times; then, or after `shepherdr-task status <task> "..." --cant-fix "<why>"`, the person takes over. Merged: Done,
the main checkout pulls its base, the repo's after-accept command runs. Mark as done leaves the pull request as it is.

A new task's base: its `--base`, else the repo's `tasks.base`, else `develop` when the ADO remote has one, else the
folder's current branch. Credentials: `AZURE_DEVOPS_PAT`, else `pat` in `~/.config/shepherdr/ado.json`, else
`git credential fill` (never prompting). Proxy, `ca_file`, `timeout` and `merge` come from the same `ado.json`.
Details: [fork-forge.md](fork-forge.md#azure-devops-docsadr0004).

- New: `mods/tasks/bin/shepherdr_task/ado.py` (REST 7.1, answers in gh's shapes), `ado_flow.py`, `test/test_ado.py`.
- Hooks (each calls `forge.py`, which answers `None`/`False` for GitHub and local repos so upstream's code runs):

| Upstream file | Line | Hook |
| --- | --- | --- |
| `mods/tasks/bin/shepherdr_task/commands.py` | 29 | `from . import forge` |
| `mods/tasks/bin/shepherdr_task/commands.py` | 223 | `set_base()`: `space_base(s, space) or forge.default_base(s)` |
| `mods/tasks/bin/shepherdr_task/commands.py` | 332 | `take_pr()`: `forge.take_pr(repo)` (`--pr` refused on ADO) |
| `mods/tasks/bin/shepherdr_task/commands.py` | 1181 | `cmd_status()`: `forge.cant_fix(...)` on `--cant-fix` |
| `mods/tasks/bin/shepherdr_task/commands.py` | 1271-1272 | `finalize()`: `forge.finalize(s, t)` first |
| `mods/tasks/bin/shepherdr_task/commands.py` | 2009-2010 | `cmd_merge()`: `forge.merge(args)` first |
| `mods/tasks/bin/shepherdr_task/commands.py` | 2081-2082 | `cmd_accept()`: `forge.accept(args)` first |
| `mods/tasks/bin/shepherdr_task/tick.py` | 36 | `from . import forge` |
| `mods/tasks/bin/shepherdr_task/tick.py` | 156-157 | `facts()`: `forge.facts(s, t, report)` first |
| `mods/tasks/bin/shepherdr_task/stack.py` | 14 | `from . import forge` |
| `mods/tasks/bin/shepherdr_task/stack.py` | 53 | `merged_base()`: `forge.pr_list_head(repo, base) or gh(...)` |
| `mods/tasks/bin/shepherdr_task/stack.py` | 113 | `move()`: `forge.pr_retarget(pr, into) or gh(...)` |
| `mods/tasks/bin/shepherdr_task/cli.py` | 29, 335 | `from . import forge`; `forge.cli(cmd, c)`: the `pr` command and `status --cant-fix` |
| `mods/tasks/bin/shepherdr_task/__init__.py` | 15-16, 30 | module list: `ado`, `ado_flow` |

### 05 Output follows the person's language

The brief's Settings block gets a Language line: the person's language (the last message they typed), or the one
`fork.language` fixes. The worker rule after the worker instructions, and the Assistant's session note, say what it
covers (chat, status, questions, ready summary, proof, artifacts) and what stays English (task titles, code,
comments, identifiers, commits, branch names, PR titles). The Assistant records the language the person asked in on
each task it adds (`shepherdr-task add ... --set language=<it>`).

- New: `mods/tasks/bin/shepherdr_task/fork_language.py`, `test/test_fork_language.py`.
- Hooks:

| Upstream file | Line | Hook |
| --- | --- | --- |
| `mods/tasks/bin/shepherdr_task/settings.py` | 467-468 | `set_task()`: `if fork_language.set_task(t, key, value): return` |
| `mods/tasks/bin/shepherdr_task/settings.py` | 883 | `task_settings()`: `lines.append(fork_language.line(s, t, space))` |
| `mods/tasks/bin/shepherdr_task/settings.py` | 1040 | `from . import fork_language` at the end (after the names it needs) |
| `mods/tasks/bin/shepherdr_task/launch.py` | 20 | `from . import fork_language` |
| `mods/tasks/bin/shepherdr_task/launch.py` | 720 | `brief()`: `fork_language.with_rule(instructions("worker"))` |
| `mods/tasks/bin/shepherdr_task/launch.py` | 725 | `handoff()`: the same |
| `mods/tasks/bin/shepherdr_task/assistant_settings.py` | 19 | `from . import fork_language` |
| `mods/tasks/bin/shepherdr_task/assistant_settings.py` | 283 | `session_note()`: wrapped in `fork_language.assistant_note(...)` |

### 06 gh through git's GitHub proxy, with a timeout

Every `gh` the task engine runs gets the HTTPS proxy git uses for `https://github.com/` (`git config --get-urlmatch
http.proxy`), none when git has none, and is killed with its children after 45 s (`SHEPHERDR_TASK_GH_TIMEOUT`). A
timeout counts as no answer this pass; the task stays as it was. The service's, doctor's and feedback's `gh` calls
don't go through it.

SHEP2-10's commits missed its pull request (#6 merged with 02's commits only); SHEP2-17 brought them onto main.
Details: [fork-gh.md](fork-gh.md).

- New: `mods/tasks/bin/shepherdr_task/ghnet.py`, `test/test_ghnet.py`, `docs/fork-gh.md`.
- Hooks:

| Upstream file | Line | Hook |
| --- | --- | --- |
| `mods/tasks/bin/shepherdr_task/github.py` | 12 | `from . import ghnet` |
| `mods/tasks/bin/shepherdr_task/github.py` | 20 | `gh()`: `ghnet.run([GH, *args], ...)` in place of `run(...)` |
| `mods/tasks/bin/shepherdr_task/__init__.py` | 14 | module list: `ghnet` |

### 07 Whole-word branch names

`{slug}` in a task's branch keeps whole words, drops filler words (`a`, `the`, `of`, ...) and is cut at a word
boundary to `fork.slug_max` (40). `task/{slug}`, `-2` and `{n}`/`{key}` stay upstream's.

- New: `mods/tasks/bin/shepherdr_task/fork_branch.py`, `test/test_fork_branch.py`.
- Hooks:

| Upstream file | Line | Hook |
| --- | --- | --- |
| `mods/tasks/bin/shepherdr_task/launch.py` | 21 | `from .fork_branch import slug_for` |
| `mods/tasks/bin/shepherdr_task/launch.py` | 858 | `branch_for()`: `words = slug_for(s, task)` |
| `test/test_shepherdr_task.py` | 2420 | `NewWorktrees.test_default_branch_name_stays` expects `task/fix-login-page` ("the" dropped) |

### 08 Artifact mark up: many numbered notes

Mark up on an artifact page takes many numbered notes, a note on selected words or a tapped image, edits and
removals, and sends them all as one message (refused above 4000 characters, said, never cut). Drafts are kept per
artifact and version in the browser.

- New: `service/fork-markup.ts` (+ test: the page script reports many spots, images and selections),
  `web/plugins/fork-markup/layer.tsx`, `notes.ts` (+ `notes.test.tsx`).
- Hooks:

| Upstream file | Line | Hook |
| --- | --- | --- |
| `service/artifact-links.ts` | 2 | `import { MARKS_JS } from "./fork-markup.ts"` |
| `service/artifact-links.ts` | 16 | `LINKS_JS = MARKS_JS + ...` |
| `web/plugins/artifacts/client.tsx` | 17 | `import { MarkupLayer } from '../fork-markup/layer.tsx'` |
| `web/plugins/artifacts/client.tsx` | 280 | `Open()`'s `foot`: `<MarkupLayer .../>` in place of the one-line input |

### 09 Tasks panel dependency lines

The snapshot carries who waits for whom (`Task.deps`, same task list only; done or removed tasks no longer block).
A task with tasks waiting shows "then ..." under it, and two rows in a chain get a line with an arrow between their
icons.

- New: `service/fork-deps.ts` (+ test), `web/plugins/fork-deps/deps.tsx`, `deps.css` (+ `deps.test.tsx`).
- Hooks:

| Upstream file | Line | Hook |
| --- | --- | --- |
| `service/next.ts` | 8 | `import { withDeps } from "./fork-deps.ts"` |
| `service/next.ts` | 426 | `enrich()`: `tasks: withDeps(tasks, f.rows)` |
| `web/shared/types.ts` | 382-383 | `Task.deps?: { after: string[]; then: string[] }` |
| `web/plugins/tasks/client.tsx` | 25 | `import { JoinLine, ThenLine } from '@plugins/fork-deps/deps.tsx'` |
| `web/plugins/tasks/client.tsx` | 548 | `TaskRow` takes `next?: Task` |
| `web/plugins/tasks/client.tsx` | 571, 576 | `<ThenLine .../>`, `<JoinLine .../>` in the row |
| `web/plugins/tasks/client.tsx` | 642 | `Now()` passes `next={shown[i + 1]}` |
| `web/demo/data.ts` | 27, 39, 48-51 | demo rows with `deps` (a chain of three) |

### 10 Task counts line at the top

A fork plugin in the top line (`topBars`): Needs you, Ready, Merging, Working counts, counted as the Tasks panel does;
hidden when nothing is in progress and on a screen under 600 px tall (a phone's keyboard up); a tap opens Tasks. Switch: Settings › Plugins › Task counts (on by default).

- New: `web/plugins/task-counts/client.tsx`, `task-counts.css`, `task-counts.test.tsx`.
- Hooks:

| Upstream file | Line | Hook |
| --- | --- | --- |
| `web/plugins.json` | 2 | `"task-counts"` in the plugin list |
| `service/next.ts` | 25 | `PLUGINS`: `{ id: "task-counts", name: "Task counts" }` |
| `web/demo/data.ts` | 45-46 | a Merging demo task |

### 11 Open in VS Code, iTerm2 or Finder

Open in rows in the task and space menus open its folder in VS Code, iTerm2 or Finder; Show in Finder on a chat
message reveals the paths it names. Only on the Mac the service runs on; reveal is `open -R`, which never runs the item.

- New: `service/fork-open.ts`, `service/fork-open.test.ts`, `web/plugins/fork-open/open.ts`, `open.test.ts`; the rows
  are registered by the fork plugin (`web/plugins/fork/client.tsx`).
- Hooks:

| Upstream file | Line | Hook |
| --- | --- | --- |
| `service/actions.ts` | 29 | `import { forkOpen } from "./fork-open.ts"` |
| `service/actions.ts` | 363 | `act()`: `if (b?.type === "fork-open") return forkOpen(b, compat)` |
| `service/voice-data.ts` | 74-75 | `WRITES`: `"fork-open"` (a voice call's act may send it too) |
| `web/demo/data.ts` | 319 | a demo message that names two paths |

### Instead of code

| Need | Done by | Set at the cutover (step 5) |
| --- | --- | --- |
| The fork's pull requests open on the fork, not upstream | gh's default repo in the main checkout | `gh repo set-default fortunehan/shepherdr` |
| A merged Shepherdr task installs itself | the repo's after-accept command | `tasks.accept_command` |
| Feedback never filed upstream | feedback off, or filed to the fork | `everywhere.agents.feedback` / `feedback_repo` |
| An ADO repo whose `develop` is retired | the repo's base branch | `tasks.base` |
| Ask for the Work Item first, `feature/<wid>-<slug>` branches | the person's own global instruction files | step 6 |

## Every upstream file the fork touches

For a quick conflict check after `git merge upstream/main`:

| Upstream file | Customizations |
| --- | --- |
| `mods/tasks/bin/shepherdr_task/__init__.py` | 02, 04, 06 |
| `mods/tasks/bin/shepherdr_task/assistant_settings.py` | 05 |
| `mods/tasks/bin/shepherdr_task/cli.py` | 04 |
| `mods/tasks/bin/shepherdr_task/commands.py` | 02, 04 |
| `mods/tasks/bin/shepherdr_task/github.py` | 06 |
| `mods/tasks/bin/shepherdr_task/launch.py` | 05, 07 |
| `mods/tasks/bin/shepherdr_task/proof.py` | 02 |
| `mods/tasks/bin/shepherdr_task/settings.py` | 05 |
| `mods/tasks/bin/shepherdr_task/stack.py` | 02, 04 |
| `mods/tasks/bin/shepherdr_task/tick.py` | 02, 04 |
| `service/actions.ts` | 11 |
| `service/artifact-links.ts` | 08 |
| `service/auth.ts` | 01 |
| `service/next.ts` | 03, 09, 10 |
| `service/voice-data.ts` | 11 |
| `web/demo/data.ts` | 09, 10, 11 |
| `web/demo/serve.ts` | 03 |
| `web/plugins.json` | 03, 10 |
| `web/plugins/artifacts/client.tsx` | 08 |
| `web/plugins/tasks/client.tsx` | 09 |
| `web/shared/types.ts` | 03, 09 |
| `test/test_shepherdr_task.py` | 07 |
| `AGENTS.md` | notes only (SHEP2-5, -7, -8, -14) |

## Syncing upstream

On a branch, never on main directly; the main checkout is `~/Codes/Lab/shepherdr`.

1. Merge:

   ```sh
   git fetch upstream
   git switch -c sync/upstream-<version> origin/main
   git merge upstream/main          # a merge commit; never rebase the fork
   ```

2. Before resolving anything, see which hooked files upstream changed:

   ```sh
   git diff --stat HEAD^1...upstream/main -- mods/tasks/bin/shepherdr_task/{__init__,assistant_settings,cli,commands,github,launch,proof,settings,stack,tick}.py \
     service/{actions,artifact-links,auth,next,voice-data}.ts web/demo/{data,serve}.ts web/plugins.json \
     web/plugins/{artifacts,tasks}/client.tsx web/shared/types.ts test/test_shepherdr_task.py
   ```

   In a conflict, take upstream's side and put the hook line back where its call now is; move a hook, never logic into
   an upstream file. Also look for what the hooks can't catch:
   - a new pull-request call in the engine: `git diff HEAD^1...upstream/main -- mods/tasks/bin/shepherdr_task | grep -nE '^\+.*(gh\(|from \.github import|github_mod\.|ghnews_mod\.)'`.
     Route it through `forge.py` (and add it to [fork-forge.md](fork-forge.md)) or ADO tasks will go to GitHub;
   - renamed names (3.2.27 renamed `herdr-` to `shepherdr-` everywhere): the fork's new files use the same names;
   - a settings key upstream now writes under `fork`: there should be none, but `setConfig` order matters (the
     `isForkKey` line must stay before upstream's checks that refuse unknown keys).

3. Run the fork's tests, plus the upstream tests around the hooks (from the repo root; a fresh worktree first needs
   `bun install && bun web/build-plugins.ts`):

   ```sh
   (cd test && python3 -m unittest test_forge test_ado test_fork_settings test_fork_language test_fork_branch \
       test_ghnet test_shepherdr_task.NewWorktrees test_repo)
   bun test service/local-gate.test.ts service/auth.test.ts service/fork-settings.test.ts \
       service/fork-markup.test.ts service/fork-deps.test.ts \
       web/plugins/fork-markup web/plugins/fork-deps web/plugins/task-counts web/plugins/artifacts web/plugins/tasks
   bunx tsc
   bun run build
   bin/sync-shared --check
   ```

   `test_shepherdr_task.py` as a whole had 18-20 failures on this Mac before the fork too (macOS `/private/var`,
   this Mac's Claude settings): compare a failure with the same test on `upstream/main` before blaming the merge.
   GitHub's Check workflow runs the whole suite on the pull request.

4. Read upstream's browser rules against the local gate's. The gate copies them, and a rule upstream tightens that the
   gate doesn't is a hole on this Mac:

   ```sh
   git diff HEAD^1...upstream/main -- service/auth.ts service/peer.ts service/main.ts
   ```

   Check each change against `service/local-gate.ts`: the cross-site exceptions (`pageLink`, `pageFile`), the reads
   checked as writes (main.ts's `gate(...)` call: today `/api/glance` and `/api/chat`), socket paths, the header that
   marks a write (`x-shepherdr`), and the connection-owner lookup in `peer.ts`. A new rule gets a refusing test in
   `service/local-gate.test.ts`.

5. Update the line numbers on this page if they moved, open the pull request into the fork's main (`gh pr create
   --repo fortunehan/shepherdr`), and merge with a merge commit once Check is green.

## The cutover, step by step

One switch: 3.1.46 (and v2) stop, 3.2 from the fork starts; they never run side by side. Do it at a quiet moment:
the update stops for tasks still working.

1. **Every must-have is on the fork's main.** 01 and 04 to 10 above. Check:

   ```sh
   git -C ~/Codes/Lab/shepherdr fetch origin
   git -C ~/Codes/Lab/shepherdr ls-tree --name-only origin/main mods/tasks/bin/shepherdr_task/ \
     | grep -cE '/(forge|ado|ado_flow|fork_settings|fork_language|fork_branch|ghnet)\.py$'      # 7
   git -C ~/Codes/Lab/shepherdr ls-tree --name-only -r origin/main service web/plugins \
     | grep -cE 'local-gate\.ts$|fork-markup\.ts$|fork-deps\.ts$|plugins/task-counts/client\.tsx$'  # 4
   ```

2. **No Azure DevOps task left open.** The new ADO flow can't read v2's task records. With 3.1 still running:

   ```sh
   herdr-task list --all                              # 3.1's command: old name on purpose
   ```

   Every task in an ADO repo's folder must be Done: finish it, or `done <ref> --folder <folder>` (its pull request in
   ADO stays as it is), or `rm <ref> --folder <folder>`, both with 3.1's command above. v2's Done ADO tasks are only
   shown afterwards, never polled.

3. **Nothing working.** In the same list, no task Working: let each finish, or stop it. While one works, the update
   names it and changes nothing. `--force` switches anyway; don't use it here.

4. **Upgrade from the fork's checkout.** 3.1.46 was installed from `~/Codes/Lab/shepherdr`, the fork's checkout, so
   its `shepherdr update` hands over to that checkout's 3.2 installer:

   ```sh
   git -C ~/Codes/Lab/shepherdr switch main
   git -C ~/Codes/Lab/shepherdr pull --ff-only          # origin is fortunehan/shepherdr
   cd ~/Codes/Lab/shepherdr && shepherdr update
   shepherdr doctor                                     # ✓ whole
   ```

   If `update` says the source is gone, run the checkout's own: `python3 ~/Codes/Lab/shepherdr/bin/shepherdr update
   --source ~/Codes/Lab/shepherdr`. What the switch does and carries over: [upgrading.md](upgrading.md#from-31-to-32).
   The link it prints is a tailnet one, which this Mac can't open: step 7 is how in. In the Herdr window, Ctrl+Shift+L
   leaves Shepherdr's old layout.

5. **Settings that replace code.** All in `~/.config/shepherdr/settings.json` except the first; the window has no
   row for them. Back the file up first (`cp ~/.config/shepherdr/settings.json ~/.config/shepherdr/settings.json.bak-cutover`).

   - Pull requests on the fork, never upstream. Today `gh` in the checkout resolves to `eliasstravik/shepherdr`
     (`remote.upstream.gh-resolved=base`):

     ```sh
     cd ~/Codes/Lab/shepherdr && gh repo set-default fortunehan/shepherdr
     gh repo set-default --view                         # fortunehan/shepherdr
     ```

   - A merged Shepherdr task installs itself: the repo's after-accept command (`tasks.accept_command`), which
     Shepherdr runs in the main checkout once a task is Done (10 minutes at most, its outcome on the Done row):

     ```sh
     python3 - <<'EOF'
     import json, os
     p = os.path.expanduser("~/.config/shepherdr/settings.json")
     d = json.load(open(p))
     t = d.setdefault("repos", {}).setdefault("/Users/1403863/Codes/Lab/shepherdr", {}).setdefault("tasks", {})
     t["accept_command"] = 'git pull --ff-only && "$HOME/.local/bin/shepherdr" update'
     json.dump(d, open(p, "w"), indent=2)
     EOF
     shepherdr-task config --folder ~/Codes/Lab/shepherdr | grep accept_command   # ... (repo)
     ```

   - Feedback never filed upstream: `everywhere.agents.feedback` is `false` today and carries over; check it still
     is. To file to the fork instead, set `"feedback": true` and `"feedback_repo": "fortunehan/shepherdr"` in
     `everywhere.agents`.

   - An ADO repo whose `develop` is retired: its base, the same way as the accept command, with
     `t["base"] = "main"` under that repo's folder. `shepherdr-task config --folder <it>` then shows
     `tasks.base: "main" (repo)`. Repos that still use `develop` need nothing.

   - Azure DevOps access: `~/.config/shepherdr/ado.json` (proxy, `ca_file`) carries over. The PAT comes from
     `AZURE_DEVOPS_PAT` or git's own credential; check git answers without asking:
     `printf 'protocol=https\nhost=dev.azure.com\n\n' | GIT_TERMINAL_PROMPT=0 git credential fill >/dev/null && echo ok`.

   - Optional, in the web app's Settings › Fork: `fork.language` (empty follows you), `fork.slug_max` (40),
     `fork.fix_rounds` (3).

6. **The Work Item rule, in your own files.** Shepherdr never edits them (no agent may: AGENTS.md). Add to your
   global `~/.claude/CLAUDE.md` and to the AGENTS.md your Codex reads (`~/.codex/AGENTS.md`) something like:

   > In an Azure DevOps repo (origin on dev.azure.com), ask me for the task's Work Item ID before adding or starting
   > it, never reuse another one, and start it with `--branch feature/<wid>-<slug>`.

7. **Start the local gate and bookmark it.**

   ```sh
   bun ~/.local/share/shepherdr/service/local-gate.ts     # foreground; Ctrl+C or closing the terminal stops it
   ```

   Open `http://127.0.0.1:7790/` and bookmark it. Run the command again each time you want the web app.

8. **Know what changed on the phone.** Until Ovis is adapted to 3.2 (its own task), the phone has plain terminals
   only: Shepherdr's chats and Assistants now run in herdr-core's `shepherdr` session with `shepherdr.*` labels, and
   the Herdr window's chat blocks are gone, so Ovis' Shepherdr views read nothing.

9. **Leave v2 alone.** Don't start anything from `~/Codes/Lab/shepherdr_v2`; it stays as a reference. What 3.1 put
   in the Herdr app is in the update's backup folder.

Not ported on purpose, so gone after the cutover: the translate button, ad-hoc review and the Annotator, Changes
against any ref, per-repo `git config herdr.*` settings, Assistant notes, doctor's dcg check, plugin skills in the
slash menu, Cmd+Shift+L, plus what 3.2 itself dropped (Autopilot, Tasks at once, automatic retry; see
[upgrading.md](upgrading.md#from-31-to-32)).
