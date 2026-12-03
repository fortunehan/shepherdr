"""The fork's Azure DevOps flow (shepherdr_task/ado.py, ado_flow.py; docs/adr/0004): a real shepherdr-task on a
throwaway store, a throwaway git repo whose origin is on dev.azure.com, a fake hc (its agents' terminals and what was
sent to them), a fake gh that must never be asked, and a fake Azure DevOps REST API on 127.0.0.1."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import base64
import http.server
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "mods", "tasks", "bin")
sys.path.insert(0, BIN)

# shepherdr-task refuses hc on a throwaway HOME (base.not_real): the hc here is a fake, so it is let through
RUN = ("import sys, runpy; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]);"
       "import shepherdr_task.base as base; base.not_real = lambda: None;"
       "sys.argv = sys.argv[2:]; runpy.run_path(sys.argv[0], run_name='__main__')")

ORG, PROJECT, NAME = "org", "proj", "repo"
REMOTE = f"https://dev.azure.com/{ORG}/{PROJECT}/_git/{NAME}"
PROJECT_ID = "11111111-2222-3333-4444-555555555555"
ME = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
PAT = "test-pat"

# A fake hc: terminals and a log in a JSON file. ls/get answer from it, run adds a terminal, send logs the message.
FAKE_HC = r'''#!PYTHON
import json, os, sys
path = os.environ["FAKE_HC_STATE"]
with open(path) as f:
    st = json.load(f)
args = [a for a in sys.argv[1:] if a != "--json"]
verb = args[0] if args else ""
st["log"].append(args)
out, code = {}, 0
if verb == "ls":
    want = args[args.index("--label") + 1].split("=", 1) if "--label" in args else None
    out = {"terminals": [t for t in st["terminals"] if not want or t["labels"].get(want[0]) == want[1]]}
elif verb == "get":
    found = [t for t in st["terminals"] if t["address"] == args[1] or t.get("name") == args[1]]
    out, code = (found[0], 0) if found else ({}, 1)
elif verb == "run":
    labels = dict(args[i + 1].split("=", 1) for i, a in enumerate(args) if a == "--label")
    n = len(st["terminals"]) + 1
    t = {"address": f"t{n}", "name": args[args.index("--name") + 1], "state": "live", "labels": labels,
         "foreground": {"name": "claude"}, "agent": "claude", "status": {"state": "working"}, "turn": 0}
    st["terminals"].append(t)
    st["started"].append({"address": t["address"], "message": args[-1]})
    out = {"address": t["address"]}
elif verb == "send":
    st["sent"].append({"address": args[1], "text": args[2]})
elif verb == "attach":
    out = None
if out is not None:
    print(json.dumps(out))
with open(path, "w") as f:
    json.dump(st, f)
sys.exit(code)
'''


class FakeAdo:
    """Azure DevOps' REST API as much as Shepherdr reads and writes it, on 127.0.0.1."""

    def __init__(self):
        self.prs, self.statuses, self.requests = {}, {}, []
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.answer("GET")

            def do_PATCH(self):
                self.answer("PATCH")

            def answer(self, method):
                body = None
                if method != "GET":
                    body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")
                url = urllib.parse.urlsplit(self.path)
                fake.requests.append({"method": method, "path": url.path, "query": urllib.parse.parse_qs(url.query),
                                      "auth": self.headers.get("Authorization"), "body": body})
                code, out = fake.route(method, url.path, urllib.parse.parse_qs(url.query), body)
                data = json.dumps(out).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def add_pr(self, n, branch, base="main", head="", status="active", auto=True, merge_status="succeeded"):
        self.prs[n] = {"pullRequestId": n, "status": status, "title": f"#1: PR {n}", "sourceRefName": f"refs/heads/{branch}",
                       "targetRefName": f"refs/heads/{base}", "lastMergeSourceCommit": {"commitId": head},
                       "mergeStatus": merge_status, "repository": {"name": NAME, "project": {"name": PROJECT, "id": PROJECT_ID}},
                       **({"autoCompleteSetBy": {"id": ME}} if auto else {})}
        return self.prs[n]

    def route(self, method, path, q, body):
        repo = f"/{ORG}/{PROJECT}/_apis/git/repositories/{NAME}/"
        if path == f"/{ORG}/_apis/connectionData":
            return 200, {"authenticatedUser": {"id": ME}}
        if path == f"/{ORG}/{PROJECT}/_apis/policy/evaluations":
            return 200, {"value": []}
        if not path.lower().startswith(repo.lower()):
            return 404, {"message": "no such route"}
        rest = path[len(repo):].lower().split("/")
        if rest == ["pullrequests"]:
            src, dst, status = (q.get(k, [None])[0] for k in ("searchCriteria.sourceRefName", "searchCriteria.targetRefName",
                                                               "searchCriteria.status"))
            states = {"active": ["active"], "completed": ["completed"], "all": ["active", "completed", "abandoned"]}[status or "active"]
            rows = [p for p in self.prs.values() if (not src or p["sourceRefName"] == src) and (not dst or p["targetRefName"] == dst)
                    and p["status"] in states]
            return 200, {"value": sorted(rows, key=lambda p: -p["pullRequestId"])}
        if len(rest) >= 2 and rest[0] == "pullrequests" and rest[1].isdigit() and int(rest[1]) in self.prs:
            pr = self.prs[int(rest[1])]
            if rest[2:] == ["statuses"]:
                return 200, {"value": self.statuses.get(pr["pullRequestId"], [])}
            if rest[2:] == [] and method == "PATCH":
                pr.update(body)
                return 200, pr
            if rest[2:] == []:
                return 200, pr
        return 404, {"message": "not found"}


