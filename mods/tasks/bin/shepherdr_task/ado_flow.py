"""Azure DevOps from ready to Done (fork, docs/adr/0004: the pull request is opened by the task's agent).

- ready (finalize): nothing pushed, no pull request. Merge "ask me first": Ready, for the person's Accept. "After
  checks" or "on its own": the hand-off at once.
- The hand-off (hand_off): the task's agent is told (tell(): started again with the message when it is gone) to open
  its pull request with the ado-push-pr skill, into the task's base, auto-complete on, then record it with
  `shepherdr-task pr`. The task reads Merging meanwhile (merge_requested).
- `pr` (cmd_pr): checked live (its branch, the accepted commit, its base), auto-complete turned on if the skill left
  it off; then Merging with "Waiting for Azure DevOps" (pr["wait"]) until Azure DevOps merges it.
- A failing check or a conflict (watch): a fix round, its agent told to fix it and git push (never force-push, no
  ready); at most fork.fix_rounds, then the person. `status --cant-fix "<why>"`: the person at once.
- Merged: Done, the main checkout pulls its base (github.update_main), the space's after-accept command runs (finish).
- Mark as done is upstream's: Done, its pull request left as it is in Azure DevOps, nothing pulled.
- Azure DevOps unreachable: the task stays as it is, its line saying so (pr["ado_error"] has why).

The task's own record: t["ado"] = {asked, head (the commit handed off), rounds, fix_head, fix_at, last_failure,
stuck_head}."""

import os
import re
import shlex
import urllib.parse

from . import ado
from .base import Fail, git, now, PR_EVERY
from .agents import busy_again, detail, live_agents, quiet_since, ready_turns, status_word, STARTING_MS
from .github import _ASK, answer, BAD, checks_state, finish, merged_here, released, update_main
from .settings import merge_policy
from .fork_settings import fork_setting
from .launch import own_path
from .store import open_store
from .output import say, view
from .commands import back_to_work, branch_tip, in_base, READY_BUT, tell, workers

WAITING = "Waiting for Azure DevOps"
UNREACHABLE = "Waiting for Azure DevOps (can't reach it now)"
OPEN_FAILED = "Couldn't open the pull request"
CANT_FIX = "Its agent can't fix it"
ROUNDS_OUT = "Checks still fail after"
NO_PUSH = "Its agent ended its turn without pushing a fix"
NOT_TOLD = "Its agent couldn't be told about a failing check"
AUTO_FAILED = "Couldn't turn on auto-complete in Azure DevOps"
AUTO_OFF = "Auto-complete is off in Azure DevOps: turn it on there"
ABANDONED = "The pull request was abandoned in Azure DevOps. Reactivate it there, or mark the task as done."
REVIEWED = "A reviewer in Azure DevOps asked for changes"
# Needs you until its pull request's head moves (a fix pushed), whatever its checks say meanwhile.
STUCK = (CANT_FIX, ROUNDS_OUT, NO_PUSH, NOT_TOLD)
OURS = STUCK + (OPEN_FAILED, AUTO_FAILED, AUTO_OFF, ABANDONED, REVIEWED)
QUIET_MS = 20_000  # its agent quiet this long after a request, with nothing done: the person


def base_of(t):
    return t.get("base") or "main"


def own_pr(t):
    pr = t.get("pr") or {}
    return pr if pr.get("number") and ado.owns(pr.get("repo")) else None


def ref_words(s, t):
    return s.ref(t), own_path(), shlex.quote(s.loc["folder"])


def needs(t, why):
    t["attention"], t["attention_at"] = why, max(now(), ((t.get("progress") or {}).get("set") or 0) + 1)
    for k in ("merge_requested", "handed_at"):
        t.pop(k, None)


# ---- ready and Accept -------------------------------------------------------------------------

