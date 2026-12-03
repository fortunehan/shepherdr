"""Output follows the person's language (fork.language): the Settings block's Language line when it follows the
person, when it is fixed and when the Assistant recorded the person's language on the task; the rule in a worker's
brief and in the Assistant's session note. A throwaway settings file; hc is faked."""
import home_guard  # noqa: F401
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

import shepherdr_task.settings as settings  # noqa: E402
import shepherdr_task.assistant_settings as aset  # noqa: E402
import shepherdr_task.launch as launch  # noqa: E402
import shepherdr_task.reactions as reactions  # noqa: E402
from shepherdr_task import fork_language as L  # noqa: E402
from shepherdr_task.base import Fail  # noqa: E402

FOLLOW_NONE = ("- Language: the person's: write to them in the language of the last message they typed to you, the "
               "brief's until they write (follows the person)")


class Store:
    def __init__(self, tasks, folder):
        self.data, self.loc = {"tasks": tasks}, {"folder": folder, "kind": "repo", "name": "shop"}
        self.prefix, self.slug = "SHOP", "shop"

    def name(self, t):
        return f"SHOP-{t['id']}"


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.file = os.path.join(self.dir, "settings.json")
        self.repo = os.path.join(self.dir, "shop")
        for target, name, value in [(settings, "SETTINGS", self.file), (reactions, "SETTINGS", self.file)]:
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch("shepherdr_task.sandbox.check", return_value=None)
        p.start()
        self.addCleanup(p.stop)

    def write(self, d):
        with open(self.file, "w") as f:
            json.dump(d, f)

    def block(self, t, sources=False):
        return settings.settings_block(Store([t], self.repo), t, argv=["claude"], sources=sources)

    def language(self, t, sources=False):
        return next(x for x in self.block(t, sources).splitlines() if x.startswith("- Language:"))


class LanguageLine(Base):
    def test_empty_follows_the_person(self):
        t = {"id": 1, "title": "Fix login", "mode": "worktree"}
        self.assertEqual(self.language(t), FOLLOW_NONE)
        self.assertEqual(self.language(t, sources=True), FOLLOW_NONE + " (Herdr's default)")
        row = next(x for x in settings.task_settings(Store([t], self.repo), t, argv=["claude"]) if x["label"] == "Language")
        self.assertEqual((row["value"], row["by"], row["from"]), ("", None, "default"))

    def test_fixed_language_and_who_set_it(self):
        t = {"id": 1, "title": "Fix login", "mode": "worktree"}
        self.write({"everywhere": {"fork": {"language": "English"}}})
        self.assertEqual(self.language(t), "- Language: English: write everything the person reads in English, whatever "
                                           "language they write in (your setting everywhere)")
        self.write({"everywhere": {"fork": {"language": "English"}}, "repos": {self.repo: {"fork": {"language": "zh"}}}})
        self.assertEqual(self.language(t), "- Language: Chinese: write everything the person reads in Chinese, whatever "
                                           "language they write in (this repo's setting)")
        # a fixed language wins over the language the person asked in
        settings.set_task(t, "language", "Japanese")
        self.assertIn("- Language: Chinese: ", self.block(t))

    def test_the_assistants_record_of_the_persons_language(self):
        t = {"id": 1, "title": "Fix login", "mode": "worktree"}
        settings.set_task(t, "language", "中文")
        self.assertEqual(t["set"], {"language": "Chinese"})
        self.assertEqual(self.language(t), "- Language: the person's: write to them in the language of the last message "
                                           "they typed to you, Chinese until they write (follows the person) "
                                           "(set by the assistant for this task)")
        settings.set_task(t, "language", "default")
        self.assertNotIn("set", t)
        self.assertEqual(self.language(t), FOLLOW_NONE)

    def test_set_opts_and_bad_values(self):
        t = {"id": 1, "title": "x"}
        settings.set_opts(t, type("A", (), {"set": ["language=Deutsch", "review=off"]})())
        self.assertEqual(t["set"], {"language": "German", "review": "off"})
        for bad in ("<b>x</b>", "12", "a" * 40):
            with self.assertRaises(Fail):
                settings.set_task(t, "language", bad)
        self.assertEqual(settings.SET_KEYS["language"], "language")  # automations' --set check reads it

    def test_brief_carries_the_rule_and_the_line(self):
        t = {"id": 3, "title": "Fix login", "prompt": "Make the login button work.", "mode": "worktree"}
        with mock.patch.object(launch, "closing_line", return_value=""), \
                mock.patch.object(launch, "keep_review", lambda *a: None):
            text = launch.brief(Store([t], self.repo), t, argv=["claude"])
            taken = launch.handoff(Store([t], self.repo), t, None, argv=["claude"])
        for b in (text, taken):
            self.assertIn(L.WORKER_RULE, b)
            self.assertIn(FOLLOW_NONE, b)
            self.assertIn("Task titles, code, comments, identifiers, commit messages, branch names, pull request titles", b)
        self.assertLess(text.index(L.WORKER_RULE), text.index("Your task, SHOP-3"))


class AssistantNote(Base):
    def setUp(self):
        super().setUp()
        self.terminals = {"t5": {"state": "live", "turn": 3, "labels": {"shepherdr.role": "coordinator", "shepherdr.space": "sp1"}}}

        def hc_json(*args):
            return self.terminals.get(args[1]) if args[0] == "get" else None

        def run(args, **_):
            return subprocess.CompletedProcess(args, 0, "", "")
        for target, name, value in [(aset, "hc_json", hc_json), (aset, "run", run), (reactions, "run", run),
                                    (aset, "space_folder", lambda space, d=None: self.repo)]:
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_follows_the_person(self):
        note = aset.session_note("t5")
        self.assertTrue(note.startswith("Your settings: "))
        self.assertIn(L.ASSISTANT_FOLLOW, note)
        self.assertIn("--set language=<it>", note)
        self.assertIn("Write every task title in English", note)
        self.assertIn("chat, status lines, question cards, summaries, proofs and artifacts", note)

    def test_fixed(self):
        self.write({"spaces": {"sp1": {"fork": {"language": "English"}}}})
        note = aset.session_note("t5")
        self.assertIn("Language (fork.language: English, its space's setting): write everything the person reads in "
                      "English", note)
        self.assertIn("add no --set language", note)
        self.assertIn("Write every task title in English", note)
        self.assertNotIn(L.ASSISTANT_FOLLOW, note)

    def test_a_worker_gets_no_assistant_rule(self):
        self.terminals["t9"] = {"state": "live", "turn": 1, "labels": {"shepherdr.task": "dev#1", "shepherdr.task.space": "sp1"}}
        self.assertNotIn("fork.language", aset.session_note("t9"))


class UpstreamTemplates(unittest.TestCase):
    def test_templates_untouched(self):
        out = subprocess.run(["git", "-C", ROOT, "diff", "--name-only", "origin/main", "--", "templates",
                              "mods/tasks/bin/shepherdr_task/templates.py"], capture_output=True, text=True)
        if out.returncode:
            self.skipTest("no origin/main here")
        self.assertEqual(out.stdout.strip(), "")


if __name__ == "__main__":
    unittest.main()
