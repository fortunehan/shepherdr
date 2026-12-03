# Fork: the forge dispatch layer

`mods/tasks/bin/shepherdr_task/forge.py` decides which forge a repo is on and carries every pull-request call the
task engine makes. GitHub is upstream's own code (`github.py`, `ghnews.py`, `systemic.py`), looked up at each call and
run unchanged. A repo whose origin no other forge owns keeps upstream's rule: on GitHub when `gh` says so, else
`github()` is `None` and its tasks merge locally. Another forge (Azure DevOps, next) adds itself to `forge.OTHERS`;
its repo ids are `<name>:...` (`ado:<org>/<project>/<repo>`).

How a call is routed: the repo id it is given, else the task's pull request (`pr`, `pr_seen`), else the folder's
origin (`forge.kind()`: its `origin` remote, else its first). With `OTHERS` empty the origin is never read, so
GitHub and local repos run exactly as upstream.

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
  stay. Each runs only after the forge has named a GitHub repo. The ADO ticket has to step in before them:
  - `commands.take_pr`: `gh pr view` (line 331).
  - `commands.merge_now`: `gh pr ready` and `gh pr merge` (lines 1954-1955).
  - `stack.merged_base`: `gh pr list` (line 52).
  - `stack.move`: `gh pr edit --base` (line 112).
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
