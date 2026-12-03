import { expect, test } from "bun:test";
import { runInNewContext } from "node:vm";
import { LINKS_JS, withLinks } from "./artifact-links.ts";
import { MARKS_JS } from "./fork-markup.ts";

// Fork: many numbered marks on an artifact page. The served page runs MARKS_JS before the link catcher; while Mark up is
// on, it reports taps, pictures and selected words, and draws the numbered pins the app sends.

type El = { tagName: string; nodeType: 1; id: string; parentElement: El | null; previousElementSibling: El | null; style: any;
  rect: { left: number; top: number; width: number; height: number }; innerText?: string; alt?: string; src?: string; currentSrc?: string;
  naturalWidth?: number; naturalHeight?: number; textContent?: string; attrs: Record<string, string>;
  getBoundingClientRect(): any; setAttribute(k: string, v: string): void; remove(): void };

/** a fake page, scrolled down by 300 px: html > body > [h2, p, img]; the combined page script run on it */
function page() {
  const added: El[] = [];
  const el = (tagName: string, parent: El | null, prev: El | null, rect = { left: 0, top: 0, width: 0, height: 0 }, more: Partial<El> = {}): El => {
    const x: El = { tagName, nodeType: 1, id: "", parentElement: parent, previousElementSibling: prev, style: {}, rect, attrs: {},
      getBoundingClientRect: () => x.rect, setAttribute(k, v) { x.attrs[k] = v; }, remove() { added.splice(added.indexOf(x), 1); }, ...more };
    return x;
  };
  const html = el("HTML", null, null);
  const head = el("HEAD", html, null);
  const body = el("BODY", html, head);
  const h2 = el("H2", body, null, { left: 20, top: -200, width: 360, height: 40 }, { innerText: "Quarterly revenue grew   four percent" });
  const p = el("P", body, h2, { left: 20, top: 100, width: 360, height: 60 }, { innerText: "You will receive the report on Monday." });
  const img = el("IMG", body, p, { left: 40, top: 200, width: 320, height: 240 }, { alt: "Revenue by month", src: "https://x.test/a/v/1/page/img/chart%20one.png?x=1", naturalWidth: 640, naturalHeight: 480 });
  const byPath: Record<string, El> = { "body:nth-child(2)>h2:nth-child(1)": h2, "body:nth-child(2)>p:nth-child(2)": p, "body:nth-child(2)>img:nth-child(3)": img };
  const listeners: Record<string, ((e: any) => void)[]> = {};
  const docListeners: Record<string, ((e: any) => void)[]> = {};
  let selection: any = { isCollapsed: true, rangeCount: 0, toString: () => "", removeAllRanges() { selection = { isCollapsed: true, rangeCount: 0, toString: () => "" }; } };
  const timers = new Map<number, () => void>();
  let tid = 0;
  const flushTimers = () => { const fs = [...timers.values()]; timers.clear(); fs.forEach((f) => f()); };
  const said: any[] = [];
  const doc: any = {
    baseURI: "https://x.test/shepherdr/api/artifacts/a-1/v/1/k/abc/page/index.html",
    documentElement: Object.assign(html, { scrollWidth: 400, scrollHeight: 2000, appendChild: (x: El) => added.push(x) }),
    createElement: (t: string) => el(t.toUpperCase(), null, null),
    querySelector: (s: string) => byPath[s] ?? null,
    addEventListener: (n: string, f: any) => (docListeners[n] ??= []).push(f),
  };
  const win: any = { location: new URL(doc.baseURI), URL, document: doc, scrollX: 0, scrollY: 300,
    addEventListener: (n: string, f: any) => (listeners[n] ??= []).push(f),
    getSelection: () => selection, setTimeout: (f: () => void) => { timers.set(++tid, f); return tid; }, clearTimeout: (id: number) => timers.delete(id) };
  win.parent = { postMessage: (m: any) => said.push(JSON.parse(JSON.stringify(m))) };
  win.window = win;
  runInNewContext(LINKS_JS, win);
  const fire = (n: string, e: any) => { for (const f of listeners[n] ?? []) { f(e); if (e.stopped) break; } };
  const tell = (data: any, source: any = win.parent) => fire("message", { source, data });
  const tap = (target: El, pageX: number, pageY: number, detail = 1, flush = true) => {
    const e: any = { target, pageX, pageY, detail, clientX: pageX - win.scrollX, clientY: pageY - win.scrollY, defaultPrevented: false, stopped: false,
      preventDefault() { this.defaultPrevented = true; }, stopImmediatePropagation() { this.stopped = true; } };
    said.length = 0;
    fire("click", e);
    if (flush) flushTimers();
    return { stopped: e.defaultPrevented && e.stopped, said: [...said] };
  };
  const select = (s: any) => {
    selection = s;
    said.length = 0;
    for (const f of docListeners.selectionchange ?? []) f({});
    flushTimers();
    return [...said];
  };
  return { said, tell, tap, select, added, h2, p, img, body };
}

