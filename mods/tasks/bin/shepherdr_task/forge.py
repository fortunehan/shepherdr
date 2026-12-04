"""Forge dispatch (fork, docs/adr/0001): which forge a repo is on, and the pull-request work the engine does there
at ready, Accept, the scheduler's pass, pull request news, a stacked task's new base and proof.

The engine's modules keep upstream's `from .github import ...` lines and rebind the names below with one line after
them, so every pull-request call goes through here. Each answers for the forge that owns the repo id it is given,
else the task's pull request, else the folder's origin. GitHub is upstream's github.py, ghnews.py and systemic.py,
looked up at each call and run as they are. A repo no other forge owns keeps upstream's rule: on GitHub when gh says
so, else github() is None and its tasks merge locally.

Another forge adds itself to OTHERS as {"name", "host": a regex its remote URLs match, "module"}; its repo ids are
"<name>:...", and its module has each function below it is asked for."""

import re

from . import github as _github
from .base import git

GITHUB = re.compile(r"(?:^|[@/.])github\.com[:/]", re.I)
OTHERS = []


def origin_url(folder):
    """The URL of the repo's origin remote (else its first remote), or "" when it has none."""
    ok, url, _ = git(folder, "remote", "get-url", _github.remote_of(folder))
    return url if ok else ""


def kind(folder):
    """The forge the repo's origin is on: "github", another forge's name, or None (upstream's rule decides)."""
    url = origin_url(folder)
    if GITHUB.search(url):
        return "github"
    return next((f["name"] for f in OTHERS if f["host"].search(url)), None)


def _named(name):
    return next((f["module"] for f in OTHERS if f["name"] == name), None)


def _by_repo(repo):
    head, colon, _ = str(repo or "").partition(":")
    return _named(head) if colon else None


def _by_task(task):
    pr = (task or {}).get("pr") or (task or {}).get("pr_seen") or {}
    return _by_repo(pr.get("repo"))


def _by_list(s):
    if not OTHERS or s.loc.get("kind") != "repo":
        return None
    if not hasattr(s, "forge_kind"):
        s.forge_kind = kind(s.loc["folder"])
    return _named(s.forge_kind) if s.forge_kind != "github" else None


def _home(where):
    if where == "ghnews":
        from . import ghnews
        return ghnews
    if where == "systemic":
        from . import systemic
        return systemic
    return _github


def _on(name, s=None, task=None, repo=None, where="github"):
    other = (repo and _by_repo(repo)) or (task is not None and _by_task(task)) or (s is not None and _by_list(s))
    return getattr(other or _home(where), name)


# ---- the list's repo (every moment) ---------------------------------------------------------

def github(s):
    """The repo's id on its forge ("owner/name" on GitHub), or None: its tasks merge locally."""
    return _on("github", s=s)(s)


def github_unreachable(s):
    """Why the forge couldn't be asked about a repo that is there (github() said None), else None."""
    return _on("github_unreachable", s=s)(s)


# ---- ready ----------------------------------------------------------------------------------

def pr_open(s, task, repo, summary=None):
    return _on("pr_open", s, task, repo)(s, task, repo, summary)


def pr_adopt(task, repo):
    return _on("pr_adopt", task=task, repo=repo)(task, repo)


def pr_for_branch(task, repo):
    return _on("pr_for_branch", task=task, repo=repo)(task, repo)


def already_merged(s, task):
    return _on("already_merged", s, task)(s, task)


# ---- Accept ---------------------------------------------------------------------------------

def merge_method(repo):
    return _on("merge_method", repo=repo)(repo)


def merge_checks(task, v, now_=False):
    return _on("merge_checks", task=task)(task, v, now_=now_)


def watch_main(s, task, sha=None):
    return _on("watch_main", s, task)(s, task, sha)


# ---- the scheduler's pass: a pull request's state and checks --------------------------------

def pr_view(task):
    return _on("pr_view", task=task)(task)


def pr_merged(task, repo, any_base=False):
    return _on("pr_merged", task=task, repo=repo)(task, repo, any_base=any_base)


