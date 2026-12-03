"""The fork's forge dispatch (shepherdr_task/forge.py): a repo whose origin isn't on GitHub keeps upstream's rule
(ready pushes nothing and opens no pull request, Accept merges it locally); a forge in OTHERS gets the calls for its
repos, GitHub's stay with upstream's code."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "mods", "tasks", "bin")
sys.path.insert(0, BIN)

from shepherdr_task import forge, github  # noqa: E402

# shepherdr-task refuses hc on a throwaway HOME (base.not_real): the hc here is a fake, so it is let through
RUN = ("import sys, runpy; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]);"
       "import shepherdr_task.base as base; base.not_real = lambda: None;"
       "sys.argv = sys.argv[2:]; runpy.run_path(sys.argv[0], run_name='__main__')")


def git(cwd, *args):
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, check=True).stdout.strip()


def repo_at(folder):
    git(os.path.dirname(folder), "init", "-q", "-b", "main", folder)
    for k, v in (("user.name", "T"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
        git(folder, "config", k, v)
    git(folder, "commit", "-q", "--allow-empty", "-m", "base")


class List:
    def __init__(self, folder):
        self.loc, self.data, self.dirty = {"folder": folder, "kind": "repo", "name": "r"}, {"tasks": []}, False


class Kind(unittest.TestCase):
    """The forge comes from the repo's origin (else its first remote), read from git's config only."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = os.path.join(self.tmp, "r")
        repo_at(self.repo)

    def test_github_origins_are_github_and_the_rest_upstreams_rule(self):
        cases = (("https://github.com/o/r.git", "github"), ("git@github.com:o/r.git", "github"),
                 ("ssh://git@github.com/o/r", "github"), ("https://notgithub.com/o/r.git", None),
                 ("https://dev.azure.com/org/proj/_git/r", "ado"), ("git@gitlab.com:o/r.git", None),
                 (os.path.join(self.tmp, "bare.git"), None))
        for url, want in cases:
            with self.subTest(url=url):
                git(self.repo, "remote", "remove", "origin") if git(self.repo, "remote") else None
                git(self.repo, "remote", "add", "origin", url)
                self.assertEqual(forge.kind(self.repo), want)

    def test_origin_wins_over_other_remotes_and_none_is_none(self):
        self.assertIsNone(forge.kind(self.repo))
        git(self.repo, "remote", "add", "upstream", "https://github.com/up/r.git")
        self.assertEqual(forge.kind(self.repo), "github")  # its only remote
        git(self.repo, "remote", "add", "origin", "https://gitlab.com/o/r.git")
        self.assertIsNone(forge.kind(self.repo))


