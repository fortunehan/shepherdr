import { afterAll, beforeAll, beforeEach, describe, expect, test } from "bun:test";
import net from "node:net";
import { mkdtempSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createGate, makeTarget, ownerOf, type Owner } from "./local-gate.ts";

type Seen = { method: string; path: string; headers: Record<string, string>; body: string };
const seen: Seen[] = [];
const sockets: Record<string, string>[] = [];
const service = Bun.serve<{ headers: Record<string, string> }, never>({
  hostname: "127.0.0.1",
  port: 0,
  async fetch(req, srv) {
    const url = new URL(req.url);
    const headers = Object.fromEntries(req.headers);
    if (url.pathname === "/api/ws") return srv.upgrade(req, { data: { headers } }) ? undefined : new Response("no", { status: 400 });
    seen.push({ method: req.method, path: url.pathname + url.search, headers, body: await req.text() });
    return new Response(`served ${url.pathname}`, { headers: { "set-cookie": "a=1", "x-from": "service" } });
  },
  websocket: {
    open(ws) { sockets.push(ws.data.headers); },
    message(ws, m) { ws.send(`echo:${m}`); },
  },
});

let owners = 0;
let ownerSays: Owner = { ok: true };
const gate = createGate({
  data: "/nonexistent",
  owner: () => { owners++; return ownerSays; },
  target: async () => ({ ok: true, port: service.port!, token: "the-token" }),
  log: () => {},
});
let port = 0;
beforeAll(async () => { port = await gate.listen(0); });
afterAll(async () => { await gate.close(); service.stop(true); });
beforeEach(() => { seen.length = 0; sockets.length = 0; owners = 0; ownerSays = { ok: true }; });

type Res = { status: number; headers: Record<string, string>; body: string };
/** One connection to the gate, sending requests as raw text (any Host, Origin or sec-fetch header). */
class Conn {
  private sock: net.Socket;
  private buf = "";
  private wake: (() => void) | null = null;
  constructor(p: number) {
    this.sock = net.connect(p, "127.0.0.1");
    this.sock.setEncoding("utf8");
    this.sock.on("data", (d: string) => { this.buf += d; this.wake?.(); });
    this.sock.on("close", () => this.wake?.());
  }
  async send(method: string, path: string, headers: Record<string, string> = {}, body = ""): Promise<Res> {
    const h = { host: `127.0.0.1:${port}`, ...headers, ...(body ? { "content-length": String(Buffer.byteLength(body)) } : {}) };
    this.sock.write(`${method} ${path} HTTP/1.1\r\n${Object.entries(h).map(([k, v]) => `${k}: ${v}`).join("\r\n")}\r\n\r\n${body}`);
    for (;;) {
      const end = this.buf.indexOf("\r\n\r\n");
      if (end >= 0) {
        const [line, ...rest] = this.buf.slice(0, end).split("\r\n");
        const hs = Object.fromEntries(rest.map((l) => [l.slice(0, l.indexOf(":")).toLowerCase(), l.slice(l.indexOf(":") + 1).trim()]));
        const status = Number(line!.split(" ")[1]);
        const len = hs["content-length"] !== undefined ? Number(hs["content-length"]) : null;
        if (status === 101) { this.buf = this.buf.slice(end + 4); return { status, headers: hs, body: "" }; }
        if (len !== null && Buffer.byteLength(this.buf.slice(end + 4)) >= len) {
          const b = this.buf.slice(end + 4, end + 4 + len);
          this.buf = this.buf.slice(end + 4 + len);
          return { status, headers: hs, body: b };
        }
        if (len === null && hs["transfer-encoding"] === "chunked") {
          const m = this.buf.slice(end + 4).match(/^([\s\S]*?)0\r\n\r\n/);
          if (m) {
            const b = m[1]!.replace(/(?:^|\r\n)[0-9a-f]+\r\n/gi, "").replace(/\r\n$/, "");
            this.buf = this.buf.slice(end + 4 + m[0].length);
            return { status, headers: hs, body: b };
          }
        }
      }
      if (this.sock.destroyed) throw new Error(`closed: ${this.buf}`);
      await new Promise<void>((ok) => { this.wake = ok; setTimeout(ok, 2000); });
    }
  }
  close() { this.sock.destroy(); }
}
const once = async (method: string, path: string, headers: Record<string, string> = {}, body = "") => {
  const c = new Conn(port);
  try { return await c.send(method, path, headers, body); } finally { c.close(); }
};
const own = () => ({ origin: `http://127.0.0.1:${port}` });
const ws = (headers: Record<string, string>) => once("GET", "/api/ws", { upgrade: "websocket", connection: "Upgrade",
  "sec-websocket-version": "13", "sec-websocket-key": "dGhlIHNhbXBsZSBub25jZQ==", ...headers });