def git(cwd, *args):
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, check=True).stdout.strip()


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Repo:
    """A throwaway repo whose origin is on dev.azure.com, the fakes, and a real shepherdr-task to run there."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.ado = FakeAdo()
        self.addCleanup(self.ado.stop)
        self.store, self.repo, fakebin = (os.path.join(self.tmp, n) for n in ("store", "repo", "bin"))
        os.makedirs(fakebin)
        self.gh_log = os.path.join(self.tmp, "gh.log")
        with open(os.path.join(fakebin, "gh"), "w") as f:
            f.write(f"#!/bin/sh\necho \"$*\" >> {self.gh_log}\nexit 1\n")
        with open(os.path.join(fakebin, "hc"), "w") as f:
            f.write(FAKE_HC.replace("#!PYTHON", "#!" + sys.executable))
        with open(os.path.join(fakebin, "claude"), "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        for n in ("gh", "hc", "claude"):
            os.chmod(os.path.join(fakebin, n), 0o755)
        self.hc_state = os.path.join(self.tmp, "hc.json")
        self.write_hc({"terminals": [], "log": [], "sent": [], "started": []})
        self.settings = os.path.join(self.tmp, "settings.json")
        self.ado_json = os.path.join(self.tmp, "ado.json")
        with open(self.ado_json, "w") as f:
            json.dump({"proxy": "", "timeout": 3}, f)
        git(self.tmp, "init", "-q", "-b", "main", self.repo)
        for k, v in (("user.name", "T"), ("user.email", "t@example.com"), ("commit.gpgsign", "false"),
                     ("core.hooksPath", "/dev/null"), ("http.proxy", "http://127.0.0.1:9")):
            git(self.repo, "config", k, v)  # http.proxy: a fetch from the fake origin fails at once, never the network
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "base")
        git(self.repo, "remote", "add", "origin", REMOTE)
        git(self.repo, "update-ref", "refs/remotes/origin/main", "main")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("HC_", "SHEPHERDR_", "CLAUDE", "AZURE_"))}
        self.env = {**env, "SHEPHERDR_TASK_STORE": self.store, "SHEPHERDR_TASK_GH": os.path.join(fakebin, "gh"),
                    "SHEPHERDR_TASK_SETTINGS": self.settings, "SHEPHERDR_TASK_ADO": self.ado_json,
                    "SHEPHERDR_TASK_ADO_API": self.ado.url, "AZURE_DEVOPS_PAT": PAT, "FAKE_HC_STATE": self.hc_state,
                    "SHEPHERDR_NO_MIGRATE": "1", "PATH": fakebin + os.pathsep + "/usr/bin:/bin"}
        self.set_settings()

    # ---- helpers ----

    def set_settings(self, merge="ask", fix_rounds=None, repo=None, accept_command=None):
        d = {"everywhere": {"tasks": {"merge": merge, **({"accept_command": accept_command} if accept_command else {})},
                            **({"fork": {"fix_rounds": fix_rounds}} if fix_rounds is not None else {})}}
        if repo:
            d["repos"] = {self.repo: repo}
        with open(self.settings, "w") as f:
            json.dump(d, f)

    def write_hc(self, d):
        with open(self.hc_state, "w") as f:
            json.dump(d, f)

    def hc(self):
        with open(self.hc_state) as f:
            return json.load(f)

    def ht(self, *args, ok=True):
        p = subprocess.run([sys.executable, "-c", RUN, BIN, os.path.join(BIN, "shepherdr-task"), *args, "--folder", self.repo],
                           capture_output=True, text=True, env=self.env, cwd=self.repo)
        if ok is not None:
            self.assertEqual(p.returncode == 0, ok, p.stdout + p.stderr)
        return p

    def list(self):
        [path] = [os.path.join(self.store, f) for f in os.listdir(self.store) if f.endswith(".json") and not f.startswith(".")]
        with open(path) as f:
            return path, json.load(f)

    def task(self):
        return self.list()[1]["tasks"][0]

    def edit_task(self, **kw):
        path, d = self.list()
        d["tasks"][0].update(kw)
        for k, v in kw.items():
            if v is None:
                d["tasks"][0].pop(k)
        with open(path, "w") as f:
            json.dump(d, f)

    def agent(self, status="idle", quiet_ms=60000, turn=1):
        """The task's agent, live in the fake hc."""
        key = json.loads(self.ht("where", "--json").stdout)["slug"] + "#1"
        st = self.hc()
        st["terminals"] = [{"address": "t0", "name": "agent", "state": "live", "agent": "claude",
                            "labels": {"shepherdr.task": key, "shepherdr.agent": "claude"}, "foreground": {"name": "claude"},
                            "status": {"state": status}, "status_ms": int(time.time() * 1000) - quiet_ms, "turn": turn}]
        self.write_hc(st)

    def no_agent(self):
        st = self.hc()
        st["terminals"] = []
        self.write_hc(st)

    def worktree_task(self, agent=True):
        self.assertEqual(self.ht("add", "Change the greeting").returncode, 0)
        wt = os.path.join(self.tmp, "wt")
        start = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "worktree", "add", "-q", "-b", "task/1", wt, "main")
        with open(os.path.join(wt, "hello.txt"), "w") as f:
            f.write("hello\n")
        git(wt, "add", "hello.txt")
        git(wt, "commit", "-q", "-m", "Change the greeting")
        self.edit_task(state="running", mode="worktree", space="sp1", worktree=wt, branch="task/1", base="main", start=start, started=1,
                       agents=[{"address": "t0", "agent": "claude", "argv": ["claude"], "at": 1}])
        if agent:
            self.agent()
        self.wt, self.tip = wt, git(wt, "rev-parse", "HEAD")
        return wt

    def ready(self):
        return self.ht("ready", "1", "--summary", "The greeting changed")

    def told(self):
        """Every message the task's agent got: sent to the live one, or given to a new one at its start."""
        st = self.hc()
        return [x["text"] for x in st["sent"]] + [x["message"] for x in st["started"]]

    def tick(self):
        self.edit_task(pr={**self.task()["pr"], "checked": 0}) if self.task().get("pr") else None
        return json.loads(self.ht("tick", "--json").stdout)

    def record(self, n=7, **kw):
        self.ado.add_pr(n, "task/1", head=self.tip, **kw)
        return self.ht("pr", "1", "--url", f"{REMOTE}/pullrequest/{n}")

    def handed_off(self):
        self.wt = self.worktree_task()
        self.ready()
        self.ht("accept", "1")
        self.agent(turn=2)

    def assertGhUntouched(self):
        self.assertFalse(os.path.exists(self.gh_log), open(self.gh_log).read() if os.path.exists(self.gh_log) else "")