def finalize(s, t):
    """commands.finalize for a repo on Azure DevOps: what ready says, or None (nothing to merge: upstream's Ready)."""
    wt = t.get("worktree")
    if t.get("mode") != "worktree" or not wt or t.get("nothing_to_merge") or not os.path.isdir(wt):
        return None
    t["state"], t["ready_at"] = "ready", now()
    for k in ("attention", "review", "auto_merge", "merge_failed", "merge_failed_at"):
        t.pop(k, None)
    s.dirty = True
    name = s.name(t)
    pr = own_pr(t)
    if pr:
        merging(s, t)
        return (f"{name} is ready: its pull request #{pr['number']} is open on Azure DevOps ({pr.get('url')}) and merges there "
                "by itself once its checks and reviewers pass. A check that fails comes back to you.")
    if merge_policy(s, t) in ("auto", "checks"):
        try:
            hand_off(s, t, None, by_settings=True)
        except Fail as e:
            return f"{name} {READY_BUT} {e} Tell the person."
        return f"{name} is ready. Settings merge it without asking the person, so open its pull request now: the next message says how."
    for k in ("merge_requested", "ado"):
        t.pop(k, None)
    return (f"{name} is ready. On Azure DevOps nothing is pushed yet: the person reviews the branch here, and once they "
            "accept it you are asked to open its pull request.")


def open_msg(s, t, head, by_settings=False):
    """What the task's agent is told at the hand-off."""
    ref, ht, folder = ref_words(s, t)
    title = t.get("title") or ""
    who = (f"The person's settings merge \"{title}\" without asking them (Merge: on its own or after checks)." if by_settings
           else f"The person accepted \"{title}\".")
    return (f"{who} Open its pull request now with the ado-push-pr skill: push {t['branch']} from {t['worktree']} to the "
            f"remote branch of the same name and create its pull request into {base_of(t)} (the task's base branch, even when "
            f"the repository's default branch is another one), with auto-complete on. Follow the skill's own steps for the "
            f"work item, the title and the repository's pull request template. Don't add, change or rebase commits: push "
            f"exactly commit {head}; if `git -C {shlex.quote(t['worktree'])} rev-parse HEAD` says another, push nothing and say "
            f"why with --cant-fix (below).\n"
            f"Once it exists, record it: `{ht} pr {ref} --folder {folder} --url <its URL>`. Shepherdr then waits for Azure "
            f"DevOps to merge it and sends you any check that fails.\n"
            f"If you can't create it (the skill missing, no valid work item, the push refused, a sign-in failing), don't open "
            f"it any other way: run `{ht} status {ref} --folder {folder} \"Couldn't open the pull request\" --cant-fix "
            f"\"<why, in one line>\"` and end your turn. The person decides what happens next.")


def hand_off(s, t, args, by_settings=False):
    """Its agent opens its pull request (resumed or started again with the message when it is gone). Merging until it
    records it. Returns (terminal, started); Fail (the task Needs you) when its agent can't be told."""
    tip, said = branch_tip(s, t), t.get("head")
    if said and tip and tip != said:
        needs(t, f"{OPEN_FAILED}: {t.get('branch')} moved to {tip[:7]} since it said ready at {said[:7]}; its agent says ready again")
        s.dirty = True
        raise Fail(t["attention"])
    head = said or tip
    t["ado"] = {**{k: v for k, v in (t.get("ado") or {}).items() if k in ("rounds",)}, "asked": now(), "head": head}
    for k in ("attention", "attention_at", "attention_head"):
        t.pop(k, None)
    t["merge_requested"] = t["handed_at"] = now()
    s.dirty = True
    try:
        return tell(s, t, open_msg(s, t, head, by_settings), args)
    except Fail as e:
        needs(t, f"{OPEN_FAILED}: couldn't reach its agent: {e}")
        raise Fail(t["attention"])


