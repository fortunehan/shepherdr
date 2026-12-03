import { expect, test } from "bun:test";
import { enrich } from "./next.ts";

// SHEP2-13: the snapshot says who waits for whom, so the Tasks panel can draw the lines.
const spaces = [{ id: "sp1", folder: "/srv/app", machine: null }, { id: "vm/w", folder: "/srv/web", machine: "vm" }];
const row = (id: number, section: string, after?: number[], o: any = {}) =>
  ({ ref: `APP-${id}`, id, title: `Task ${id}`, folder: "/srv/app", machine: null, section, x: after ? { after } : {}, ...o });
const snapOf = (rows: any[]) => ({
  places: [{ id: "sp1", chat: "p:sp1", name: "app", machine: "mini" }],
  tasks: rows.map((r) => ({ id: r.machine ? `${r.machine}:${r.ref}` : r.ref, name: r.title, place: r.machine ? "vm/w" : "sp1", status: "queued", state: "queued", on: "mini", created: "", age: "" })),
  machines: [],
});
const run = (rows: any[]) => {
  const out: any = enrich(snapOf(rows) as any, { spaces, rows, archived: [], asked: () => null, reportOf: () => null, config: { plans: [], all: { agents: { Tasks: { agent: "claude" } } } } } as any);
  return (id: string) => out.tasks.find((t: any) => t.id === id)?.deps;
};

test("a chain of three: each task knows what it waits for and what waits for it", () => {
  const deps = run([row(1, "working"), row(2, "queued", [1]), row(3, "queued", [2])]);
  expect(deps("APP-1")).toEqual({ after: [], then: ["APP-2"] });
  expect(deps("APP-2")).toEqual({ after: ["APP-1"], then: ["APP-3"] });
  expect(deps("APP-3")).toEqual({ after: ["APP-2"], then: [] });
});

test("a task waiting on two names both; a task with no links has no deps", () => {
  const deps = run([row(1, "working"), row(2, "queued"), row(3, "queued", [1, 2, 1]), row(4, "queued")]);
  expect(deps("APP-3")).toEqual({ after: ["APP-1", "APP-2"], then: [] });
  expect(deps("APP-2")).toEqual({ after: [], then: ["APP-3"] });
  expect(deps("APP-4")).toBeUndefined();
});

test("once the first is done, its links go; the rest of the chain stays", () => {
  const deps = run([row(1, "done"), row(2, "queued", [1]), row(3, "queued", [2])]);
  expect(deps("APP-1")).toBeUndefined();
  expect(deps("APP-2")).toEqual({ after: [], then: ["APP-3"] });
});

test("a removed task holds nothing up, and a started one waits for nothing", () => {
  expect(run([row(2, "queued", [1]), row(3, "queued", [2])])("APP-2")).toEqual({ after: [], then: ["APP-3"] });
  const deps = run([row(1, "working"), row(2, "working", [1])]);
  expect(deps("APP-1")).toBeUndefined();
  expect(deps("APP-2")).toBeUndefined();
});

test("ids are matched within one list: another machine's APP-1 is not this machine's", () => {
  const deps = run([row(1, "working"), row(1, "working", undefined, { machine: "vm", folder: "/srv/web" }), row(2, "queued", [1], { machine: "vm", folder: "/srv/web" })]);
  expect(deps("vm:APP-2")).toEqual({ after: ["vm:APP-1"], then: [] });
  expect(deps("vm:APP-1")).toEqual({ after: [], then: ["vm:APP-2"] });
  expect(deps("APP-1")).toBeUndefined();
});