class Dispatch(unittest.TestCase):
    """A forge in OTHERS answers for its own origins and repo ids; everything else is upstream's github module."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.calls = []
        other = mock.Mock()
        other.github = lambda s: (self.calls.append(("other", "github")), "fake:org/r")[1]
        other.pr_view = lambda t: (self.calls.append(("other", "pr_view")), {"state": "OPEN"})[1]
        p = mock.patch.object(forge, "OTHERS", [{"name": "fake", "host": __import__("re").compile(r"fake\.example[:/]"),
                                                  "module": other}])
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(github, "github", lambda s: (self.calls.append(("github", "github")), "o/r")[1])
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(github, "pr_view", lambda t: (self.calls.append(("github", "pr_view")), {"state": "MERGED"})[1])
        p.start()
        self.addCleanup(p.stop)

    def list_with_origin(self, name, url):
        folder = os.path.join(self.tmp, name)
        repo_at(folder)
        git(folder, "remote", "add", "origin", url)
        return List(folder)

    def test_each_call_goes_to_the_forge_that_owns_it(self):
        other = self.list_with_origin("a", "https://fake.example/org/r.git")
        hub = self.list_with_origin("b", "https://github.com/o/r.git")
        self.assertEqual((forge.github(other), forge.github(hub)), ("fake:org/r", "o/r"))
        self.assertEqual(forge.pr_view({"pr": {"number": 1, "repo": "fake:org/r"}}), {"state": "OPEN"})
        self.assertEqual(forge.pr_view({"pr": {"number": 1, "repo": "o/r"}}), {"state": "MERGED"})
        self.assertEqual(self.calls, [("other", "github"), ("github", "github"), ("other", "pr_view"), ("github", "pr_view")])

    def test_with_no_other_forge_nothing_extra_is_asked(self):
        hub = self.list_with_origin("c", "https://fake.example/org/r.git")
        with mock.patch.object(forge, "OTHERS", []), mock.patch.object(forge, "kind", side_effect=AssertionError("asked")):
            self.assertEqual(forge.github(hub), "o/r")
        self.assertEqual(self.calls, [("github", "github")])


class NotOnGitHub(unittest.TestCase):
    """A real shepherdr-task on a throwaway store, a fake hc and a fake gh that, as the real one, knows no GitHub repo
    for a remote elsewhere: ready pushes nothing and opens no pull request, and Accept merges the branch here."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store, self.repo, fakebin = (os.path.join(self.tmp, n) for n in ("store", "repo", "bin"))
        self.remote = os.path.join(self.tmp, "remote.git")
        os.makedirs(fakebin)
        self.gh_log = os.path.join(self.tmp, "gh.log")
        gh = os.path.join(fakebin, "gh")
        with open(gh, "w") as f:
            f.write(f"#!/bin/sh\necho \"$*\" >> {self.gh_log}\n"
                    "echo 'none of the git remotes configured for this repository point to a known GitHub host.' >&2\n"
                    "exit 1\n")
        hc = os.path.join(fakebin, "hc")
        with open(hc, "w") as f:
            f.write('#!/bin/sh\necho \'{"terminals": []}\'\n')
        for p in (gh, hc):
            os.chmod(p, 0o755)
        repo_at(self.repo)
        git(self.tmp, "init", "-q", "--bare", self.remote)
        git(self.repo, "remote", "add", "origin", self.remote)
        git(self.repo, "push", "-q", "origin", "main")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("HC_", "SHEPHERDR_", "CLAUDE"))}
        self.env = {**env, "SHEPHERDR_TASK_STORE": self.store, "SHEPHERDR_TASK_GH": gh,
                    "PATH": fakebin + os.pathsep + "/usr/bin:/bin"}

    def ht(self, *args):
        return subprocess.run([sys.executable, "-c", RUN, BIN, os.path.join(BIN, "shepherdr-task"), *args,
                               "--folder", self.repo], capture_output=True, text=True, env=self.env, cwd=self.repo)

    def worktree_task(self):
        p = self.ht("add", "Change the greeting")
        self.assertEqual(p.returncode, 0, p.stderr)
        wt = os.path.join(self.tmp, "wt")
        start = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "worktree", "add", "-q", "-b", "task/1", wt, "main")
        with open(os.path.join(wt, "hello.txt"), "w") as f:
            f.write("hello\n")
        git(wt, "add", "hello.txt")
        git(wt, "commit", "-q", "-m", "Change the greeting")
        [self.path] = [os.path.join(self.store, f) for f in os.listdir(self.store) if f.endswith(".json")]
        d = self.list()
        d["tasks"][0].update(state="running", mode="worktree", worktree=wt, branch="task/1", base="main", start=start,
                             started=1, agents=[])
        with open(self.path, "w") as f:
            json.dump(d, f)
        return wt

    def list(self):
        with open(self.path) as f:
            return json.load(f)

    def test_ready_pushes_nothing_and_accept_merges_here(self):
        wt = self.worktree_task()
        tip = git(wt, "rev-parse", "HEAD")
        p = self.ht("ready", "1", "--summary", "The greeting changed")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        t = self.list()["tasks"][0]
        self.assertEqual(t["state"], "ready")
        self.assertNotIn("pr", t)
        self.assertNotIn("attention", t)
        self.assertEqual(git(self.remote, "branch", "--list", "task/1"), "")  # nothing pushed
        p = self.ht("accept", "1")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("merged into main; done", p.stdout)
        self.assertEqual(git(self.repo, "rev-parse", "main"), tip)
        t = self.list()["tasks"][0]
        self.assertEqual((t["state"], t.get("merged"), t.get("pr")), ("done", True, None))
        with open(self.gh_log) as f:
            asked = f.read().splitlines()
        self.assertTrue(asked and all(a.startswith("repo view") for a in asked), asked)


if __name__ == "__main__":
    unittest.main()
