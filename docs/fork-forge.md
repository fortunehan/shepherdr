# Fork: the forge dispatch layer

`mods/tasks/bin/shepherdr_task/forge.py` decides which forge a repo is on and carries every pull-request call the
task engine makes. GitHub is upstream's own code (`github.py`, `ghnews.py`, `systemic.py`), looked up at each call and
run unchanged. A repo whose origin no other forge owns keeps upstream's rule: on GitHub when `gh` says so, else
`github()` is `None` and its tasks merge locally. Azure DevOps (`ado.py`, its flow in `ado_flow.py`) is in
`forge.OTHERS`; its repo ids are `ado:<org>/<project>/<repo>`.

How a call is routed: the repo id it is given, else the task's pull request (`pr`, `pr_seen`), else the folder's
origin (`forge.kind()`: its `origin` remote, else its first). With `OTHERS` empty the origin is never read; with
Azure DevOps in it, a GitHub or local repo's calls still go to upstream's code, and the fork's own hooks below answer
`None` or `False` for them, so upstream's code runs.

## Hooks in upstream files

Each engine module keeps upstream's `from .github import ...` line and rebinds the names below right after it.
Function bodies are untouched (one exception in `tick.py`), so the tests' patches on those names still apply.

| Upstream file | Lines | Change | Names now from forge |
| --- | --- | --- | --- |
| `shepherdr_task/commands.py` | +2 (27-28) | import after the github one | `already_merged`, `expected_checks`, `github`, `github_unreachable`, `merge_checks`, `merge_method`, `note_checks`, `pr_adopt`, `pr_for_branch`, `pr_open`, `pr_view`, `watch_main` |
| `shepherdr_task/tick.py` | +3 (34-36) | import after the systemic one | `already_merged`, `dropped`, `expected_checks`, `github`, `held_by_base`, `main_pass`, `merge_checks`, `note_checks`, `pr_deliver`, `pr_for_branch`, `pr_merged`, `pr_news`, `pr_view`, `queue_entry`, `queue_merge`, `systemic_pass`, `watch_main` |
| `shepherdr_task/tick.py` | 2 changed (459, 463) | `prefetch()`: `github_mod.required_checks` and `ghnews_mod.pr_comments` become `forge.required_checks` and `forge.pr_comments` | `required_checks`, `pr_comments` |
| `shepherdr_task/stack.py` | +1 (13) | import after the github one | `github`, `pr_push` |
| `shepherdr_task/proof.py` | +1 (12) | import after the github one | `pr_view` |
| `shepherdr_task/__init__.py` | +2 (15-16) | module list: `forge` | none |

The Azure DevOps flow added these (each calls a function in `forge.py`, which asks the forge that owns the repo and
answers `None`/`False` for GitHub and local repos):

| Upstream file | Lines | Change | Why |
| --- | --- | --- | --- |
| `shepherdr_task/commands.py` | +1 (29) | `from . import forge` | |
| `shepherdr_task/commands.py` | 1 changed (223) | `set_base`: `space_base(...) or forge.default_base(s)` | a new task's base: develop when the ADO remote has one |
| `shepherdr_task/commands.py` | +1 (332) | `take_pr`: `forge.take_pr(repo)` before `gh pr view` | `--pr` refused on ADO |
| `shepherdr_task/commands.py` | +1 (1181) | `cmd_status`: `forge.cant_fix(...)` when `--cant-fix` | the person takes over |
| `shepherdr_task/commands.py` | +2 (1271-1272) | `finalize`: `forge.finalize(s, t)` first | ready: nothing pushed; checks/auto hand off |
| `shepherdr_task/commands.py` | +2 (2009-2010) | `cmd_merge`: `forge.merge(args)` first | the hand-off, never `merge_now` |
| `shepherdr_task/commands.py` | +2 (2081-2082) | `cmd_accept`: `forge.accept(args)` first | Accept hands off, never merges here |
| `shepherdr_task/tick.py` | +2 (156-157) | `facts`: `forge.facts(s, t, report)` first | Merging, fix rounds, Done |
| `shepherdr_task/stack.py` | +1 (14) | `from . import forge` | |
| `shepherdr_task/stack.py` | 1 changed (53) | `merged_base`: `forge.pr_list_head(repo, base) or gh(...)` | a stacked task's base on ADO |
| `shepherdr_task/stack.py` | 1 changed (113) | `move`: `forge.pr_retarget(pr, into) or gh(...)` | its pull request retargeted on ADO |
| `shepherdr_task/cli.py` | +2 (29, 335) | `from . import forge`; `forge.cli(cmd, c)` after `status`'s options | `pr` and `status --cant-fix` |
| `shepherdr_task/__init__.py` | +3 (15-16, 30) | module list: `ado`, `ado_flow` | |

## Call sites, by moment

- **ready**: `commands.cmd_ready` calls `already_merged` and `watch_main`. `commands.finalize` calls `github`, `github_unreachable`
  and `pr_open`. `commands.take_pr` (`--pr`) calls `github` and `github_unreachable`. `stack.merged_base` (for a
  stacked task) calls `github`.