describe("refused", () => {
  test("a cross-site read", async () => {
    const r = await once("GET", "/api/state", { "sec-fetch-site": "cross-site", "sec-fetch-mode": "cors", "sec-fetch-dest": "empty" });
    expect(r.status).toBe(403);
    expect(r.body).toContain("cross-site");
    expect(seen).toHaveLength(0);
  });
  test("a cross-site write, even with the right origin and header", async () => {
    const r = await once("POST", "/api/action", { ...own(), "x-shepherdr": "1", "sec-fetch-site": "cross-site" }, "{}");
    expect(r.status).toBe(403);
    expect(seen).toHaveLength(0);
  });
  test("a cross-site navigation into the API", async () => {
    const r = await once("GET", "/api/state", { "sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate", "sec-fetch-dest": "document" });
    expect(r.status).toBe(403);
  });
  test("a cross-site page in a frame", async () => {
    const r = await once("GET", "/", { "sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate", "sec-fetch-dest": "iframe" });
    expect(r.status).toBe(403);
  });
  test("another host name (DNS rebinding)", async () => {
    const r = await once("GET", "/api/state", { host: `evil.example:${port}` });
    expect(r.status).toBe(421);
    expect(seen).toHaveLength(0);
  });
  test("the right host on another port", async () => {
    expect((await once("GET", "/", { host: "127.0.0.1:1" })).status).toBe(421);
  });
  test("a write from another origin", async () => {
    for (const origin of ["https://evil.example", `http://127.0.0.1:${port + 1}`, `http://localhost:${port}`, "null"]) {
      const r = await once("POST", "/api/action", { origin, "x-shepherdr": "1", "sec-fetch-site": "same-site" }, "{}");
      expect(r.status).toBe(403);
      expect(r.body).toContain("wrong origin");
    }
    expect(seen).toHaveLength(0);
  });
  test("a write with no origin (curl, a plain form with no-referrer)", async () => {
    expect((await once("POST", "/api/action", { "x-shepherdr": "1" }, "{}")).status).toBe(403);
  });
  test("a write without x-shepherdr", async () => {
    const r = await once("POST", "/api/action", own(), "{}");
    expect(r.status).toBe(403);
    expect(r.body).toContain("x-shepherdr");
    expect(seen).toHaveLength(0);
  });
  test("the glance and chat feeds are checked as writes", async () => {
    for (const p of ["/api/glance?native=1", "/api/chat?key=x", "/shepherdr/api/glance"]) {
      expect((await once("GET", p)).status).toBe(403);
      expect((await once("GET", p, own())).status).toBe(403);
      expect((await once("GET", p, { ...own(), "x-shepherdr": "1" })).status).toBe(200);
    }
  });
  test("OPTIONS (a CORS preflight)", async () => {
    expect((await once("OPTIONS", "/api/action", own())).status).toBe(403);
  });
  test("a socket from another origin, or none", async () => {
    expect((await ws({ origin: "https://evil.example" })).status).toBe(403);
    expect((await ws({})).status).toBe(403);
    expect((await ws({ ...own(), "sec-fetch-site": "cross-site" })).status).toBe(403);
    expect(sockets).toHaveLength(0);
  });
  test("a connection another user opened", async () => {
    ownerSays = { ok: false, why: "another user on this machine opened this connection" };
    const r = await once("GET", "/api/state");
    expect(r.status).toBe(403);
    expect(r.body).toContain("another user");
    expect((await ws(own())).status).toBe(403);
    expect(seen).toHaveLength(0);
    expect(sockets).toHaveLength(0);
  });
  test("a connection whose owner can't be told says why", async () => {
    ownerSays = { ok: false, why: "can't tell who opened this connection: netstat gave no socket table here" };
    const r = await once("GET", "/");
    expect(r.status).toBe(403);
    expect(r.body).toContain("can't tell who opened this connection");
  });
});

