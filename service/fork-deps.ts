// Fork: who waits for whom (SHEP2-13). Adds `deps` to each snapshot task from its list's `after` ids, so the Tasks
// panel can draw the lines between them. `after`: the tasks it still waits for; `then`: the tasks still waiting for it.
// A done or removed task holds nothing up, and a task that has started waits for nothing.
import type { Task } from "../web/shared/types.ts";

export type TaskDeps = NonNullable<Task["deps"]>;

const WAITING = new Set(["todo", "queued", "scheduled"]);

const idOf = (r: any) => (r.machine ? `${r.machine}:${r.ref}` : String(r.ref));
const listOf = (r: any) => `${r.machine ?? ""}|${r.folder}`;

export function withDeps<T extends Task>(tasks: T[], rows: any[]): T[] {
  const byList = new Map<string, Map<string, any>>();
  for (const r of rows) {
    const k = listOf(r);
    if (!byList.has(k)) byList.set(k, new Map());
    byList.get(k)!.set(String(r.id), r);
  }
  const shown = new Set(tasks.map((t) => t.id));
  const after = new Map<string, string[]>();
  const then = new Map<string, string[]>();
  for (const r of rows) {
    if (!WAITING.has(r.section)) continue;
    const list = byList.get(listOf(r))!;
    const me = idOf(r);
    const ids = Array.isArray(r.x?.after) ? r.x.after : [];
    for (const id of new Set(ids.map(String))) {
      const b = list.get(id as string);
      if (!b || b === r || b.section === "done") continue;
      const them = idOf(b);
      if (!shown.has(them) || !shown.has(me)) continue;
      after.set(me, [...(after.get(me) ?? []), them]);
      then.set(them, [...(then.get(them) ?? []), me]);
    }
  }
  return tasks.map((t) => {
    const a = after.get(t.id) ?? [];
    const n = then.get(t.id) ?? [];
    return a.length || n.length ? { ...t, deps: { after: a, then: n } } : t;
  });
}
