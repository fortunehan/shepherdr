// SHEP2-16: Open in VS Code, iTerm2 or Finder, through the page's action. A fake `open` (SHEPHERDR_OPEN) notes what
// it was asked and says an app is missing as macOS's does; folders are real ones in a scratch dir.
import { afterAll, beforeEach, expect, test } from "bun:test";
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Compat } from "./compat.ts";
import { act } from "./actions.ts";
import { OPEN } from "./fork-open.ts";

const dir = mkdtempSync(join(tmpdir(), "fork-open-"));
const log = join(dir, "open.log");
const fake = join(dir, "open");
writeFileSync(fake, `#!/bin/sh
for id in $FAKE_OPEN_MISSING; do
  [ "$2" = "$id" ] && { echo "LSCopyApplicationURLsForBundleIdentifier() failed while trying to determine the application with bundle identifier $id." >&2; exit 1; }
done
printf '%s\\n' "$*" >> "${log}"
`);
chmodSync(fake, 0o755);
const repo = join(dir, "repo"), wt = join(dir, "wt"), app = join(dir, "Tool.app"), cmd = join(dir, "run.command");
for (const d of [repo, wt, join(app, "Contents")]) mkdirSync(d, { recursive: true });
writeFileSync(join(app, "Contents", "Info.plist"), "<plist/>");
writeFileSync(cmd, "#!/bin/sh\ntouch " + join(dir, "ran") + "\n");
chmodSync(cmd, 0o755);
const saved = { ...OPEN, env: process.env.SHEPHERDR_OPEN };

function world() {
  const c = new Compat() as any;
  const tasks: Record<string, any> = {
    "APP-1": { ref: "APP-1", folder: repo, machine: null, where: { folder: wt } },
    "vm:APP-2": { ref: "APP-2", folder: "/srv/app", machine: "vm", where: { folder: "/srv/app-wt" } },
    "APP-3": { ref: "APP-3", folder: join(dir, "gone"), machine: null, where: { folder: null } },
  };
  const spaces: Record<string, any> = { sp1: { id: "sp1", folder: repo, machine: null }, "vm/sp2": { id: "vm/sp2", folder: "/srv", machine: "vm" }, apps: { id: "apps", folder: app, machine: null }, file: { id: "file", folder: join(repo, "a.txt"), machine: null } };
  c.taskOf = (id: string) => tasks[id] ?? null;
  c.spaceOf = (id: string) => spaces[id] ?? null;
  return { c, hub: { terminals: new Map() } as any };
}
const opened = () => { try { return readFileSync(log, "utf8").trim().split("\n").filter(Boolean); } catch { return []; } };
const go = (b: any) => { const w = world(); return act(w.hub, { type: "fork-open", ...b }, w.c); };

beforeEach(() => {
  rmSync(log, { force: true });
  OPEN.platform = "darwin";
  process.env.SHEPHERDR_OPEN = fake;
  delete process.env.FAKE_OPEN_MISSING;
});
afterAll(() => {
  OPEN.platform = saved.platform;
  if (saved.env === undefined) delete process.env.SHEPHERDR_OPEN; else process.env.SHEPHERDR_OPEN = saved.env;
  rmSync(dir, { recursive: true, force: true });
});

test("a task's worktree opens in VS Code, iTerm2 and Finder by each app's bundle id", async () => {
  expect(await go({ how: "vscode", task: "APP-1" })).toEqual({ ok: true, path: wt });
  expect(await go({ how: "iterm", task: "APP-1" })).toEqual({ ok: true, path: wt });
  expect(await go({ how: "finder", task: "APP-1" })).toEqual({ ok: true, path: wt });
  expect(opened()).toEqual([`-b com.microsoft.VSCode ${wt}`, `-b com.googlecode.iterm2 ${wt}`, `-b com.apple.finder ${wt}`]);
});

test("a space opens its own folder", async () => {
  expect(await go({ how: "iterm", place: "sp1" })).toEqual({ ok: true, path: repo });
  expect(opened()).toEqual([`-b com.googlecode.iterm2 ${repo}`]);
});

test("reveal shows a chat's path in Finder: a ~ path, a trailing line number dropped", async () => {
  const file = join(repo, "app.ts");
  writeFileSync(file, "");
  expect(await go({ how: "reveal", path: `${file}:12`, place: "sp1" })).toEqual({ ok: true, path: file });
  const home = process.env.HOME!;
  expect(await go({ how: "reveal", path: "~" })).toEqual({ ok: true, path: home });
  expect(opened()).toEqual([`-R ${file}`, `-R ${home}`]);
});

test("an app or a .command is only shown, never run; opening one as a folder is refused", async () => {
  expect(await go({ how: "reveal", path: app })).toEqual({ ok: true, path: app });
  expect(await go({ how: "reveal", path: cmd })).toEqual({ ok: true, path: cmd });
  expect(opened()).toEqual([`-R ${app}`, `-R ${cmd}`]);
  await expect(go({ how: "finder", place: "apps" })).rejects.toThrow("Tool.app is an app or package, not a folder");
  await expect(go({ how: "vscode", place: "apps" })).rejects.toThrow("is an app or package");
  expect(opened()).toHaveLength(2);
  expect(() => readFileSync(join(dir, "ran"))).toThrow();
});

test("a path that doesn't exist says so, and nothing opens", async () => {
  await expect(go({ how: "reveal", path: join(dir, "nope.txt") })).rejects.toThrow(`${join(dir, "nope.txt")} doesn't exist on this Mac.`);
  await expect(go({ how: "vscode", task: "APP-3" })).rejects.toThrow("doesn't exist on this Mac.");
  await expect(go({ how: "reveal", path: "src/app.ts" })).rejects.toThrow("Only a full path");
  expect(opened()).toEqual([]);
});

test("an app that isn't installed says which", async () => {
  process.env.FAKE_OPEN_MISSING = "com.microsoft.VSCode com.googlecode.iterm2";
  await expect(go({ how: "vscode", task: "APP-1" })).rejects.toThrow("VS Code isn't installed on this Mac.");
  await expect(go({ how: "iterm", place: "sp1" })).rejects.toThrow("iTerm2 isn't installed on this Mac.");
  expect(opened()).toEqual([]);
});

test("another machine's task, space or chat, a file as a folder, an unknown tool and a non-Mac service are refused", async () => {
  await expect(go({ how: "vscode", task: "vm:APP-2" })).rejects.toThrow("on another machine");
  await expect(go({ how: "finder", place: "vm/sp2" })).rejects.toThrow("on another machine");
  await expect(go({ how: "reveal", path: repo, place: "vm/sp2" })).rejects.toThrow("on another machine");
  writeFileSync(join(repo, "a.txt"), "");
  await expect(go({ how: "finder", place: "file" })).rejects.toThrow("a.txt isn't a folder.");
  await expect(go({ how: "terminal", task: "APP-1" })).rejects.toThrow("VS Code, iTerm2 or Finder only");
  await expect(go({ how: "vscode", task: "APP-9" })).rejects.toThrow("That task isn't here any more.");
  OPEN.platform = "linux";
  await expect(go({ how: "finder", task: "APP-1" })).rejects.toThrow("only when Shepherdr runs on a Mac");
  expect(opened()).toEqual([]);
});
