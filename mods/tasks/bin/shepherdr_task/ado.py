"""Azure DevOps (fork, docs/adr/0004): a repo whose origin is on dev.azure.com or visualstudio.com, its pull requests
read through the ADO REST API 7.1 and answered in gh's shapes, so the engine's readers (github.pr_problem,
checks_state, ...) work on them unchanged. Its repo id is "ado:<org>/<project>/<repo>" wherever a GitHub one is
"owner/name". forge.py routes the engine's pull-request calls here; what the task does around them (hand-off, `pr`,
Merging, fix rounds, Done) is ado_flow.py.

Settings: ~/.config/shepherdr/ado.json (SHEPHERDR_TASK_ADO: another file), all optional:
{"proxy": "http://127.0.0.1:7890", "pat": "...", "ca_file": "~/certs.pem", "timeout": 10, "merge": "squash",
 "repos": {"<org>/<project>/<repo>": {"merge": "noFastForward"}}}.
Credentials, the first found: AZURE_DEVOPS_PAT, ado.json's "pat", then git's own (git credential fill, never asking).
Never an agent's sign-in. The proxy: ado.json's (""), else the one git uses for dev.azure.com, else the environment's.

Every answer is text someone else chose: only known fields are read."""

import base64
import json
import os
import re
import socket
import ssl
import subprocess
import urllib.error
import urllib.parse
import urllib.request

from .base import Fail, git, HOME, now, WHERE
from .github import landed, last_tip, merged_here, released, remote_of

PREFIX = "ado:"
HOST = re.compile(r"(?:^|[@/.])(?:dev\.azure\.com|visualstudio\.com)[:/]", re.I)
CONFIG = os.environ.get("SHEPHERDR_TASK_ADO") or os.path.join(WHERE.roots["config"], "ado.json")
# A test's fake Azure DevOps (http://127.0.0.1:<port>) instead of https://dev.azure.com.
API_ROOT = (os.environ.get("SHEPHERDR_TASK_ADO_API") or "https://dev.azure.com").rstrip("/")
API = "7.1"
TIMEOUT = 10
BUILD_POLICY = "0609b952-1397-4640-95ec-e00a01b2c241"
# Minimum number of reviewers, Required reviewers: one still to be met is an approval it waits for, not a check.
REVIEWER_POLICIES = {"fa4e907d-c16b-4a4c-9dfa-4906e5d171dd", "fd2167ab-b0be-447a-8ec8-39368250530e"}


class AdoError(Exception):
    """kind: auth (no or refused credentials), forbidden (HTTP 403: usually a missing proxy), timeout, network or
    http (any other refusal)."""

    def __init__(self, kind, text):
        super().__init__(text)
        self.kind = kind


# ---- which repo -------------------------------------------------------------------------------

REMOTES = (
    r"(?:ssh://)?[^@/\s]+@(?:ssh\.dev\.azure\.com|vs-ssh\.visualstudio\.com)[:/]v3/([^/]+)/([^/]+)/([^/]+?)/?",
    r"https://(?:[^@/\s]+@)?dev\.azure\.com/([^/]+)/([^/]+)/_git/([^/?#]+?)/?",
    r"https://(?:[^@/\s]+@)?([^./@\s]+)\.visualstudio\.com/(?:DefaultCollection/)?([^/]+)/_git/([^/?#]+?)/?",
)


def _name_ok(name):
    return bool(name) and name not in (".", "..") and not re.search(r"[\x00-\x1f\x7f/\\?#]", name)


def parse_remote(url):
    """(org, project, repo) of an Azure DevOps remote URL, percent-decoded; None for any other."""
    for pattern in REMOTES:
        m = re.fullmatch(pattern, (url or "").strip(), re.I)
        if m:
            names = tuple(urllib.parse.unquote(x) for x in m.groups())
            return names if all(_name_ok(n) for n in names) else None
    return None


