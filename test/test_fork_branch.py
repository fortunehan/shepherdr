"""{slug} in a task's branch name (fork_branch): whole words, no filler words, cut to fork.slug_max (40 by default);
upstream's patterns and -2 rule unchanged. Throwaway repos and settings file (NewWorktrees' fixture); no hc or gh."""
import home_guard  # noqa: F401
import json
import os
import sys
import unittest

import test_shepherdr_task as T

sys.path.insert(0, T.BIN)

from shepherdr_task.fork_branch import title_slug  # noqa: E402

LONG = "Make the review card show a much longer summary of every finding"


class TitleSlug(unittest.TestCase):
    def test_cut_at_a_word_boundary(self):
        out = title_slug(LONG)
        self.assertEqual(out, "make-review-card-show-much-longer")
        self.assertLessEqual(len(out), 40)
        self.assertNotEqual(LONG.lower().replace(" ", "-")[:40].strip("-"), out)

    def test_filler_words_dropped(self):
        self.assertEqual(title_slug("Fix the login page of an app"), "fix-login-page-app")
        self.assertEqual(title_slug("The"), "the")  # only filler: kept

    def test_limit(self):
        self.assertEqual(title_slug(LONG, 20), "make-review-card")
        self.assertEqual(title_slug(LONG, 100), "make-review-card-show-much-longer-summary-every-finding")

    def test_versions_apostrophes_and_odd_titles(self):
        self.assertEqual(title_slug("Release 3.1.42 isn't broken"), "release-3-1-42-isnt-broken")
        self.assertEqual(title_slug("Supercalifragilisticexpialidocious", 10), "supercalif")
        self.assertEqual(title_slug("分支名保留整词"), "task")
        self.assertEqual(title_slug(None), "task")


class BranchNames(unittest.TestCase):
    setUp, git, commit, task, new_worktree = (T.NewWorktrees.setUp, T.NewWorktrees.git, T.NewWorktrees.commit,
                                              T.NewWorktrees.task, T.NewWorktrees.new_worktree)

    def write_settings(self, d):
        with open(self.settings_file, "w") as f:
            json.dump(d, f)

    def test_default_pattern_long_title(self):
        t, path = self.new_worktree(self.task(LONG))
        self.assertEqual(t["branch"], "task/make-review-card-show-much-longer")
        self.assertEqual(self.git(path, "rev-parse", "--abbrev-ref", "HEAD"), t["branch"])

    def test_fork_slug_max(self):
        self.write_settings({"everywhere": {"fork": {"slug_max": 20}}})
        self.assertEqual(self.new_worktree(self.task(LONG))[0]["branch"], "task/make-review-card")
        self.write_settings({"everywhere": {"fork": {"slug_max": 20}},
                             "repos": {self.main: {"fork": {"slug_max": 50}}}})
        self.assertEqual(self.new_worktree(self.task(LONG))[0]["branch"],
                         "task/make-review-card-show-much-longer-summary-every")

    def test_taken_gets_dash_2_and_patterns_unchanged(self):
        self.assertEqual(self.new_worktree(self.task("Fix the login"))[0]["branch"], "task/fix-login")
        self.assertEqual(self.new_worktree(self.task("Fix a login"))[0]["branch"], "task/fix-login-2")
        self.write_settings({"everywhere": {"tasks": {"branch": "feat/{key}-{n}-{slug}"}}})
        self.assertEqual(self.new_worktree(self.task("Fix the login"))[0]["branch"], "feat/SHEP-3-3-fix-login")


if __name__ == "__main__":
    unittest.main()