def accept(args, merge=False):
    """The person's Accept (merge: shepherdr-task merge) on a task in a repo on Azure DevOps. False when there is nothing
    to merge (upstream's Accept: done). Else the hand-off, or what already happens; True once said."""
    error = back = None
    with open_store(args) as s:
        t = s.find(args.id)
        wt = t.get("worktree") if t.get("mode") == "worktree" else None
        pr = own_pr(t)
        if not pr and (not wt or t.get("nothing_to_merge") or merged_here(s, t) or in_base(s, t)):
            return False
        name = s.name(t)
        if not merge and t["state"] != "ready":
            raise Fail(f"{name} isn't ready ({t['state']}); only a Ready task can be accepted.")
        if busy_again(t, [detail(k) for k in live_agents(s.key(t))]):
            back = back_to_work(s, t, "its agent is at work again", auto=True)
        elif pr:
            text = f"{name}: its pull request #{pr['number']} merges in Azure DevOps by itself (auto-complete); nothing to do here."
        elif (t.get("ado") or {}).get("asked") and not t.get("attention"):
            text = f"{name}: its agent was already asked to open its pull request on Azure DevOps; nothing changed."
        else:
            t["accepted_at"] = now()
            try:
                sent, started = hand_off(s, t, args)
                text = (f"{name} accepted: its agent {sent}" + (" (a new agent)" if started else "") + " opens its pull request "
                        "on Azure DevOps, auto-complete on. It shows Merging until Azure DevOps merges it.")
            except Fail as e:
                t.pop("accepted_at", None)
                error = str(e)
        v = view(s, t)
    if back:
        raise Fail(f"{name} is working again: its agent took up more work after it said ready. Accept it once it says ready again.")
    if error:
        raise Fail(error)
    say(args, {**v, "accepted": "handed"}, text)
    return True


# ---- `pr` and `status --cant-fix` -------------------------------------------------------------

PR_NUMBER = re.compile(r"/pullrequest/(\d+)(?:[/?#]|$)", re.I)


def merging(s, t):
    """Its pull request recorded: Merging, "Waiting for Azure DevOps", its agent's turns and commit taken as they are
    now (its own push is no new work: tick's back_pass)."""
    t["state"], t["ready_at"] = "ready", t.get("ready_at") or now()
    for k in ("merge_requested", "handed_at"):
        t.pop(k, None)
    t["pr"]["wait"], t["pr"]["checked"] = WAITING, 0
    t["ready_turns"] = ready_turns(live_agents(s.key(t)))
    wt = t.get("worktree")
    if wt and os.path.isdir(wt):
        t["head"] = git(wt, "rev-parse", "HEAD")[1] or t.get("head")
    s.dirty = True


