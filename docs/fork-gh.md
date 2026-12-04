# Fork: gh through git's proxy, with a timeout

`mods/tasks/bin/shepherdr_task/ghnet.py` runs every `gh` call shepherdr-task's `github.gh()` makes (pull requests,
checks, merges, the merge queue, GitHub news, `ghnews.py` and `systemic.py` alike).

- **Proxy.** `git config --get-urlmatch http.proxy https://github.com/`, read in the call's folder (so a repo's own
  config wins over the global one), becomes `HTTPS_PROXY` (and `https_proxy`) in gh's environment. A value without a
  scheme gets `http://`. No proxy, or an empty one for github.com: gh's environment is left as it is.
- **Timeout.** gh is killed, with everything it started, after 45 s (`SHEPHERDR_TASK_GH_TIMEOUT` seconds, for
  tests). The call then fails with exit 124 and "gh timed out ..."; that text is not one of `github.SETTLED`, so the
  repo is never remembered as "not on GitHub", and the pass leaves the task as it was. The next pass asks again
  (a pull request's read keeps upstream's one-a-minute pace: `pr.checked`).

## Hooks in upstream files

| Upstream file | Lines | Change |
| --- | --- | --- |
| `shepherdr_task/github.py` | +1 (12) | `from . import ghnet` |
| `shepherdr_task/github.py` | 1 changed (20) | `gh()`: `run(...)` becomes `ghnet.run(...)` |
| `shepherdr_task/__init__.py` | +1 (14) | module list: `ghnet` |

## Left as they are

gh calls outside `github.gh()`: feedback (`feedback.py`, run by hand), the doctor (`bin/shepherdr`) and the service
(`service/worktree.ts`).

## Tests

`test/test_ghnet.py`: the fake gh sees git's proxy for GitHub (global, plain `http.proxy`, the repo's own) and none
without one or with one only for another host; a hung gh and its child are killed after the timeout; a real
`shepherdr-task tick` over a Ready task with a pull request and a hung gh ends and leaves the task unchanged.
