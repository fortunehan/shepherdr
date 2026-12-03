"""Output follows the person's language (GLOSSARY "Fork setting" fork.language). fork.language empty: agents write to
the person in the language of the last message they typed; set: always in that language. The Assistant records the
language the person asked in on each task it adds (`--set language=<it>`), so a worker starts in it.

Upstream files only call in: settings.set_task (the --set key), settings.task_settings (the Settings block's Language
line), launch.brief/handoff (the rule after the worker instructions) and assistant_settings.session_note (the
Assistant's rule)."""

import re
import types
import unicodedata

from . import settings as S
from .fork_settings import fork_setting

KEY = "language"
CODES = {"en": "English", "english": "English", "zh": "Chinese", "zh-cn": "Chinese", "zh-hans": "Chinese", "cn": "Chinese",
         "chinese": "Chinese", "中文": "Chinese", "简体中文": "Chinese", "汉语": "Chinese", "zh-tw": "Traditional Chinese",
         "zh-hk": "Traditional Chinese", "zh-hant": "Traditional Chinese", "繁體中文": "Traditional Chinese",
         "ja": "Japanese", "jp": "Japanese", "日本語": "Japanese", "ko": "Korean", "kr": "Korean", "한국어": "Korean",
         "es": "Spanish", "español": "Spanish", "fr": "French", "français": "French", "de": "German", "deutsch": "German",
         "pt": "Portuguese", "it": "Italian", "ru": "Russian", "nl": "Dutch", "sv": "Swedish", "pl": "Polish",
         "tr": "Turkish", "vi": "Vietnamese", "th": "Thai", "id": "Indonesian", "ar": "Arabic", "he": "Hebrew",
         "hi": "Hindi", "uk": "Ukrainian"}

FOLLOW = ("the person's: write to them in the language of the last message they typed to you, {start} until they write "
          "(follows the person)")
FIXED = "{lang}: write everything the person reads in {lang}, whatever language they write in"
ENGLISH = ("Task titles, code, comments, identifiers, commit messages, branch names, pull request titles and "
           "`--agents-md` lines stay in English.")
WORKER_RULE = ("- Language, as the Settings block's Language line says: write everything the person reads in it: your "
               "chat, status lines, questions and their cards, the ready summary, `--explain`, `--check` and `--details`, "
               "your proof and every artifact (a proof's title still ends in \" · Proof\"). When it follows the person, the "
               "last message the person typed to you decides (news, hooks, tool output and notifications never do); until "
               "they write, the language it names, else the brief's. " + ENGLISH)
ASSISTANT_FOLLOW = ("Language (fork.language: follows the person): reply in the language of the last message the person "
                    "typed, never that of news, hooks, tool output or notifications. On each task you add, record the "
                    "language the person asked in with --set language=<it> (e.g. --set language=Chinese): its brief's "
                    "Language line names it.")
ASSISTANT_FIXED = ("Language (fork.language: {lang}, {by}): write everything the person reads in {lang}, whatever they "
                   "write in; every brief says so, so add no --set language.")
ASSISTANT_END = (" Everything the person reads is in that language: chat, status lines, question cards, summaries, proofs "
                 "and artifacts. Write every task title in English, even when the person asks in another language (a "
                 "branch name is made from it); code, comments, identifiers, commit messages, branch names and pull "
                 "request titles stay in English too.")


def name(value):
    """A language as the Settings block names it ("zh", "中文" -> "Chinese"); "" for none; None when it isn't one."""
    v = " ".join(str(value or "").split()).strip("\"'").strip()
    if not v or v.lower() in ("default", "follow"):
        return ""
    if v.lower() in CODES:
        return CODES[v.lower()]
    letters = "".join("a" if unicodedata.category(c).startswith("M") else c for c in v)
    if len(v) > 30 or not re.fullmatch(r"[^\W\d_]+(?:[ \-]\(?[^\W\d_]+\)?)*", letters):
        return None
    return v[0].upper() + v[1:]


def set_task(t, key, value):
    """settings.set_task's hook: True when key is this one (`--set language=Chinese`; "" or "default" clears it)."""
    if key.strip().lower() != KEY:
        return False
    lang = name(value)
    if lang is None:
        raise S.Fail(f"language is a language's name or code (Chinese, zh, English), not {value.strip()!r}.")
    sets = t.setdefault("set", {})
    if lang:
        sets[KEY] = lang
    else:
        sets.pop(KEY, None)
    if not sets:
        t.pop("set", None)
    return True


def fixed(s, space=None):
    """(language, by) of fork.language for this folder's tasks: ("", "default") when it follows the person."""
    value, by = fork_setting(s, KEY, space)
    lang = name(value) or ""
    return (lang, by) if lang else ("", "default")


def line(s, t, space=None):
    """The Settings block's Language line, as task_settings' rows: {label, text, value, by, from}."""
    lang, by = fixed(s, space)
    if lang:
        text, value = FIXED.format(lang=lang), lang
    else:
        value = (t.get("set") or {}).get(KEY) or ""
        text = FOLLOW.format(start=value or "the brief's")
        by = "task" if value else None
    return {"label": "Language", "text": text, "value": value, "by": by, "from": S.FROM_WORDS.get(by, by)}


def with_rule(instructions):
    """The worker instructions with the language rule as their last bullet."""
    return f"{instructions.rstrip()}\n{WORKER_RULE}" if instructions else instructions


def assistant_note(space, text):
    """assistant_settings.session_note's hook: the language rule at the end of the Assistant's last line, so the note
    keeps its lines (the Reactions guide stays last)."""
    from .assistant_settings import space_folder
    try:
        folder = space_folder(space)
    except Exception:
        folder = None
    lang, by = fixed(types.SimpleNamespace(loc={"folder": folder}), space)
    rule = ASSISTANT_FIXED.format(lang=lang, by=S.SET_BY.get(by, by)) if lang else ASSISTANT_FOLLOW
    return f"{text} {rule}{ASSISTANT_END}" if text else text


S.SET_KEYS.setdefault(KEY, KEY)