def cmd_pr(args):
    """shepherdr-task pr <id> --url <its URL> (or --number N): the task's agent records the pull request it opened on
    Azure DevOps after its hand-off. Checked live: its branch, the commit handed off, its base."""
    n = args.number
    if n is None:
        m = PR_NUMBER.search(str(args.url or ""))
        if not m:
            raise Fail("Give the pull request's URL (…/_git/<repo>/pullrequest/<number>) with --url, or --number.")
        n = int(m.group(1))
    with open_store(args) as s:
        t = s.find(args.id)
        repo = ado.github(s)
        if not repo:
            raise Fail(f"{s.name(t)}'s folder isn't on Azure DevOps: `pr` records Azure DevOps pull requests only.")
        name, ref = s.name(t), s.ref(t)
        repo_name = ado.parts(repo)[2].lower()
        if args.url and f"/_git/{repo_name}/pullrequest/" not in urllib.parse.unquote(str(args.url)).lower():
            raise Fail(f"That URL isn't a pull request of {repo[len(ado.PREFIX):]} ({ado.web(repo)}/pullrequest/<number>).")
        if t["state"] not in ("ready", "running") or t.get("merged"):
            raise Fail(f"{name} isn't waiting for its pull request ({t['state']}).")
        if t.get("pr"):
            if int(t["pr"].get("number") or 0) != int(n):
                raise Fail(f"{name} already has pull request #{t['pr']['number']}.")
            say(args, view(s, t), f"{name}: pull request #{n} is already recorded; nothing changed.")
            return
        head = (t.get("ado") or {}).get("head")
        if not (t.get("ado") or {}).get("asked") or not head:
            raise Fail(f"{name} wasn't handed off yet: its pull request is opened only once the person accepts it (or the "
                       "merge setting merges it without asking), and you're told then. Say ready and wait.")
        branch, base = t.get("branch"), base_of(t)
        auto, why = True, ""
        with released(s):
            try:
                v = ado.view(repo, n)
            except ado.AdoError as e:
                raise Fail(f"Couldn't read pull request #{n} on Azure DevOps: {e}. Nothing recorded; try again.")
            problem = (f"Pull request #{n} is from {v.get('headRefName')}, not {name}'s branch {branch}." if v.get("headRefName") != branch
                       else f"Pull request #{n} is abandoned." if v.get("state") == "CLOSED"
                       else f"Pull request #{n} goes into {v.get('baseRefName')}, but {name} merges into {base}: change its target "
                            f"branch to {base} in Azure DevOps, then run this again." if v.get("baseRefName") != base
                       else f"Pull request #{n} is at {str(v.get('headRefOid'))[:7]}, but {branch} was handed off at {head[:7]}: "
                            "push that commit (git push), then run this again." if v.get("headRefOid") != head and v.get("state") == "OPEN"
                       else None)
            if not problem and v.get("state") == "OPEN" and not v.get("autoComplete"):
                auto, why = ado.auto_complete(repo, n, v.get("title") or t.get("title") or "")
        if problem:
            raise Fail(problem)
        if (t.get("ado") or {}).get("head") != head or t.get("pr") or t["state"] not in ("ready", "running"):
            raise Fail(f"{name} changed while Azure DevOps was asked: nothing recorded. Run `{own_path()} show {ref}` and follow "
                       "what it says now.")
        t["pr"] = {"number": int(n), "url": ado.pr_url(repo, n), "repo": repo}
        for k in ("attention", "attention_at", "attention_head"):
            t.pop(k, None)
        if v.get("state") == "MERGED":
            t["merged"] = True
            update_main(s, t)
            finish(s, t, even_if_busy=True)
            text = f"{name}: pull request #{n} recorded; it is merged already, so the task is done."
        else:
            merging(s, t)
            if not auto:
                needs(t, f"{AUTO_FAILED}: {why}")
                text = f"{name}: pull request #{n} recorded, but {AUTO_FAILED.lower()}: {why}. The person takes it from here."
            else:
                text = (f"{name}: pull request #{n} recorded; Azure DevOps merges it by itself once its checks and reviewers pass "
                        "(auto-complete is on). A check that fails comes back to you. End your turn.")
        s.dirty = True
        out = view(s, t)
    say(args, out, text)


def cant_fix(s, t, why):
    """status --cant-fix: its agent can't open its pull request, or fix its failing checks. Needs you with why (and the
    last failure), until its pull request's head moves (a fix pushed)."""
    a = t.get("ado") or {}
    pr = own_pr(t)
    if not (pr or a.get("asked")):
        raise Fail("--cant-fix answers a hand-off on Azure DevOps (opening its pull request, or a fix round); this task "
                   "has none. Say what blocks you in your chat instead.")
    if not getattr(s, "write", True):
        raise Fail("The task list is busy right now: run this again in a moment.")
    why = " ".join(str(why or "").split())[:300] or "it didn't say why"
    if not pr:
        needs(t, f"{OPEN_FAILED}: {why}")
    else:
        last = a.get("last_failure") or {}
        needs(t, f"{CANT_FIX}: {why}" + (f" Last failure: {last['text']}" if last.get("text") else ""))
        t.setdefault("ado", {})["stuck_head"] = last.get("head") or pr.get("head_sha") or t.get("head")
    s.dirty = True