describe("let through", () => {
  test("a read, with the token and none of the browser's or Tailscale's headers", async () => {
    const r = await once("GET", "/api/state?x=1", { "sec-fetch-site": "same-origin", referer: `http://127.0.0.1:${port}/`, ...own(),
      "tailscale-user-login": "me@example.com", "Tailscale-User-Name": "Me", authorization: "Bearer forged", cookie: "c=1" });
    expect(r.status).toBe(200);
    expect(r.body).toBe("served /api/state");
    expect(r.headers["x-from"]).toBe("service");
    const h = seen[0]!.headers;
    expect(seen[0]!.path).toBe("/api/state?x=1");
    expect(h.authorization).toBe("Bearer the-token");
    expect(h.host).toBe(`127.0.0.1:${service.port}`);
    for (const k of Object.keys(h)) expect(k.startsWith("tailscale-") || k.startsWith("sec-fetch-") || k === "origin" || k === "referer").toBe(false);
    expect(h.cookie).toBe("c=1");
  });
  test("localhost works as the host, its origin with it", async () => {
    const host = `localhost:${port}`;
    expect((await once("GET", "/", { host })).status).toBe(200);
    expect((await once("POST", "/api/action", { host, origin: `http://${host}`, "x-shepherdr": "1" }, "{}")).status).toBe(200);
  });
  test("a write from the gate's own page, its body passed on", async () => {
    const r = await once("POST", "/api/action", { ...own(), "x-shepherdr": "1", "sec-fetch-site": "same-origin", "content-type": "application/json" }, '{"type":"send"}');
    expect(r.status).toBe(200);
    expect(seen[0]).toMatchObject({ method: "POST", path: "/api/action", body: '{"type":"send"}' });
    expect(seen[0]!.headers.authorization).toBe("Bearer the-token");
    expect(seen[0]!.headers["x-shepherdr"]).toBe("1");
    expect(seen[0]!.headers.origin).toBeUndefined();
  });
  test("a link from another site opens the page", async () => {
    const r = await once("GET", "/", { "sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate", "sec-fetch-dest": "document" });
    expect(r.status).toBe(200);
  });
  test("an artifact page's own files, which the browser marks cross-site", async () => {
    const p = "/api/artifacts/art-1/v/2/k/abcdefghijklmnop1234/page/style.css";
    const r = await once("GET", p, { "sec-fetch-site": "cross-site", "sec-fetch-mode": "no-cors", "sec-fetch-dest": "style", origin: "null" });
    expect(r.status).toBe(200);
    expect(seen[0]!.path).toBe(p);
    expect(seen[0]!.headers.authorization).toBe("Bearer the-token");
    // not a write there
    expect((await once("POST", p, { "sec-fetch-site": "cross-site", origin: "null", "x-shepherdr": "1" }, "x")).status).toBe(403);
  });
  test("a socket from the gate's own page, with the token, both ways", async () => {
    const sock = new WebSocket(`ws://127.0.0.1:${port}/api/ws?x=1`, { headers: own() } as never);
    const got = await new Promise<string>((ok, fail) => {
      sock.onopen = () => sock.send("hi");
      sock.onmessage = (e) => ok(String(e.data));
      sock.onerror = () => fail(new Error("socket failed"));
      setTimeout(() => fail(new Error("timeout")), 3000);
    });
    sock.close();
    expect(got).toBe("echo:hi");
    expect(sockets[0]!.authorization).toBe("Bearer the-token");
    expect(sockets[0]!.host).toBe(`127.0.0.1:${service.port}`);
    expect(sockets[0]!.origin).toBeUndefined();
  });
  test("a connection's owner is looked up once, however many requests it carries", async () => {
    const c = new Conn(port);
    for (let i = 0; i < 3; i++) expect((await c.send("GET", `/a${i}`)).status).toBe(200);
    c.close();
    expect(owners).toBe(1);
    await once("GET", "/b");
    expect(owners).toBe(2);
  });
});

describe("the service", () => {
  const dir = mkdtempSync(join(tmpdir(), "local-gate-"));
  afterAll(() => rmSync(dir, { recursive: true, force: true }));
  const health = Bun.serve({ hostname: "127.0.0.1", port: 0, fetch: () => Response.json({ ok: true, id: "svc-id" }) });
  afterAll(() => health.stop(true));

  test("not running: a plain sentence", async () => {
    const t = await makeTarget(dir)();
    expect(t).toMatchObject({ ok: false, status: 503 });
    expect((t as { why: string }).why).toContain("isn't running");
  });
  test("its port, once health gives service.json's id", async () => {
    writeFileSync(join(dir, "token"), "tok\n");
    writeFileSync(join(dir, "service.json"), JSON.stringify({ port: health.port, id: "svc-id" }));
    expect(await makeTarget(dir)()).toEqual({ ok: true, port: health.port!, token: "tok" });
  });
  test("another program on that port gets no token", async () => {
    writeFileSync(join(dir, "service.json"), JSON.stringify({ port: health.port, id: "another-id" }));
    expect(await makeTarget(dir)()).toMatchObject({ ok: false, status: 502 });
  });
  test("nothing answering on its port", async () => {
    const free = net.createServer().listen(0, "127.0.0.1");
    await new Promise((ok) => free.once("listening", ok));
    const p = (free.address() as net.AddressInfo).port;
    free.close();
    writeFileSync(join(dir, "service.json"), JSON.stringify({ port: p, id: "svc-id" }));
    const t = await makeTarget(dir)();
    expect(t).toMatchObject({ ok: false, status: 503 });
    expect((t as { why: string }).why).toContain(`nothing answers on 127.0.0.1:${p}`);
  });
  test("the gate says it to the page", async () => {
    const g = createGate({ data: dir, owner: () => ({ ok: true }), log: () => {} });
    const p = await g.listen(0);
    const r = await fetch(`http://127.0.0.1:${p}/`);
    expect(r.status).toBe(503);
    expect(await r.text()).toContain("Shepherdr's service isn't running on this Mac");
    await g.close();
  });
});

describe.if(process.platform === "darwin" || process.platform === "linux")("the real owner lookup", () => {
  test("this user's own connection", async () => {
    const g = createGate({ data: "/nonexistent", owner: ownerOf, target: async () => ({ ok: true, port: service.port!, token: "t" }), log: () => {} });
    const p = await g.listen(0);
    const r = await fetch(`http://127.0.0.1:${p}/mine`, { headers: { host: `127.0.0.1:${p}` } });
    expect(r.status).toBe(200);
    await g.close();
  });
});