def repo_in(folder):
    """"ado:<org>/<project>/<repo>" for a folder whose origin (else first remote) is on Azure DevOps, else None."""
    ok, url, _ = git(folder, "remote", "get-url", remote_of(folder))
    found = parse_remote(url) if ok else None
    return PREFIX + "/".join(found) if found else None


def owns(repo):
    return isinstance(repo, str) and repo.startswith(PREFIX)


def parts(repo):
    org, project, name = repo[len(PREFIX):].split("/", 2)
    return org, project, name


def _q(text):
    return urllib.parse.quote(text, safe="")


def web(repo):
    org, project, name = parts(repo)
    return f"https://dev.azure.com/{_q(org)}/{_q(project)}/_git/{_q(name)}"


def pr_url(repo, n):
    return f"{web(repo)}/pullrequest/{int(n)}"


def api(repo, path, version=API, **query):
    org, project, _ = parts(repo)
    return f"{API_ROOT}/{_q(org)}/{_q(project)}/_apis/{path}?" + urllib.parse.urlencode({**query, "api-version": version})


def git_api(repo, path, **query):
    return api(repo, f"git/repositories/{_q(parts(repo)[2])}/{path}", **query)


# ---- settings, credentials, proxy -------------------------------------------------------------

def config():
    try:
        with open(CONFIG) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def repo_config(repo):
    c = config()
    own = c.get("repos").get(repo[len(PREFIX):]) if isinstance(c.get("repos"), dict) else None
    return {**c, **(own if isinstance(own, dict) else {})}


def _short(path):
    return path.replace(HOME, "~", 1)


def _basic(user, password):
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


_creds = {}