class Flow(Repo, unittest.TestCase):
    """One task on its own worktree and branch, its agent a live terminal in the fake hc."""

    # ---- ready and Accept: when the hand-off comes ----

    def test_ask_ready_pushes_nothing_and_the_accept_hands_off(self):
        self.worktree_task()
        p = self.ready()
        self.assertIn("nothing is pushed yet", p.stdout)
        t = self.task()
        self.assertEqual(t["state"], "ready")
        self.assertNotIn("pr", t)
        self.assertNotIn("merge_requested", t)
        self.assertEqual(self.told(), [])
        p = self.ht("accept", "1")
        self.assertIn("opens its pull request on Azure DevOps", p.stdout)
        [msg] = self.told()
        self.assertIn("ado-push-pr", msg)
        self.assertIn("into main", msg)
        self.assertIn("auto-complete on", msg)
        self.assertIn(f"push exactly commit {self.tip}", msg)
        self.assertRegex(msg, r" pr \S+ --folder .* --url <its URL>")
        self.assertIn("--cant-fix", msg)
        t = self.task()
        self.assertEqual((t["state"], t["ado"]["head"]), ("ready", self.tip))
        self.assertIn("merge_requested", t)  # Merging while its agent opens it
        self.assertEqual(git(self.repo, "rev-parse", "main"), git(self.repo, "rev-parse", f"{self.tip}~1"))  # nothing merged here
        self.assertGhUntouched()

    def test_checks_and_auto_hand_off_at_ready(self):
        for merge in ("checks", "auto"):
            with self.subTest(merge=merge):
                self.setUp()
                self.set_settings(merge=merge)
                self.worktree_task()
                p = self.ready()
                self.assertIn("open its pull request now", p.stdout)
                [msg] = self.told()
                self.assertIn("without asking them", msg)
                self.assertIn("ado-push-pr", msg)
                t = self.task()
                self.assertEqual(t["state"], "ready")
                self.assertIn("merge_requested", t)
                self.assertNotIn("auto_merge", t)
                self.assertGhUntouched()

    def test_a_gone_agent_is_started_again_with_the_hand_off(self):
        self.worktree_task()
        self.ready()
        self.no_agent()
        p = self.ht("accept", "1")
        self.assertIn("(a new agent)", p.stdout)
        st = self.hc()
        self.assertEqual(st["sent"], [])
        [start] = st["started"]
        self.assertIn("ado-push-pr", start["message"])
        self.assertEqual(self.task()["agents"][-1]["address"], start["address"])

    # ---- `pr` and Merging ----

    def test_pr_records_it_and_the_task_is_merging(self):
        self.handed_off()
        p = self.record(auto=False)
        self.assertIn("pull request #7 recorded", p.stdout)
        t = self.task()
        self.assertEqual(t["pr"], {**t["pr"], "number": 7, "repo": f"ado:{ORG}/{PROJECT}/{NAME}", "wait": "Waiting for Azure DevOps"})
        self.assertEqual(t["state"], "ready")
        self.assertNotIn("merge_requested", t)
        self.assertNotIn("attention", t)
        # the skill left auto-complete off: turned on with the person's own credentials, squash by default
        [patch] = [r for r in self.ado.requests if r["method"] == "PATCH"]
        self.assertEqual(patch["body"]["autoCompleteSetBy"], {"id": ME})
        self.assertEqual(patch["body"]["completionOptions"]["mergeStrategy"], "squash")
        self.assertTrue(all(r["auth"] == "Basic " + base64.b64encode(f":{PAT}".encode()).decode() for r in self.ado.requests))
        # the tick keeps it Merging while Azure DevOps works
        self.tick()
        t = self.task()
        self.assertEqual((t["state"], t["pr"]["wait"]), ("ready", "Waiting for Azure DevOps"))
        self.assertGhUntouched()

    def test_credentials_come_from_the_environment_then_ado_json_then_git(self):
        self.handed_off()
        basic = lambda pat, user="": "Basic " + base64.b64encode(f"{user}:{pat}".encode()).decode()
        self.ado.add_pr(7, "task/1", head=self.tip)
        del self.env["AZURE_DEVOPS_PAT"]
        with open(self.ado_json, "w") as f:
            json.dump({"proxy": "", "pat": "file-pat"}, f)
        n = len(self.ado.requests)
        self.ht("pr", "1", "--number", "7")
        self.assertEqual({r["auth"] for r in self.ado.requests[n:]}, {basic("file-pat")})
        # neither: git's own credential helper, asked without a prompt
        self.ht("reopen", "1")
        self.edit_task(state="ready", pr=None, ado={"asked": 1, "head": self.tip})
        with open(self.ado_json, "w") as f:
            json.dump({"proxy": ""}, f)
        i = int(self.env.get("GIT_CONFIG_COUNT") or 0)
        self.env.update({"GIT_CONFIG_COUNT": str(i + 1), f"GIT_CONFIG_KEY_{i}": "credential.helper",
                         f"GIT_CONFIG_VALUE_{i}": "!f() { echo username=me; echo password=git-pat; }; f"})
        n = len(self.ado.requests)
        self.ht("pr", "1", "--number", "7")
        self.assertEqual({r["auth"] for r in self.ado.requests[n:]}, {basic("git-pat", "me")})

    def test_pr_refuses_what_isnt_the_handed_off_work(self):
        self.worktree_task()
        self.ready()
        self.ado.add_pr(7, "task/1", head=self.tip)
        p = self.ht("pr", "1", "--number", "7", ok=False)
        self.assertIn("wasn't handed off yet", p.stderr)
        self.ht("accept", "1")
        self.ado.add_pr(8, "task/1", head="0" * 40)
        self.assertIn("handed off at", self.ht("pr", "1", "--number", "8", ok=False).stderr)
        self.ado.add_pr(9, "other", head=self.tip)
        self.assertIn("not \"Change the greeting\"'s branch", self.ht("pr", "1", "--number", "9", ok=False).stderr)
        self.ado.add_pr(10, "task/1", base="develop", head=self.tip)
        self.assertIn("change its target branch to main", self.ht("pr", "1", "--number", "10", ok=False).stderr)
        self.assertNotIn("pr", self.task())

    # ---- fix rounds and --cant-fix ----

    def failing(self, n=7, head=None, name="Build"):
        self.ado.statuses[n] = [{"id": len(self.ado.statuses.get(n, [])) + 1, "state": "failed",
                                 "context": {"genre": "ci", "name": name}, "targetUrl": "https://ci/1"}]
        if head:
            self.ado.prs[n]["lastMergeSourceCommit"] = {"commitId": head}

    def test_a_failing_check_is_a_fix_round_until_the_rounds_are_used(self):
        self.set_settings(fix_rounds=2)
        self.handed_off()
        self.record()
        before = len(self.told())
        self.failing()
        self.tick()
        msgs = self.told()[before:]
        self.assertEqual(len(msgs), 1)
        self.assertIn("Fix round 1 of 2", msgs[0])
        self.assertIn("ci/Build", msgs[0])
        self.assertIn("never force-push", msgs[0])
        self.assertIn("don't run ready", msgs[0])
        t = self.task()
        self.assertEqual((t["state"], t["ado"]["rounds"]), ("ready", 1))
        self.assertIn("merge_requested", t)
        self.assertNotIn("attention", t)
        # the same push still failing: the same round, nothing sent again
        self.agent(status="working", turn=3)
        self.tick()
        self.assertEqual(len(self.told()) - before, 1)
        # its fix pushed, failing again: round 2
        self.failing(head="b" * 40)
        self.tick()
        self.assertIn("Fix round 2 of 2", self.told()[-1])
        # pushed again, failing again: rounds used up, the person takes over
        self.failing(head="c" * 40)
        self.tick()
        self.assertEqual(len(self.told()) - before, 2)
        t = self.task()
        self.assertTrue(t["attention"].startswith("Checks still fail after 2 fix rounds"), t["attention"])
        self.assertNotIn("merge_requested", t)
        self.assertGhUntouched()

    def test_a_rejecting_reviewer_is_the_persons_never_a_fix_round(self):
        self.handed_off()
        self.record()
        before = len(self.told())
        self.ado.prs[7]["reviewers"] = [{"displayName": "Ann", "vote": -10}]
        self.tick()
        t = self.task()
        self.assertEqual(t["attention"], "A reviewer in Azure DevOps asked for changes: Review by Ann: rejected")
        self.assertEqual(len(self.told()), before)
        self.ado.prs[7]["reviewers"] = [{"displayName": "Ann", "vote": 10}]
        self.tick()
        t = self.task()
        self.assertNotIn("attention", t)
        self.assertEqual(t["pr"]["wait"], "Waiting for Azure DevOps")

    def test_cant_fix_hands_it_to_the_person(self):
        self.handed_off()
        p = self.ht("status", "1", "Couldn't open the pull request", "--cant-fix", "the ado-push-pr skill isn't installed")
        t = self.task()
        self.assertEqual(t["attention"], "Couldn't open the pull request: the ado-push-pr skill isn't installed")
        self.assertNotIn("merge_requested", t)
        self.assertGreater(t["attention_at"], t["progress"]["set"])
        self.assertIn("Couldn't open the pull request", p.stdout)

    def test_cant_fix_during_a_fix_round_stops_the_rounds_until_a_new_push(self):
        self.handed_off()
        self.record()
        self.failing()
        self.tick()
        self.ht("status", "1", "Can't fix the checks", "--cant-fix", "the base is red too")
        t = self.task()
        self.assertTrue(t["attention"].startswith("Its agent can't fix it: the base is red too Last failure: ci/Build"), t["attention"])
        sent = len(self.told())
        self.tick()
        self.assertEqual((len(self.told()), self.task()["attention"]), (sent, t["attention"]))
        self.failing(head="d" * 40)  # someone pushed: a new round
        self.tick()
        self.assertIn("Fix round 2 of 3", self.told()[-1])

    def test_cant_fix_without_a_hand_off_is_refused(self):
        self.worktree_task()
        p = self.ht("status", "1", "Stuck", "--cant-fix", "why", ok=False)
        self.assertIn("answers a hand-off on Azure DevOps", p.stderr)

    # ---- merged, Mark as done ----

    def test_merged_is_done_and_the_main_checkout_pulls_its_base(self):
        self.set_settings(accept_command="true")
        self.handed_off()
        self.record()
        # Azure DevOps merged it: its base there moved on (the fetch can't reach the fake origin, so its tracking ref
        # is moved here as a fetch would)
        merged = self.tip
        self.ado.prs[7].update(status="completed", lastMergeCommit={"commitId": merged})
        git(self.repo, "update-ref", "refs/remotes/origin/main", merged)
        self.agent(status="idle", turn=3)
        report = self.tick()
        t = self.task()
        self.assertEqual((t["state"], t.get("merged")), ("done", True), report)
        self.assertEqual(git(self.repo, "rev-parse", "main"), merged)
        self.assertEqual(t["after_accept"]["command"], "true")  # the space's "When a task is accepted" ran at Done
        self.assertGhUntouched()

    def test_mark_as_done_leaves_the_pull_request_and_pulls_nothing(self):
        self.set_settings(accept_command="true")
        self.handed_off()
        self.record()
        main = git(self.repo, "rev-parse", "main")
        n = len(self.ado.requests)
        p = self.ht("done", "1")
        self.assertIn("pull request are left as is", p.stdout)
        t = self.task()
        self.assertEqual((t["state"], t.get("closed_unmerged"), t["pr"]["number"]), ("done", True, 7))
        self.assertEqual(git(self.repo, "rev-parse", "main"), main)
        self.assertEqual([r for r in self.ado.requests[n:] if r["method"] != "GET"], [])
        self.assertNotIn("after_accept", t)
        self.tick()
        self.assertEqual(self.task()["state"], "done")

    # ---- Azure DevOps unreachable ----

    def test_unreachable_keeps_the_task_as_it_is_and_says_why(self):
        self.handed_off()
        self.record()
        before = {k: v for k, v in self.task().items() if k != "pr"}
        self.env["SHEPHERDR_TASK_ADO_API"] = f"http://127.0.0.1:{free_port()}"
        report = self.tick()
        t = self.task()
        self.assertEqual({k: v for k, v in t.items() if k != "pr"}, before)
        self.assertEqual((t["state"], t["pr"]["wait"]), ("ready", "Waiting for Azure DevOps (can't reach it now)"))
        self.assertIn("couldn't connect", t["pr"]["ado_error"])
        self.assertTrue(any("Azure DevOps: couldn't connect" in e for e in report.get("github_error", [])), report)
        # back again: Merging as before
        self.env["SHEPHERDR_TASK_ADO_API"] = self.ado.url
        self.tick()
        t = self.task()
        self.assertEqual(t["pr"]["wait"], "Waiting for Azure DevOps")
        self.assertNotIn("ado_error", t["pr"])

    def test_pr_while_unreachable_records_nothing(self):
        self.handed_off()
        self.ado.add_pr(7, "task/1", head=self.tip)
        self.env["SHEPHERDR_TASK_ADO_API"] = f"http://127.0.0.1:{free_port()}"
        p = self.ht("pr", "1", "--number", "7", ok=False)
        self.assertIn("Couldn't read pull request #7 on Azure DevOps", p.stderr)
        t = self.task()
        self.assertNotIn("pr", t)
        self.assertIn("merge_requested", t)


