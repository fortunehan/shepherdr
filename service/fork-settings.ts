// Fork settings (GLOSSARY "Fork setting"): the fork's own keys, kept under "fork" in each layer of settings.json and
// never named like an upstream key. Upstream's settings window only calls in here (next.ts configOf and setConfig).
// fork.language: empty follows the person; fork.slug_max: a branch title's longest length; fork.fix_rounds: how many
// failed-check rounds an agent gets before the person takes over. Layers as shepherdr-task reads them
// (shepherdr_task/fork_settings.py): Everywhere, a machine, a space, a repo; the most specific wins.
import { repoLayer } from "./settings.ts";
import type { ForkConfig, ForkValues } from "../web/shared/fork-types.ts";

export const FORK_DEFAULTS: Required<ForkValues> = { language: "", slug_max: 40, fix_rounds: 3 };
/** keys kept per repo (they shape a task); the rest per space */
const REPO_KEYS = new Set(["slug_max", "fix_rounds"]);
const RANGES: Record<string, [number, number]> = { slug_max: [10, 100], fix_rounds: [0, 10] };
const LANGUAGE = /^[\p{L}\p{M}][\p{L}\p{M} ()._-]{0,39}$/u;

export const isForkKey = (key: string) => key.startsWith("fork.");

/** A value as the file keeps it; null unsets it (back to the level above). Throws on anything else. */
export function forkValue(field: string, value: unknown): string | number | null {
  if (value === null || value === undefined) return null;
  if (field === "language") {
    const v = String(value).trim();
    if (!v) return null;
    if (!LANGUAGE.test(v)) throw new Error("Not a language name.");
    return v;
  }
  const range = RANGES[field];
  if (!range) throw new Error("That setting can't be changed here.");
  const n = typeof value === "number" ? value : Number(String(value).trim());
  if (!Number.isInteger(n) || n < range[0] || n > range[1]) throw new Error(`Pick a whole number from ${range[0]} to ${range[1]}.`);
  return n;
}

/** One fork key changed from the settings window (setConfig's place and scope): "all", "repo:<key>" or a space id.
 *  From a space, slug_max and fix_rounds go to the repo it sits on, language to the space. Returns `next`. */
export function setFork(next: any, place: string, key: string, value: unknown, scope?: { id: string; name: string; machine: string | null; folder?: string | null; repo?: string | null } | null) {
  const field = key.slice(5);
  if (!Object.hasOwn(FORK_DEFAULTS, field)) throw new Error("That setting can't be changed here.");
  const v = forkValue(field, value);
  const all = place === "all";
  const repoPlace = place.startsWith("repo:") ? place.slice(5) : null;
  const perRepo = REPO_KEYS.has(field);
  if (repoPlace && !perRepo) throw new Error("That is set per space.");
  if (!all && !repoPlace && (!scope || ["__proto__", "constructor", "prototype"].includes(place))) throw new Error("That space isn't here any more.");
  const repo = repoPlace ?? (perRepo && !all ? scope?.repo ?? null : null);
  if (!all && perRepo && !repo) throw new Error("This space isn't in a repo or folder tasks can use.");
  if (repo !== null && !/^(\/|[\w.-]+:\/)/.test(repo)) throw new Error("That repo isn't here any more.");
  let layer: any;
  if (all) layer = (next.everywhere ??= {});
  else if (repo) layer = repoLayer(next, repo, scope?.id ?? null);
  else {
    layer = ((next.spaces ??= {})[place] ??= {});
    if (scope!.folder) layer.folder = scope!.folder;
    layer.name = scope!.name;
    if (scope!.machine) layer.machine = scope!.machine;
  }
  const own = { ...(layer.fork ?? {}) };
  if (v === null) delete own[field]; else own[field] = v;
  if (Object.keys(own).length) layer.fork = own; else delete layer.fork;
  return next;
}

/** A layer's own fork values: only the known keys with a usable value. */
export function forkOwn(layer: any): ForkValues {
  const f = layer?.fork;
  const out: ForkValues = {};
  if (!f || typeof f !== "object") return out;
  for (const k of Object.keys(FORK_DEFAULTS) as (keyof ForkValues)[]) {
    try { const v = forkValue(k, f[k]); if (v !== null) (out as any)[k] = v; } catch {}
  }
  return out;
}

/** What the settings window shows: the defaults, Everywhere's own, and each space's and repo's own (only those set). */
export function forkConfigOf(f: any): ForkConfig {
  const pick = (o: any) => Object.fromEntries(Object.entries(o && typeof o === "object" ? o : {}).map(([k, l]) => [k, forkOwn(l)]).filter(([, v]) => Object.keys(v as object).length));
  return { defaults: { ...FORK_DEFAULTS }, all: forkOwn(f?.everywhere), spaces: pick(f?.spaces), repos: pick(f?.repos) };
}
