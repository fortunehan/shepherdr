"""The fork's gh runner (shepherdr_task/ghnet.py): every gh call gets the proxy git uses for github.com as HTTPS_PROXY
(none when git has none), and a gh that hangs is killed after the timeout, the pass going on with the task unchanged."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "mods", "tasks", "bin")
sys.path.insert(0, BIN)

from shepherdr_task import ghnet, github  # noqa: E402

RUN = ("import sys, runpy; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]);"
       "import shepherdr_task.base as base; base.not_real = lambda: None;"
       "sys.argv = sys.argv[2:]; runpy.run_path(sys.argv[0], run_name='__main__')")
PROXY_VARS = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")


def git(cwd, *args):
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, check=True).stdout.strip()


def repo_at(folder):
    git(os.path.dirname(folder), "init", "-q", "-b", "main", folder)
    for k, v in (("user.name", "T"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
        git(folder, "config", k, v)
    git(folder, "commit", "-q", "--allow-empty", "-m", "base")


def script(path, body):
    with open(path, "w") as f:
        f.write("#!/bin/sh\n" + body)
    os.chmod(path, 0o755)
    return path


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = os.path.join(self.tmp, "repo")
        repo_at(self.repo)
        self.gitconfig = os.path.join(self.tmp, "gitconfig")
        open(self.gitconfig, "w").close()
        env = {k: v for k, v in os.environ.items() if k not in PROXY_VARS}
        env.update(GIT_CONFIG_GLOBAL=self.gitconfig, GIT_CONFIG_NOSYSTEM="1")
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)


class Proxy(Base):
    """A fake gh writes down the proxy it was given."""

    def setUp(self):
        super().setUp()
        self.seen = os.path.join(self.tmp, "seen")
        fake = script(os.path.join(self.tmp, "gh"), f'printf "%s|%s" "${{HTTPS_PROXY-unset}}" "$*" > {self.seen}\n')
        p = mock.patch.object(github, "GH", fake)
        p.start()
        self.addCleanup(p.stop)

    def gh_sees(self):
        ok, _, err = github.gh("pr", "view", "7", cwd=self.repo)
        self.assertTrue(ok, err)
        with open(self.seen) as f:
            proxy, args = f.read().split("|")
        self.assertEqual(args, "pr view 7")
        return proxy

    def test_no_proxy_in_git_none_for_gh(self):
        self.assertEqual(self.gh_sees(), "unset")

    def test_the_proxy_git_has_for_github_reaches_gh(self):
        git(self.repo, "config", "--file", self.gitconfig, "http.https://github.com/.proxy", "http://10.0.0.1:3128")
        self.assertEqual(self.gh_sees(), "http://10.0.0.1:3128")

    def test_plain_http_proxy_counts_and_gets_a_scheme(self):
        git(self.repo, "config", "--file", self.gitconfig, "http.proxy", "127.0.0.1:7890")
        self.assertEqual(self.gh_sees(), "http://127.0.0.1:7890")

    def test_the_repos_own_config_wins(self):
        git(self.repo, "config", "--file", self.gitconfig, "http.proxy", "http://global:1")
        git(self.repo, "config", "http.https://github.com/.proxy", "http://repo:2")
        self.assertEqual(self.gh_sees(), "http://repo:2")

    def test_a_proxy_for_another_host_or_an_empty_one_is_not_used(self):
        git(self.repo, "config", "--file", self.gitconfig, "http.https://dev.azure.com/.proxy", "http://ado:1")
        self.assertEqual(self.gh_sees(), "unset")
        git(self.repo, "config", "--file", self.gitconfig, "http.proxy", "http://all:1")
        git(self.repo, "config", "--file", self.gitconfig, "http.https://github.com/.proxy", "")
        self.assertEqual(self.gh_sees(), "unset")


class Timeout(Base):
    def test_a_hung_gh_and_what_it_started_are_killed_after_the_timeout(self):
        # sleep runs as gh's child and holds its output open: killing gh alone would still wait 30 s for it
        pid = os.path.join(self.tmp, "pid")
        fake = script(os.path.join(self.tmp, "gh"), f"sleep 30 &\necho $! > {pid}\nwait\n")
        t0 = time.monotonic()
        with mock.patch.object(github, "GH", fake), mock.patch.object(ghnet, "GH_TIMEOUT", 0.5):
            ok, out, err = github.gh("pr", "view", "7", cwd=self.repo)
        self.assertLess(time.monotonic() - t0, 5)
        self.assertEqual((ok, out), (False, ""))
        self.assertIn("timed out", err)
        self.assertFalse(github.settled(err))  # never taken as "not on GitHub"
        with open(pid) as f:
            child = int(f.read())
        time.sleep(0.2)
        with self.assertRaises(ProcessLookupError):
            os.kill(child, 0)

    def test_a_quick_gh_is_unchanged(self):
        fake = script(os.path.join(self.tmp, "gh"), "echo out\necho err >&2\nexit 3\n")
        with mock.patch.object(github, "GH", fake):
            self.assertEqual(github.gh("x", cwd=self.repo), (False, "out", "err"))


class HungTick(unittest.TestCase):
    """A real shepherdr-task tick on a throwaway store over a Ready task with an open pull request, its gh hanging:
    the tick ends after the timeouts and the task is exactly as it was."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store, self.repo, fakebin = (os.path.join(self.tmp, n) for n in ("store", "repo", "bin"))
        os.makedirs(fakebin)
        self.gh_log = os.path.join(self.tmp, "gh.log")
        gh = script(os.path.join(fakebin, "gh"), f'echo "$*" >> {self.gh_log}\nsleep 30\n')
        script(os.path.join(fakebin, "hc"), "echo '{\"terminals\": []}'\n")
        repo_at(self.repo)
        remote = os.path.join(self.tmp, "remote.git")
        git(self.tmp, "init", "-q", "--bare", remote)
        git(self.repo, "remote", "add", "origin", remote)
        git(self.repo, "push", "-q", "origin", "main")
        gitconfig = os.path.join(self.tmp, "gitconfig")
        open(gitconfig, "w").close()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("HC_", "SHEPHERDR_", "CLAUDE"))}
        self.env = {**env, "SHEPHERDR_TASK_STORE": self.store, "SHEPHERDR_TASK_GH": gh,
                    "SHEPHERDR_TASK_GH_TIMEOUT": "0.3", "GIT_CONFIG_GLOBAL": gitconfig, "GIT_CONFIG_NOSYSTEM": "1",
                    "PATH": fakebin + os.pathsep + "/usr/bin:/bin"}

    def ht(self, *args, timeout=None):
        return subprocess.run([sys.executable, "-c", RUN, BIN, os.path.join(BIN, "shepherdr-task"), *args,
                               "--folder", self.repo], capture_output=True, text=True, env=self.env, cwd=self.repo,
                              timeout=timeout)

    def test_tick_returns_and_the_task_stays_ready(self):
        p = self.ht("add", "Change the greeting")
        self.assertEqual(p.returncode, 0, p.stderr)
        wt = os.path.join(self.tmp, "wt")
        start = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "worktree", "add", "-q", "-b", "task/1", wt, "main")
        git(wt, "commit", "-q", "--allow-empty", "-m", "Change the greeting")
        [path] = [os.path.join(self.store, f) for f in os.listdir(self.store) if f.endswith(".json")]
        with open(path) as f:
            d = json.load(f)
        d["github"] = {"repo": "o/r", "at": int(time.time() * 1000)}
        d["tasks"][0].update(state="ready", mode="worktree", worktree=wt, branch="task/1", base="main", start=start,
                             started=1, agents=[], summary="The greeting changed",
                             pr={"number": 7, "repo": "o/r", "url": "https://github.com/o/r/pull/7", "branch": "task/1"})
        with open(path, "w") as f:
            json.dump(d, f)
        before = d["tasks"][0]
        t0 = time.monotonic()
        p = self.ht("tick", "--json", timeout=60)
        took = time.monotonic() - t0
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        with open(self.gh_log) as f:
            asked = f.read().splitlines()
        self.assertTrue(asked, "the tick never asked gh")
        self.assertLess(took, 3 + len(asked) * 1.5, asked)  # each hung call ended at the timeout, not after 30 s
        with open(path) as f:
            after = json.load(f)["tasks"][0]
        # upstream's own "asked at" mark (one read a minute per pull request) is all that moves
        after["pr"].pop("checked", None)
        self.assertEqual(after, before)


if __name__ == "__main__":
    unittest.main()