def add_cli(cmd, status):
    status.add_argument("--cant-fix", metavar="WHY", help="Azure DevOps: you can't do what Shepherdr handed you (open its pull "
                                                           "request, fix its checks): why, in one line; the person takes over")
    c = cmd("pr", cmd_pr, "Azure DevOps: record the pull request you opened after the hand-off (ado-push-pr); Shepherdr then "
                          "waits for Azure DevOps to merge it")
    g = c.add_mutually_exclusive_group(required=True)
    g.add_argument("--url", help="its URL: https://dev.azure.com/<org>/<project>/_git/<repo>/pullrequest/<number>")
    g.add_argument("--number", type=int, help="its number")


# ---- the scheduler's pass ---------------------------------------------------------------------

def facts(s, t, report):
    """tick.facts for a task in the Azure DevOps flow (its pull request recorded, or handed off): True once looked at.
    Any other task (still at work, or Ready for Accept): False, upstream's facts() look at it."""
    if own_pr(t):
        watch(s, t, report)
        return True
    if (t.get("ado") or {}).get("asked") and not t.get("pr"):
        opening(s, t, report)
        return True
    return False


def quiet_after(live, at):
    """Its agents all idle, and quiet for QUIET_MS since a request made at `at`."""
    quiet = quiet_since(live)
    return bool(live) and all(status_word(k) in ("idle", "done") for k in live) and quiet > at and now() - quiet >= QUIET_MS


def opening(s, t, report):
    """Handed off, no pull request recorded yet: its agent gone (past its start), or quiet after the request without
    recording one or saying why, needs the person (Accept hands it off again)."""
    at = (t.get("ado") or {}).get("asked") or 0
    if t["state"] != "ready" or t.get("attention"):
        return
    live = workers(s, t)
    if not live:
        if now() - at < STARTING_MS:
            return
        why = "its agent stopped before it opened one"
    elif quiet_after(live, at):
        why = f"its agent ended its turn without recording one ({own_path()} pr) or saying why"
    else:
        return
    needs(t, f"{OPEN_FAILED}: {why}")
    s.dirty = True
    report["attention"].append(t["id"])


def watch(s, t, report):
    """Its recorded pull request, read every PR_EVERY: merged, Done; abandoned, Needs you; a failing check or a conflict,
    a fix round; else Merging, waiting for Azure DevOps."""
    pr = t["pr"]
    if t["state"] not in ("ready", "running") or now() - pr.get("checked", 0) < PR_EVERY:
        return
    pr["checked"] = now()
    s.dirty = True
    v = answer("view", pr.get("repo"), pr.get("number"))
    if v is _ASK or v is None:
        v = ado.pr_view(t)
    if not v:
        if t["state"] == "ready":
            pr["wait"] = UNREACHABLE
        report.setdefault("github_error", []).append(f"{s.ref(t)}: Azure DevOps: {pr.get('ado_error') or 'no answer'}")
        return
    pr.pop("ado_error", None)
    word = checks_state(v)
    if word:
        pr["checks"] = word
    else:
        pr.pop("checks", None)
    if v.get("state") == "MERGED":
        from .tick import merge_held
        if merge_held(s, t):
            return
        t["merged"] = True
        update_main(s, t)
        finish(s, t)
        report["done"].append(t["id"])
        return
    if v.get("state") == "CLOSED":
        pr["closed"] = True
        if t.get("attention") != ABANDONED:
            needs(t, ABANDONED)
            report["attention"].append(t["id"])
        return
    pr.pop("closed", None)
    a = t.setdefault("ado", {})
    head = v.get("headRefOid") or None
    if head and head != pr.get("head_sha"):
        pr["head_sha"] = head
    if str(t.get("attention") or "").startswith(STUCK):
        if not head or head == a.get("stuck_head"):
            return
        for k in ("attention", "attention_at"):
            t.pop(k, None)
        a.pop("stuck_head", None)
    failed = [c for c in v.get("statusCheckRollup") or [] if not c.get("reviewer")
              and (c.get("conclusion") or c.get("state") or "").upper() in BAD]
    conflict = v.get("mergeable") == "CONFLICTING"
    if failed or conflict:
        fix_round(s, t, failed, conflict, head, report)
        return
    votes = [c.get("name") for c in v.get("statusCheckRollup") or [] if c.get("reviewer")
             and (c.get("conclusion") or "").upper() in BAD]
    if votes:
        # a person's call, never a fix round
        why = f"{REVIEWED}: {', '.join(votes[:3])}"
        if t.get("attention") != why:
            needs(t, why)
            report["attention"].append(t["id"])
        return
    if str(t.get("attention") or "").startswith(OURS):
        if t["attention"] == AUTO_OFF and not v.get("autoComplete"):
            return
        for k in ("attention", "attention_at"):
            t.pop(k, None)
    if not v.get("autoComplete"):
        needs(t, AUTO_OFF)
        report["attention"].append(t["id"])
        return
    if t.get("merge_requested") and a.get("fix_head"):
        live = workers(s, t)
        if not any(status_word(k) == "working" for k in live) and (head != a["fix_head"] or not live):
            # its fix pushed and its agent between turns: Merging again, its push no new work (back_pass)
            merging(s, t)
    if t["state"] == "ready" and not t.get("merge_requested"):
        pr["wait"] = WAITING