test("the page script runs before the link catcher in every served page", () => {
  expect(LINKS_JS.startsWith(MARKS_JS)).toBe(true);
  expect(withLinks("<head></head>")).toContain(`<script>${MARKS_JS}(function(){`);
});

test("off, taps are the page's; on, it asks for the pins and reports many taps, each with where it is", () => {
  const c = page();
  expect(c.tap(c.p, 100, 420)).toEqual({ stopped: false, said: [] });
  // only the frame's parent turns it on
  c.tell({ shepherdr: "markup", on: true }, {});
  expect(c.tap(c.p, 100, 420).said).toEqual([]);
  c.said.length = 0;
  c.tell({ shepherdr: "markup", on: true });
  expect(c.said).toContainEqual({ shepherdr: "marks?" });
  const one = c.tap(c.p, 200, 430);
  // stopped before the link catcher: one mark, and no single "spot"
  expect(one.stopped).toBe(true);
  expect(one.said).toEqual([{ shepherdr: "mark", kind: "point", x: 0.5, y: 0.215, px: 200, py: 430, W: 400, H: 2000,
    path: "body:nth-child(2)>p:nth-child(2)", rx: 0.5, ry: 0.5, tag: "p", text: "You will receive the report on Monday." }]);
  const two = c.tap(c.h2, 40, 110).said[0];
  expect([two.kind, two.tag, two.text, two.path]).toEqual(["point", "h2", "Quarterly revenue grew four percent", "body:nth-child(2)>h2:nth-child(1)"]);
});

test("a tap on a picture names the picture, its size and where in it", () => {
  const c = page();
  c.tell({ shepherdr: "markup", on: true });
  const m = c.tap(c.img, 120, 560).said[0];
  expect(m).toMatchObject({ shepherdr: "mark", kind: "picture", src: "chart one.png", alt: "Revenue by month", iw: 640, ih: 480, fx: 0.25, fy: 0.25, tag: "img" });
});

test("selected words are reported with what comes before and after; cleared, it says so; a tap on them adds no point", () => {
  const c = page();
  c.tell({ shepherdr: "markup", on: true });
  const text = { nodeType: 3, textContent: "You will receive the report on Monday.", parentElement: c.p };
  const range = { startContainer: text, endContainer: text, startOffset: 9, endOffset: 20,
    getClientRects: () => [{ left: 60, top: 110, width: 80, height: 20 }], getBoundingClientRect: () => ({ left: 60, top: 110 }) };
  const sel = { isCollapsed: false, rangeCount: 1, toString: () => "receive the", getRangeAt: () => range, removeAllRanges() {} };
  const said = c.select(sel);
  expect(said).toHaveLength(1);
  expect(said[0]).toMatchObject({ shepherdr: "sel", kind: "quote", quote: "receive the", before: "You will", after: "report on Monday.", tag: "p", px: 60, py: 420 });
  // the click that ends a drag over words is no point
  expect(c.tap(c.p, 60, 410).said).toEqual([]);
  expect(c.select({ isCollapsed: true, rangeCount: 0, toString: () => "" })).toEqual([{ shepherdr: "sel" }]);
  // a double click picks a word: its first click is no point
  c.tap(c.p, 60, 410, 1, false);
  expect(c.tap(c.p, 60, 410, 2).said).toEqual([]);
  expect(c.said).toEqual([]);
});

test("it draws every numbered pin the app sends on its element, again when the page reflows, and none once off", () => {
  const c = page();
  c.tell({ shepherdr: "markup", on: true });
  c.tell({ shepherdr: "marks", list: [
    { n: 1, x: 0.5, y: 0.215, path: "body:nth-child(2)>p:nth-child(2)", rx: 0.5, ry: 0.5 },
    { n: 2, x: 0.1, y: 0.05, path: "body:nth-child(2)>h2:nth-child(1)", rx: 0, ry: 0 },
    { n: 3, x: 0.25, y: 0.9, path: "gone>p", rx: 0, ry: 0 },
  ] });
  const pins = () => c.added.filter((x) => x.attrs["data-shepherdr-pin"]).map((x) => [x.textContent, x.style.left, x.style.top]);
  // on the p (scrolled 300 px: its top is 100 px down the view), the h2, and the third at its page fractions
  expect(pins()).toEqual([["1", "200px", "430px"], ["2", "20px", "100px"], ["3", "100px", "1800px"]]);
  // the p moves (a wider window): its pin follows it
  c.p.rect = { left: 20, top: 140, width: 560, height: 40 };
  c.tell({ shepherdr: "marks", list: [{ n: 1, x: 0.5, y: 0.215, path: "body:nth-child(2)>p:nth-child(2)", rx: 0.5, ry: 0.5 }] });
  expect(pins()).toEqual([["1", "300px", "460px"]]);
  c.tell({ shepherdr: "markup", on: false });
  expect(pins()).toEqual([]);
  expect(c.tap(c.p, 100, 420)).toEqual({ stopped: false, said: [] });
});
