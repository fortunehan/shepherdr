"""{slug} in a task's branch name (GLOSSARY "Fork setting"): its title's whole words, lower case, joined by "-",
without filler words, cut at a word boundary to fork.slug_max characters (40 by default, as upstream).
launch.branch_for calls slug_for; upstream's {n}, {key} and -2 rules stay there."""

import re

from .fork_settings import fork_setting

FILLER = frozenset("a an the and or of to for in on at by with from into its is are be as".split())


def title_slug(title, limit=40):
    """A title's words that fit in limit characters, whole words only; versions (3.1.42) stay one word. Filler words
    go unless they are all it has; only a first word longer than the limit is cut. "task" when nothing is left."""
    words = re.findall(r"\d+(?:\.\d+)+|[a-z0-9]+", re.sub(r"['’]", "", str(title or "").lower()))
    words = [w.replace(".", "-") for w in words]
    words = [w for w in words if w not in FILLER] or words
    out = ""
    for w in words:
        nxt = f"{out}-{w}" if out else w
        if len(nxt) > limit:
            break
        out = nxt
    if not out and words:
        out = words[0][:limit].strip("-")
    return out or "task"


def slug_for(s, task):
    return title_slug(task.get("title"), fork_setting(s, "slug_max", task.get("space"))[0])