def fix_round(s, t, failed, conflict, head, report):
    """A failing check or a conflict on its pull request: one more fix round for its agent (told, started again when
    gone), or, its rounds used up (fork.fix_rounds), Needs you with the last failure."""
    a = t.setdefault("ado", {})
    pr = t["pr"]
    names = ", ".join(c.get("name") or "a check" for c in failed[:5]) or f"it conflicts with {base_of(t)}"
    url = next((c.get("detailsUrl") for c in failed if c.get("detailsUrl")), None)
    a["last_failure"] = {"text": names + (f" ({url})" if url else ""), "head": head, "at": now()}
    limit = fork_setting(s, "fix_rounds", t.get("space"))[0]
    used = int(a.get("rounds") or 0)
    if head and a.get("fix_head") == head and used:
        # the push its last round was about still fails: its round goes on, unless its agent went quiet on it
        live = workers(s, t)
        if t.get("attention") or not (not live and now() - (a.get("fix_at") or 0) >= STARTING_MS or quiet_after(live, a.get("fix_at") or 0)):
            return
        needs(t, f"{NO_PUSH}: {names}")
        a["stuck_head"] = head
        report["attention"].append(t["id"])
        return
    if used >= limit:
        needs(t, f"{ROUNDS_OUT} {used} fix round{'' if used == 1 else 's'}: {names}")
        a["stuck_head"] = head
        report["attention"].append(t["id"])
        return
    a.update(rounds=used + 1, fix_head=head, fix_at=now())
    pr.pop("wait", None)
    t["merge_requested"] = t["handed_at"] = now()
    s.dirty = True
    ref, ht, folder = ref_words(s, t)
    what = (f"its checks fail: {a['last_failure']['text']}" if failed else "") + \
        ((" and " if failed else "") + f"it conflicts with {base_of(t)}" if conflict else "")
    msg = (f"Fix round {used + 1} of {limit} for \"{t.get('title') or ''}\": its pull request #{pr['number']} on Azure DevOps "
           f"merges by itself once it passes, but {what}. Find out why, fix it in {t.get('worktree')}"
           + (f" (merge {base_of(t)} into {t.get('branch')} and resolve the conflicts; no rebase)" if conflict else "")
           + ", run the checks, commit and push to its branch (`git push`; never force-push, and don't run ready): its checks run "
           f"again on the push.\nIf it isn't something you can fix (outside your change, the base is red too, a service down), "
           f"run `{ht} status {ref} --folder {folder} \"Can't fix the checks\" --cant-fix \"<why, in one line>\"` and end your "
           f"turn. After {limit} rounds the person takes over.")
    try:
        sent, _ = tell(s, t, msg, None)
    except Fail as e:
        needs(t, f"{NOT_TOLD}: {names} ({e})")
        a["stuck_head"] = head
        report["attention"].append(t["id"])
        return
    report.setdefault("fix_rounds", []).append({"task": s.ref(t), "round": used + 1, "of": limit, "to": sent})
