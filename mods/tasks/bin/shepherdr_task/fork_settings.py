"""Fork settings (GLOSSARY "Fork setting"): the fork's own keys under "fork" in settings.json, read in the same layers
as upstream's task settings: Everywhere, this machine's, the space that started the task (or the one on its folder),
then the repo's ("repos" -> <folder>); the most specific wins. service/fork-settings.ts writes them."""

from . import settings as S

DEFAULTS = {"language": "", "slug_max": 40, "fix_rounds": 3}
RANGES = {"slug_max": (10, 100), "fix_rounds": (0, 10)}


def _value(key, v):
    """A usable value for key, or None (unset or not one it takes)."""
    if key == "language":
        return v.strip() or None if isinstance(v, str) else None
    lo, hi = RANGES[key]
    return v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else None


def _fork(layer):
    f = layer.get("fork") if isinstance(layer, dict) else None
    return f if isinstance(f, dict) else {}


def fork_layers(s, space=None):
    """[(word, fork values)] least specific first: "all", "machine", "space", "repo"."""
    d = S.read_settings()
    folder = s.loc["folder"]
    machines = d.get("machines") if isinstance(d.get("machines"), dict) else {}
    spaces = d.get("spaces") if isinstance(d.get("spaces"), dict) else {}
    repos = d.get("repos") if isinstance(d.get("repos"), dict) else {}
    sp = spaces.get(S.bare(space)) if space else None
    if not isinstance(sp, dict):
        sp = next((v for v in spaces.values() if isinstance(v, dict) and v.get("folder") == folder), {})
    return [("all", _fork(d.get("everywhere"))), ("machine", _fork(machines.get(d.get("here") or S.LOCAL_MACHINE))),
            ("space", _fork(sp)), ("repo", _fork(repos.get(folder)))]


def fork_setting(s, key, space=None):
    """(value, by) for one fork key: by is the layer that set it, or "default"."""
    if key not in DEFAULTS:
        raise KeyError(key)
    value, by = DEFAULTS[key], "default"
    for word, layer in fork_layers(s, space):
        v = _value(key, layer.get(key))
        if v is not None:
            value, by = v, word
    return value, by


def fork_settings(s, space=None):
    """Every fork key's value for this folder's tasks: {"language": "", "slug_max": 40, "fix_rounds": 3}."""
    return {k: fork_setting(s, k, space)[0] for k in DEFAULTS}