def git_credential(repo):
    """(username, password) git keeps for the repo (its credential helper), never asking anyone; None when none."""
    org, project, name = parts(repo)
    ask = f"protocol=https\nhost=dev.azure.com\npath={org}/{project}/_git/{name}\n\n"
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "GIT_ASKPASS": "", "SSH_ASKPASS": ""}
    try:
        r = subprocess.run(["git", "credential", "fill"], input=ask, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True, env=env, cwd=HOME, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    got = dict(line.split("=", 1) for line in r.stdout.splitlines() if "=" in line) if r.returncode == 0 else {}
    return (got.get("username") or "", got["password"]) if got.get("password") else None


def credentials(repo, fresh=False):
    """(Authorization header, where it came from), or (None, None)."""
    pat = (os.environ.get("AZURE_DEVOPS_PAT") or "").strip()
    if pat:
        return _basic("", pat), "AZURE_DEVOPS_PAT"
    pat = str(config().get("pat") or "").strip()
    if pat:
        return _basic("", pat), _short(CONFIG)
    key = parts(repo)[0].lower()
    if fresh or key not in _creds:
        _creds[key] = git_credential(repo)
    return (_basic(*_creds[key]), "git credential fill") if _creds[key] else (None, None)


def proxy(repo):
    """The proxy URL or None: ado.json's "proxy" ("" for none), else git's for the org, else the environment's."""
    c = config()
    if "proxy" in c:
        return str(c["proxy"] or "").strip() or None
    ok, out, _ = git(HOME, "config", "--get-urlmatch", "http.proxy", f"https://dev.azure.com/{_q(parts(repo)[0])}/")
    if ok and out.strip():
        return out.strip()
    return urllib.request.getproxies().get("https")


def ca_file():
    c = config()
    if c.get("ca_file"):
        return os.path.expanduser(str(c["ca_file"]))
    ok, out, _ = git(HOME, "config", "--get-urlmatch", "http.sslCAInfo", "https://dev.azure.com/")
    if ok and out.strip():
        return os.path.expanduser(out.strip())
    return os.environ.get("REQUESTS_CA_BUNDLE") or None


def redact(url):
    return re.sub(r"//[^@/]*@", "//", url or "")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is Azure DevOps sending the request to its sign-in page: refused credentials."""

    def redirect_request(self, *a, **k):
        return None


def opener(repo):
    p = proxy(repo)
    ca = ca_file()
    tls = ssl.create_default_context(cafile=ca if ca and os.path.isfile(ca) else None)
    return urllib.request.build_opener(urllib.request.ProxyHandler({"http": p, "https": p} if p else {}),
                                       urllib.request.HTTPSHandler(context=tls), NoRedirect())


# ---- requests ---------------------------------------------------------------------------------

_down = {}  # org -> the timeout or network failure this run already had: the rest of the run doesn't wait again


def call(repo, method, url, body=None):
    """One request: its JSON answer. Raises AdoError."""
    org = parts(repo)[0].lower()
    if org in _down:
        raise _down[org]
    try:
        return _request(repo, method, url, body)
    except AdoError as e:
        if e.kind in ("timeout", "network"):
            _down[org] = e
        raise


def _request(repo, method, url, body):
    timeout = config().get("timeout") or TIMEOUT
    for attempt in (0, 1):
        auth, source = credentials(repo, fresh=attempt == 1)
        if not auth:
            raise AdoError("auth", f"no credentials: set AZURE_DEVOPS_PAT, put a \"pat\" in {_short(CONFIG)}, or sign in once "
                                   "with git (git push) so git credential fill has one")
        headers = {"Authorization": auth, "Accept": "application/json"}
        data = None
        if body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with opener(repo).open(req, timeout=timeout) as r:
                status, text = r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            status, text = e.code, (e.read() or b"").decode("utf-8", "replace")
            e.close()
        except (socket.timeout, TimeoutError):
            raise AdoError("timeout", f"no answer within {timeout} seconds")
        except urllib.error.URLError as e:
            if isinstance(e.reason, (socket.timeout, TimeoutError)):
                raise AdoError("timeout", f"no answer within {timeout} seconds")
            raise AdoError("network", f"couldn't connect: {e.reason}")
        except OSError as e:
            raise AdoError("network", f"couldn't connect: {e}")
        if status in (203, 301, 302, 303, 307, 401):
            if attempt == 0 and source == "git credential fill":
                continue  # an expired token: git's helper is asked once more
            raise AdoError("auth", f"the credentials from {source} were refused (HTTP {status})")
        if status == 403:
            p = proxy(repo)
            raise AdoError("forbidden", "HTTP 403 " + (f"through proxy {redact(p)}" if p else "without a proxy")
                           + f": set \"proxy\" in {_short(CONFIG)} or git config http.https://dev.azure.com/.proxy")
        if status >= 400:
            try:
                message = json.loads(text).get("message")
            except (ValueError, AttributeError):
                message = None
            raise AdoError("http", f"HTTP {status}" + (f": {str(message)[:300]}" if message else ""))
        try:
            return json.loads(text) if text.strip() else {}
        except ValueError:
            raise AdoError("auth", "the answer isn't JSON (a sign-in page): the credentials were refused")
    raise AdoError("auth", "the credentials were refused")


# ---- a pull request as gh shows it ------------------------------------------------------------

STATES = {"active": "OPEN", "completed": "MERGED", "abandoned": "CLOSED"}
MERGEABLE = {"conflicts": "CONFLICTING", "succeeded": "MERGEABLE", "rejectedByPolicy": "MERGEABLE"}
EVALUATION = {"approved": ("COMPLETED", "SUCCESS"), "rejected": ("COMPLETED", "FAILURE"), "broken": ("COMPLETED", "FAILURE"),
              "running": ("IN_PROGRESS", ""), "queued": ("QUEUED", "")}
STATUS = {"succeeded": ("COMPLETED", "SUCCESS"), "failed": ("COMPLETED", "FAILURE"), "error": ("COMPLETED", "FAILURE"),
          "pending": ("IN_PROGRESS", ""), "notSet": ("QUEUED", "")}


def branch(ref):
    return re.sub(r"^refs/heads/", "", ref or "")


def check(name, status, conclusion, url=None, reviewer=False):
    """reviewer: a reviewer policy or vote, not a build (never a fix round)."""
    return {"__typename": "CheckRun", "name": str(name)[:200], "status": status, "conclusion": conclusion,
            **({"detailsUrl": url} if url else {}), **({"reviewer": True} if reviewer else {})}


def build_url(repo, build_id):
    org, project, _ = parts(repo)
    return f"https://dev.azure.com/{_q(org)}/{_q(project)}/_build/results?buildId={int(build_id)}"


def checks_of(repo, d, waits):
    """Its checks in gh's statusCheckRollup shape: its blocking policies (builds by their name), the newest status per
    context, and a reviewer's "waiting for the author" or "rejected" vote as a failing one. Reviewer policies still to
    be met go to waits instead (an approval waited for, not a check)."""
    n = d["pullRequestId"]
    project_id = ((d.get("repository") or {}).get("project") or {}).get("id") or ""
    out = []
    if re.fullmatch(r"[0-9a-fA-F-]+", project_id):
        artifact = f"vstfs:///CodeReview/CodeReviewId/{project_id}/{n}"
        for e in call(repo, "GET", api(repo, "policy/evaluations", version=f"{API}-preview", artifactId=artifact)).get("value") or []:
            cfg = e.get("configuration") or {}
            if cfg.get("isEnabled") is False or cfg.get("isBlocking") is False or e.get("status") not in EVALUATION:
                continue
            kind, settings, ctx = cfg.get("type") or {}, cfg.get("settings") or {}, e.get("context") or {}
            build = str(kind.get("id") or "").lower() == BUILD_POLICY
            name = (settings.get("displayName") or ctx.get("buildDefinitionName") if build else None) or kind.get("displayName") or "Policy"
            url = build_url(repo, ctx["buildId"]) if build and str(ctx.get("buildId") or "").isdigit() else None
            reviewers = str(kind.get("id") or "").lower() in REVIEWER_POLICIES or "reviewer" in str(kind.get("displayName") or "").lower()
            if not build and reviewers and e["status"] in ("queued", "running"):
                waits.append(name)
                continue
            out.append(check(name, *EVALUATION[e["status"]], url, reviewer=reviewers and not build))
    latest = {}
    for st in call(repo, "GET", git_api(repo, f"pullRequests/{int(n)}/statuses")).get("value") or []:
        ctx = st.get("context") or {}
        name = "/".join(x for x in (ctx.get("genre"), ctx.get("name")) if x) or "status"
        if name not in latest or (st.get("id") or 0) >= (latest[name].get("id") or 0):
            latest[name] = st
    for name, st in sorted(latest.items()):
        if st.get("state") in STATUS:
            out.append(check(name, *STATUS[st["state"]], st.get("targetUrl")))
    for r in d.get("reviewers") or []:
        vote = r.get("vote") or 0
        if vote <= -5:
            who = r.get("displayName") or "a reviewer"
            out.append(check(f"Review by {who}: " + ("rejected" if vote <= -10 else "waiting for the author"), "COMPLETED", "FAILURE",
                             pr_url(repo, n), reviewer=True))
    return out


def shape(repo, d, checks):
    """gh pr view's JSON for an Azure DevOps pull request."""
    state = STATES.get(d.get("status"), "OPEN")
    merge = (d.get("lastMergeCommit") or {}).get("commitId")
    return {"number": d.get("pullRequestId"), "title": d.get("title") or "", "url": pr_url(repo, d.get("pullRequestId") or 0),
            "state": state, "isDraft": bool(d.get("isDraft")), "mergeable": MERGEABLE.get(d.get("mergeStatus"), "UNKNOWN"),
            "headRefName": branch(d.get("sourceRefName")), "baseRefName": branch(d.get("targetRefName")),
            "headRefOid": (d.get("lastMergeSourceCommit") or {}).get("commitId") or "",
            "mergeCommit": {"oid": merge} if state == "MERGED" and merge else None,
            "statusCheckRollup": checks, "autoComplete": bool((d.get("autoCompleteSetBy") or {}).get("id")),
            "isCrossRepository": bool(d.get("forkSource"))}


def view(repo, n):
    """Pull request n as gh pr view --json shows it; a reviewer policy still to be met is reviewDecision
    REVIEW_REQUIRED, as GitHub says a required review. Raises AdoError."""
    d = call(repo, "GET", git_api(repo, f"pullrequests/{int(n)}"))
    waits = []
    v = shape(repo, d, checks_of(repo, d, waits) if d.get("status") == "active" else [])
    if waits:
        v["reviewDecision"] = "REVIEW_REQUIRED"
    return v


def listed(repo, task, status, any_base=False):
    """The repo's own pull requests (no fork's) from the task's branch (into its base unless any_base), newest first,
    in gh pr list's shape."""
    query = {"searchCriteria.sourceRefName": f"refs/heads/{task['branch']}", "searchCriteria.status": status, "$top": 100}
    if not any_base:
        query["searchCriteria.targetRefName"] = f"refs/heads/{task.get('base') or 'main'}"
    return from_branch(repo, query)


def from_branch(repo, query):
    _, project, name = parts(repo)
    out = []
    for d in call(repo, "GET", git_api(repo, "pullrequests", **query)).get("value") or []:
        r = d.get("repository") or {}
        if d.get("forkSource") or str(r.get("name") or "").lower() != name.lower() \
                or str((r.get("project") or {}).get("name") or "").lower() != project.lower():
            continue
        out.append(shape(repo, d, []))
    return out


_me = {}


def me(repo):
    """The identity id of the account these credentials are (connectionData), or None."""
    org = parts(repo)[0]
    if org.lower() not in _me:
        user = call(repo, "GET", f"{API_ROOT}/{_q(org)}/_apis/connectionData?api-version={API}-preview").get("authenticatedUser") or {}
        found = str(user.get("id") or "")
        _me[org.lower()] = found if re.fullmatch(r"[0-9a-fA-F-]{36}", found) else None
    return _me[org.lower()]


def auto_complete(repo, n, title=""):
    """Turns on auto-complete for pull request n, set by the person's own credentials, with ado.json's merge strategy
    (default squash), deleting its branch there once merged. Returns (ok, why not)."""
    try:
        who = me(repo)
        if not who:
            return False, "Azure DevOps didn't say which account these credentials are"
        cfg = repo_config(repo)
        d = call(repo, "PATCH", git_api(repo, f"pullrequests/{int(n)}"), {
            "autoCompleteSetBy": {"id": who},
            "completionOptions": {"mergeStrategy": cfg.get("merge") or "squash", "deleteSourceBranch": True,
                                  "transitionWorkItems": bool(cfg.get("transition_work_items")),
                                  "mergeCommitMessage": f"Merged PR {int(n)}: {title}"}})
    except AdoError as e:
        return False, str(e)
    if str((d.get("autoCompleteSetBy") or {}).get("id") or "").lower() != who.lower():
        return False, "Azure DevOps didn't keep it"
    return True, ""


# ---- forge.py's calls (the same names and arguments as github.py's) ----------------------------

def github(s):
    """The repo's id on Azure DevOps, read from its origin alone (no request)."""
    return repo_in(s.loc["folder"]) if s.loc.get("kind") == "repo" else None


def github_unreachable(s):
    return None


def pr_view(task):
    """The task's pull request as gh shows one, or None when Azure DevOps couldn't be asked (why: pr["ado_error"])."""
    pr = task["pr"]
    try:
        v = view(pr["repo"], pr["number"])
    except AdoError as e:
        pr["ado_error"] = str(e)
        return None
    pr.pop("ado_error", None)
    return v


def pr_for_branch(task, repo):
    try:
        return next(iter(listed(repo, task, "active")), None)
    except AdoError:
        return None


def pr_merged(task, repo, any_base=False):
    try:
        return next(iter(listed(repo, task, "completed", any_base=any_base)), None)
    except AdoError:
        return None


def pr_adopt(task, repo):
    return None  # its agent records its pull request (`pr`): never one found by its branch


def already_merged(s, task):
    """As github.already_merged: its work already in its base (its pull request completed, squash too): {} or the
    merged pull request, else None. Azure DevOps not answering: only what git here says."""
    if merged_here(s, task):
        return {}
    repo = github(s)
    if repo:
        main = s.loc["folder"]
        git(main, "fetch", "--quiet", remote_of(main), task.get("base") or "main")
        tip = last_tip(s, task)
        found = pr_merged(task, repo, any_base=True)
        if found and found.get("headRefOid") == tip:
            task["pr"] = {"number": found["number"], "url": found["url"], "repo": repo}
            return {**task["pr"], "mergeCommit": found.get("mergeCommit")}
    return {} if landed(s, task) else None


def pr_open(s, task, repo, summary=None):
    raise Fail("On Azure DevOps Shepherdr opens no pull request: the task's agent opens it after the hand-off.")


def merge_method(repo):
    raise Fail("On Azure DevOps Shepherdr merges nothing: auto-complete does.")


def pr_push(s, task, repo):
    """A rebased task's branch (a stacked task moved) pushed to its open pull request, under a lease."""
    wt, br = task["worktree"], task["branch"]
    remote = remote_of(s.loc["folder"])
    tracking = git(wt, "rev-parse", "--verify", "--quiet", f"refs/remotes/{remote}/{br}")[1]
    with released(s):
        ok, out, err = git(wt, "push", f"--force-with-lease=refs/heads/{br}:{tracking}", remote, f"refs/heads/{br}:refs/heads/{br}")
    if not ok:
        raise Fail(f"Couldn't push {br}: {err or out}")


def merge_checks(task, v, now_=False):
    return v


def note_checks(s, task, v):
    pass


def expected_checks(s, task, sha):
    return None


def required_checks(task):
    return None


def watch_main(s, task, sha=None):
    pass


def queue_entry(task):
    return None


def queue_merge(task, head):
    return False, "Azure DevOps has no merge queue"


def systemic_pass(s, report):
    pass


def dropped(s, t, v, since, report):
    return False


def pr_comments(repo, n):
    return None


def pr_news(s, t, v, report):
    pass


def pr_deliver(s, t, report):
    (t.get("pr") or {}).pop("news", None)


def held_by_base(s, t, v):
    return False


def main_pass(s, report):
    pass


# ---- the fork's own hooks (forge.py), the flow in ado_flow.py ---------------------------------

def finalize(s, t):
    from . import ado_flow
    return ado_flow.finalize(s, t)


def accept(args):
    from . import ado_flow
    return ado_flow.accept(args)


def merge(args):
    from . import ado_flow
    return ado_flow.accept(args, merge=True)


def facts(s, t, report):
    from . import ado_flow
    return ado_flow.facts(s, t, report)


def cant_fix(s, t, why):
    from . import ado_flow
    return ado_flow.cant_fix(s, t, why)


def default_base(s):
    """develop when the remote has one (a git-flow repo), else "" (the folder's current branch)."""
    main = s.loc["folder"]
    return "develop" if git(main, "rev-parse", "--verify", "--quiet", f"refs/remotes/{remote_of(main)}/develop")[0] else ""


def take_pr(repo):
    raise Fail("--pr takes a GitHub pull request. On Azure DevOps the task's agent opens its pull request after the hand-off "
               "and records it with `shepherdr-task pr`.")


def pr_list_head(repo, head):
    """gh pr list --head <head> --state all's answer (ok, JSON text, error), for a stacked task's base."""
    try:
        rows = from_branch(repo, {"searchCriteria.sourceRefName": f"refs/heads/{head}", "searchCriteria.status": "all", "$top": 10})
    except AdoError as e:
        return False, "", str(e)
    return True, json.dumps(rows), ""


def pr_retarget(pr, into):
    """gh pr edit --base's answer (ok, out, error): its pull request's target branch changed."""
    try:
        call(pr["repo"], "PATCH", git_api(pr["repo"], f"pullrequests/{int(pr['number'])}"), {"targetRefName": f"refs/heads/{into}"})
    except AdoError as e:
        return False, "", str(e)
    return True, "", ""