def note_checks(s, task, v):
    return _on("note_checks", s, task)(s, task, v)


def expected_checks(s, task, sha):
    return _on("expected_checks", s, task)(s, task, sha)


def required_checks(task):
    return _on("required_checks", task=task)(task)


def queue_entry(task):
    return _on("queue_entry", task=task)(task)


def queue_merge(task, head):
    return _on("queue_merge", task=task)(task, head)


def systemic_pass(s, report):
    return _on("systemic_pass", s, where="systemic")(s, report)


def dropped(s, t, v, since, report):
    return _on("dropped", s, t, where="systemic")(s, t, v, since, report)


# ---- pull request news ----------------------------------------------------------------------

def pr_comments(repo, n):
    return _on("pr_comments", repo=repo, where="ghnews")(repo, n)


def pr_news(s, t, v, report):
    return _on("pr_news", s, t, where="ghnews")(s, t, v, report)


def pr_deliver(s, t, report):
    return _on("pr_deliver", s, t, where="ghnews")(s, t, report)


def held_by_base(s, t, v):
    return _on("held_by_base", s, t, where="ghnews")(s, t, v)


def main_pass(s, report):
    return _on("main_pass", s, where="ghnews")(s, report)


# ---- a stacked task's new base --------------------------------------------------------------

def pr_push(s, task, repo):
    return _on("pr_push", s, task, repo)(s, task, repo)


def pr_list_head(repo, head):
    """stack.merged_base's `gh pr list --head` for another forge's repo: (ok, out, err); None on GitHub (gh runs)."""
    other = _by_repo(repo)
    return other.pr_list_head(repo, head) if other else None


def pr_retarget(pr, into):
    """stack.move's `gh pr edit --base` for another forge's pull request: (ok, out, err); None on GitHub (gh runs)."""
    other = _by_repo(pr.get("repo"))
    return other.pr_retarget(pr, into) if other else None


# ---- another forge's own flow (GitHub and local repos: None or False, upstream's code runs) ----

def _folder(args):
    """The other forge owning the list a command works on (its --folder, else the one its id names), or None."""
    if not OTHERS:
        return None
    from .store import open_store
    with open_store(args, write=False) as s:
        return _by_list(s)


def finalize(s, t):
    """commands.finalize: what ready says once the other forge handled it, else None."""
    other = _by_list(s)
    return other.finalize(s, t) if other else None


def accept(args):
    """commands.cmd_accept: True once the other forge handled the person's Accept (it said what happened)."""
    other = _folder(args)
    return bool(other and other.accept(args))


def merge(args):
    """commands.cmd_merge: True once the other forge handled it."""
    other = _folder(args)
    return bool(other and other.merge(args))


def facts(s, t, report):
    """tick.facts: True once the other forge looked at the task itself."""
    other = _by_task(t) or _by_list(s)
    return bool(other and other.facts(s, t, report))


def cant_fix(s, t, why):
    """commands.cmd_status --cant-fix: the task's agent can't do what its hand-off asked; the person takes over."""
    other = _by_task(t) or _by_list(s)
    if not other:
        from .base import Fail
        raise Fail("--cant-fix answers a hand-off on Azure DevOps (opening its pull request, or a fix round); this "
                   "task has none. Say what blocks you in your chat instead.")
    return other.cant_fix(s, t, why)


def default_base(s):
    """commands.set_base: a new task's base when no setting names one ("" on GitHub: the folder's current branch)."""
    other = _by_list(s)
    return other.default_base(s) if other else ""


def take_pr(repo):
    """commands.take_pr: refuses --pr for another forge's repo before gh is asked."""
    other = _by_repo(repo)
    if other:
        other.take_pr(repo)


def cli(cmd, status):
    """cli.py: `pr` (the task's agent records the pull request it opened) and status --cant-fix."""
    from . import ado_flow
    ado_flow.add_cli(cmd, status)


# Azure DevOps (fork, docs/adr/0004): ado.py, its flow in ado_flow.py.
from . import ado as _ado  # noqa: E402

OTHERS.append({"name": "ado", "host": _ado.HOST, "module": _ado})
