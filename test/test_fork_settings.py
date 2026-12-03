"""Fork settings (fork.language, fork.slug_max, fork.fix_rounds) as shepherdr-task reads them: Everywhere, the machine,
the space, then the repo; the most specific wins. A throwaway settings file; no hc."""
import home_guard  # noqa: F401
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "mods", "tasks", "bin")
sys.path.insert(0, BIN)

import shepherdr_task.settings as settings  # noqa: E402
from shepherdr_task import fork_settings as F  # noqa: E402


class ForkSettingLayers(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.file = os.path.join(self.dir, "settings.json")
        p = mock.patch.object(settings, "SETTINGS", self.file)
        p.start()
        self.addCleanup(p.stop)
        self.repo = os.path.join(self.dir, "shop")
        self.s = types.SimpleNamespace(loc={"folder": self.repo, "kind": "repo"})

    def write(self, d):
        with open(self.file, "w") as f:
            json.dump(d, f)

    def test_defaults_without_a_file(self):
        self.assertEqual(F.fork_settings(self.s), {"language": "", "slug_max": 40, "fix_rounds": 3})
        self.assertEqual(F.fork_setting(self.s, "language"), ("", "default"))

    def test_each_layer_wins_over_the_one_before(self):
        d = {"everywhere": {"fork": {"language": "English", "slug_max": 30, "fix_rounds": 1}}}
        self.write(d)
        self.assertEqual(F.fork_setting(self.s, "slug_max"), (30, "all"))
        d["machines"] = {"local": {"fork": {"slug_max": 50}}}
        self.write(d)
        self.assertEqual(F.fork_setting(self.s, "slug_max"), (50, "machine"))
        d["spaces"] = {"sp1": {"folder": "/elsewhere", "fork": {"slug_max": 60, "language": "中文"}}}
        self.write(d)
        self.assertEqual(F.fork_setting(self.s, "slug_max", "sp1"), (60, "space"))
        self.assertEqual(F.fork_setting(self.s, "language", "vm/sp1"), ("中文", "space"))
        d["repos"] = {self.repo: {"fork": {"slug_max": 70, "fix_rounds": 5}}}
        self.write(d)
        self.assertEqual(F.fork_settings(self.s, "sp1"), {"language": "中文", "slug_max": 70, "fix_rounds": 5})
        self.assertEqual(F.fork_setting(self.s, "fix_rounds", "sp1"), (5, "repo"))
        # another repo started from the same space: no repo layer, the space's
        other = types.SimpleNamespace(loc={"folder": os.path.join(self.dir, "blog"), "kind": "repo"})
        self.assertEqual(F.fork_setting(other, "slug_max", "sp1"), (60, "space"))
        self.assertEqual(F.fork_setting(other, "fix_rounds", "sp1"), (1, "all"))

    def test_space_on_the_folder_when_none_named(self):
        self.write({"spaces": {"sp2": {"folder": self.repo, "fork": {"language": "Deutsch"}}}})
        self.assertEqual(F.fork_setting(self.s, "language"), ("Deutsch", "space"))

    def test_a_pushed_copy_reads_its_own_machine(self):
        self.write({"here": "vm", "machines": {"local": {"fork": {"fix_rounds": 9}}, "vm": {"fork": {"fix_rounds": 2}}}})
        self.assertEqual(F.fork_setting(self.s, "fix_rounds"), (2, "machine"))

    def test_bad_values_are_skipped(self):
        self.write({"everywhere": {"fork": {"slug_max": 45, "fix_rounds": 2, "language": "English"}},
                    "repos": {self.repo: {"fork": {"slug_max": 5, "fix_rounds": True, "language": "  "}}},
                    "spaces": {"sp1": {"folder": self.repo, "fork": "nope"}}})
        self.assertEqual(F.fork_settings(self.s, "sp1"), {"language": "English", "slug_max": 45, "fix_rounds": 2})

    def test_upstream_task_settings_ignore_the_fork_section(self):
        self.write({"everywhere": {"fork": {"slug_max": 50}}, "repos": {self.repo: {"fork": {"fix_rounds": 4}}}})
        out = settings.settings_for(self.s)
        self.assertNotIn("fork", out)

    def test_unknown_key(self):
        with self.assertRaises(KeyError):
            F.fork_setting(self.s, "merge")


if __name__ == "__main__":
    unittest.main()
