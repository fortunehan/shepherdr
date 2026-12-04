// Open in VS Code, iTerm2 or Finder (SHEP2-16): a task's or space's folder opened in a Mac tool, or a path from a chat
// shown in Finder. Only these four, only on the Mac the service runs on. Reveal is `open -R`, which selects the item
// in Finder and never runs it, so an .app or a .command stays put; a folder action refuses an app or other package.
// Upstream's action dispatch (actions.ts act) only calls in here.
import { existsSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { basename, isAbsolute, join, normalize } from "node:path";
import type { Compat } from "./compat.ts";
import { spawn } from "./spawn.ts";

export type OpenHow = "vscode" | "iterm" | "finder" | "reveal";
const APPS: Record<Exclude<OpenHow, "reveal">, { id: string; name: string }> = {
  vscode: { id: "com.microsoft.VSCode", name: "VS Code" },
  iterm: { id: "com.googlecode.iterm2", name: "iTerm2" },
  finder: { id: "com.apple.finder", name: "Finder" },
};
/** folders macOS treats as one item that runs or loads (opening one in Finder would start it) */
const PACKAGE = /\.(app|bundle|framework|plugin|appex|prefpane|saver|kext|workflow|action|service|qlgenerator|mdimporter|xpc)\/?$/i;

/** what tests swap: the platform and the `open` program */
export const OPEN = { platform: process.platform as string, bin: () => process.env.SHEPHERDR_OPEN || "open" };

const fail = (why: string): never => { throw new Error(why); };

/** a path as typed in a chat: absolute or under ~, without a trailing line number (app.ts:12) */
export function pathOf(raw: unknown): string {
  if (typeof raw !== "string" || !raw.trim() || raw.length > 4096 || raw.includes("\0")) fail("That isn't a path.");
  let p = (raw as string).trim();
  if (p === "~" || p.startsWith("~/")) p = join(homedir(), p.slice(1));
  if (!isAbsolute(p)) fail("Only a full path can be shown (one starting with / or ~).");
  p = normalize(p);
  if (!existsSync(p)) {
    const bare = p.replace(/(:\d+){1,2}$/, "");
    if (bare !== p && existsSync(bare)) return bare;
    fail(`${p} doesn't exist on this Mac.`);
  }
  return p;
}

/** the folder a task (its worktree) or space opens, or why not */
function folderOf(b: any, compat: Compat): string {
  let folder: string | null = null, machine: string | null = null;
  if (typeof b.task === "string") {
    const t = compat.taskOf(b.task) ?? fail("That task isn't here any more.");
    folder = t.where?.folder || t.folder;
    machine = t.machine;
  } else if (typeof b.place === "string") {
    const s = compat.spaceOf(b.place) ?? fail("That space isn't here any more.");
    folder = s.folder;
    machine = s.machine;
  } else fail("Say which task or space to open.");
  if (machine) fail("That is on another machine: opening works only on the Mac Shepherdr runs on.");
  if (!folder) fail("It has no folder to open.");
  return folder!;
}

async function run(argv: string[]) {
  const p = spawn(argv, { stdout: "pipe", stderr: "pipe" });
  const [stderr, code] = await Promise.all([new Response(p.stderr).text(), p.exited]);
  return { code, stderr };
}

/** The fork-open action: { how, task | place } opens a folder; { how: "reveal", path, place? } shows a path in Finder. */
export async function forkOpen(b: any, compat: Compat): Promise<{ ok: true; path: string }> {
  const how = b?.how as OpenHow;
  if (!["vscode", "iterm", "finder", "reveal"].includes(how)) fail("Open can use VS Code, iTerm2 or Finder only.");
  if (OPEN.platform !== "darwin") fail("Opening works only when Shepherdr runs on a Mac.");
  let path: string;
  if (how === "reveal") {
    if (typeof b.place === "string") {
      const s = compat.spaceOf(b.place);
      if (s?.machine) fail("That chat is on another machine: Finder shows paths on the Mac Shepherdr runs on.");
    }
    path = pathOf(b.path);
  } else {
    path = pathOf(folderOf(b, compat));
    if (!statSync(path).isDirectory()) fail(`${path} isn't a folder.`);
    if (PACKAGE.test(path) || existsSync(join(path, "Contents", "Info.plist"))) fail(`${basename(path)} is an app or package, not a folder: it is never opened, only shown in Finder.`);
  }
  const app = how === "reveal" ? APPS.finder : APPS[how];
  const argv = how === "reveal" ? [OPEN.bin(), "-R", path] : [OPEN.bin(), "-b", app.id, path];
  const r = await run(argv).catch((e) => ({ code: 1, stderr: String(e) }));
  if (r.code !== 0) {
    if (/LSCopyApplicationURLsForBundleIdentifier|Unable to find application/i.test(r.stderr)) fail(`${app.name} isn't installed on this Mac.`);
    fail(`${app.name} couldn't open it: ${r.stderr.trim().split("\n").pop() || "no reason given"}.`);
  }
  return { ok: true, path };
}