class Base(Repo, unittest.TestCase):
    """A new task's base: its own --base, the repo's or space's setting, develop when the ADO remote has one, else
    the folder's current branch."""

    def base(self, *extra):
        self.ht("add", f"Task {len(os.listdir(self.store)) if os.path.isdir(self.store) else 0}", *extra)
        return self.list()[1]["tasks"][-1].get("base")

    def test_develop_on_the_remote_is_the_base(self):
        git(self.repo, "update-ref", "refs/remotes/origin/develop", "main")
        self.assertEqual(self.base(), "develop")

    def test_the_repos_setting_wins_over_develop(self):
        git(self.repo, "update-ref", "refs/remotes/origin/develop", "main")
        self.set_settings(repo={"tasks": {"base": "main"}})
        self.assertIsNone(self.base())  # main: the folder's current branch, kept unmarked

    def test_its_own_base_wins(self):
        git(self.repo, "update-ref", "refs/remotes/origin/develop", "main")
        git(self.repo, "branch", "release")
        self.assertEqual(self.base("--base", "release"), "release")

    def test_no_develop_is_the_current_branch(self):
        self.assertIsNone(self.base())

    def test_a_github_repo_never_takes_develop(self):
        git(self.repo, "remote", "set-url", "origin", "https://github.com/o/r.git")
        git(self.repo, "update-ref", "refs/remotes/origin/develop", "main")
        self.assertIsNone(self.base())


class Remotes(unittest.TestCase):
    def test_ado_remotes_and_repo_ids(self):
        from shepherdr_task import ado
        cases = {"https://dev.azure.com/o/p/_git/r": ("o", "p", "r"), "https://o@dev.azure.com/o/p/_git/r": ("o", "p", "r"),
                 "git@ssh.dev.azure.com:v3/o/p/r": ("o", "p", "r"), "https://o.visualstudio.com/p/_git/r": ("o", "p", "r"),
                 "https://o.visualstudio.com/DefaultCollection/p/_git/r": ("o", "p", "r"),
                 "https://dev.azure.com/o/My%20Project/_git/r": ("o", "My Project", "r"),
                 "https://github.com/o/r.git": None, "https://dev.azure.com/o/p/_git/..": None}
        for url, want in cases.items():
            with self.subTest(url=url):
                self.assertEqual(ado.parse_remote(url), want)
                self.assertEqual(bool(ado.HOST.search(url)), "dev.azure.com" in url or "visualstudio.com" in url)


if __name__ == "__main__":
    unittest.main()