- **Accept and merge**: `commands.cmd_accept` calls `github` and `pr_adopt`. `commands.own_open_pr` calls `github`,
  `github_unreachable` and `pr_for_branch`. `commands.merge_now` calls `pr_view`, `note_checks`, `merge_checks`,
  `expected_checks`, `merge_method` and `watch_main`.
- **Scheduler pass**: `tick.facts` calls `pr_view`, `note_checks`, `watch_main`, `merge_checks`, `expected_checks`
  and `already_merged`. `tick.seen_pr` calls `github` and `pr_for_branch`. `tick.squash_merged` calls `github` and
  `pr_merged`. `tick.prefetch` calls `github`, `pr_for_branch`, `pr_view`, `required_checks` and `pr_comments`.
  `tick.queue_pass`, `refuse_queue` and `back_in_queue` call `queue_entry`, `queue_merge` and `dropped`. The end of
  `tick.tick_turn` calls `systemic_pass` and `main_pass`.
- **Pull request news**: `tick.facts` calls `pr_news` and `held_by_base`. `tick.tick_turn` calls `pr_deliver`.
- **A stacked task's new base**: `stack.merged_base` calls `github`. `stack.move` calls `pr_push`.
- **Proof**: `proof.checks_of` calls `pr_view`.

## Left as they are

- **Raw `gh(...)` lines in upstream function bodies.** Tests patch `gh` in those very modules, so these lines must
  stay. Each runs only after the forge has named a GitHub repo; Azure DevOps steps in before them:
  - `commands.take_pr`: `gh pr view`: `forge.take_pr` refuses `--pr` on ADO first.
  - `commands.merge_now`: `gh pr ready` and `gh pr merge`: never reached on ADO (its `finalize`, Accept and merge are
    its own, and it never sets `auto_merge`).
  - `stack.merged_base`: `gh pr list`; `stack.move`: `gh pr edit --base`: `forge.pr_list_head` / `forge.pr_retarget`
    answer for ADO, `None` (so gh runs) for GitHub.
- **GitHub's own implementation.** These are what forge calls for GitHub: `github.py`, `ghnews.py`, and
  `systemic.py` (merge-queue failures).
- **Pure readers of a gh-shaped pull request**, imported from `github.py` as before: `pr_pending`, `pr_problem`,
  `checks_state`, `checks_missing`, `checks_since`, `pr_wait`, `needs_approval`, `queue_refusal`,
  `queue_dropped_why`, `_unsettled`, and the constants. An ADO module returns the same shape, so these work for it
  too.
- **`unqueue(q)`**: it gets only a queue entry, and that entry comes from `forge.queue_entry`.
- **Plain git helpers**: `finish`, `update_main`, `drop_branch`, `collision*`, `own_work`, `merged_here`, `landed`,
  `remote_of`, `released` and the `tidy_*` functions.
- **gh calls that have nothing to do with pull requests** (outside this layer's scope): the service reading a
  worktree (`service/worktree.ts`), the doctor's checks (`bin/shepherdr`) and feedback (`feedback.py`).

## Tests

`test/test_forge.py`:

- origin detection;
- routing to a forge in `OTHERS`, with GitHub's calls staying on upstream's code;
- a real `shepherdr-task` run on a repo that is not on GitHub: ready pushes nothing and Accept merges it locally.

## Azure DevOps (docs/adr/0004)

`ado.py` reads ADO pull requests through REST 7.1 and answers in gh's shapes (`pr_view`, `pr_for_branch`,
`pr_merged`, ...), so `github.pr_problem`, `checks_state` and the rest read them unchanged. Credentials: `AZURE_DEVOPS_PAT`,
else `pat` in `~/.config/shepherdr/ado.json`, else `git credential fill` (no prompt). The proxy, certificates, timeout and
merge strategy come from the same file. `ado_flow.py` is the flow:

- **ready**: nothing pushed, no pull request. Merge "ask me first": Ready. "After checks" or "on its own": the hand-off.
- **Accept** (ask): the hand-off. The task's agent is told (`commands.tell`: started again with the message when it is
  gone) to open its pull request with ado-push-pr into the task's base, auto-complete on, then run
  `shepherdr-task pr <task> --url <its URL>`. Merging (`merge_requested`) meanwhile.
- **`pr`**: checked live (branch, the commit handed off, base); auto-complete turned on when the skill left it off.
  Then Ready with `pr.wait` "Waiting for Azure DevOps": the Tasks panel's Working row reads that line (3.2's Merging).
- **A failing check or a conflict**: a fix round (`fork.fix_rounds`, default 3): its agent fixes and `git push`es (no
  force-push, no ready). Rounds used up, or `status --cant-fix "<why>"`: Needs you until the pull request's head moves.
- **Merged**: Done, `github.update_main` pulls the base in the main checkout, the space's after-accept command runs.
- **Mark as done**: upstream's `done`: its pull request stays as it is in ADO, nothing pulled.
- **ADO unreachable**: the task stays as it is; its line says "Waiting for Azure DevOps (can't reach it now)" and
  `pr.ado_error` has why.
- **Base**: the task's `--base`, else the repo's or space's Base branch setting, else `develop` when the ADO remote has
  one, else the folder's current branch.

Tests: `test/test_ado.py` (a real `shepherdr-task`, a fake hc, a gh that must never run, a fake ADO REST server on
127.0.0.1).
