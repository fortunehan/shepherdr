import { expect, test } from "bun:test";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { configOf, setConfig } from "./next.ts";

// Fork settings: the service keeps fork.language, fork.slug_max and fork.fix_rounds, and still refuses keys it doesn't know.
const pick = { agent: "claude", model: null, effort: null, fast: false, perm: null };

function withFile(d: any, fn: (path: string) => void) {
  const dir = mkdtempSync(join(tmpdir(), "fork-settings-"));
  const was = process.env.SHEPHERDR_TASK_SETTINGS;
  const path = join(dir, "settings.json");
  process.env.SHEPHERDR_TASK_SETTINGS = path;
  try {
    writeFileSync(path, JSON.stringify(d));
    fn(path);
  } finally {
    process.env.SHEPHERDR_TASK_SETTINGS = was;
    rmSync(dir, { recursive: true, force: true });
  }
}
const read = (p: string) => JSON.parse(readFileSync(p, "utf8"));
const config = (spaces: string[] = []) => configOf({ defaults: { Chats: pick, Tasks: pick, Reviews: pick } as any, spaces, secrets: [], plans: [], repos: [] });
const shop = { id: "sp1", name: "shop", machine: null, folder: "/home/u/dev/shop", repo: "/home/u/dev/shop" };

test("the three keys save and read back on Everywhere, with defaults when unset", () => {
  withFile({ everywhere: { tasks: { merge: "checks" } } }, (p) => {
    expect(config().fork).toEqual({ defaults: { language: "", slug_max: 40, fix_rounds: 3 }, all: {}, spaces: {}, repos: {} });
    setConfig("all", "fork.language", "中文");
    setConfig("all", "fork.slug_max", 60);
    setConfig("all", "fork.fix_rounds", "5");
    expect(read(p).everywhere).toEqual({ tasks: { merge: "checks" }, fork: { language: "中文", slug_max: 60, fix_rounds: 5 } });
    expect(config().fork!.all).toEqual({ language: "中文", slug_max: 60, fix_rounds: 5 });
    // empty language and null: back to following
    setConfig("all", "fork.language", "  ");
    setConfig("all", "fork.slug_max", null);
    setConfig("all", "fork.fix_rounds", null);
    expect(read(p).everywhere).toEqual({ tasks: { merge: "checks" } });
  });
});

test("from a space: language is the space's, the task numbers the repo's it sits on", () => {
  withFile({}, (p) => {
    setConfig("sp1", "fork.language", "English", shop);
    setConfig("sp1", "fork.slug_max", 30, shop);
    setConfig("repo:/home/u/dev/shop", "fork.fix_rounds", 0);
    const f = read(p);
    expect(f.spaces.sp1).toEqual({ folder: "/home/u/dev/shop", name: "shop", fork: { language: "English" } });
    expect(f.repos["/home/u/dev/shop"]).toEqual({ fork: { slug_max: 30, fix_rounds: 0 } });
    const c = config(["sp1"]).fork!;
    expect(c.spaces).toEqual({ sp1: { language: "English" } });
    expect(c.repos).toEqual({ "/home/u/dev/shop": { slug_max: 30, fix_rounds: 0 } });
    expect(() => setConfig("repo:/home/u/dev/shop", "fork.language", "English")).toThrow("That is set per space.");
    expect(() => setConfig("sp1", "fork.slug_max", 30, { ...shop, repo: null })).toThrow("This space isn't in a repo");
  });
});

test("bad values and unknown keys are refused, the file untouched", () => {
  withFile({ everywhere: { fork: { slug_max: 50 } } }, (p) => {
    const before = readFileSync(p, "utf8");
    expect(() => setConfig("all", "fork.slug_max", 5)).toThrow("Pick a whole number from 10 to 100.");
    expect(() => setConfig("all", "fork.slug_max", 40.5)).toThrow();
    expect(() => setConfig("all", "fork.fix_rounds", 11)).toThrow();
    expect(() => setConfig("all", "fork.language", "<script>")).toThrow("Not a language name.");
    expect(() => setConfig("all", "fork.other", 1)).toThrow("That setting can't be changed here.");
    expect(() => setConfig("all", "fork.__proto__", 1)).toThrow("That setting can't be changed here.");
    expect(() => setConfig("all", "nonsense.key", 1)).toThrow("That setting can't be changed here.");
    expect(() => setConfig("all", "tasks.slug_max", 30)).toThrow("That setting can't be changed here.");
    expect(readFileSync(p, "utf8")).toBe(before);
  });
});

test("a hand-written bad value is left out of what the window shows", () => {
  withFile({ everywhere: { fork: { slug_max: 500, language: "English", fix_rounds: "x" } } }, () => {
    expect(config().fork!.all).toEqual({ language: "English" });
  });
});
