// Local gate (fork, ADR 0002): this Mac's own browser uses the web app without Tailscale.
//   bun ~/.local/share/shepherdr/service/local-gate.ts [--port 7790]
// It runs in the foreground on 127.0.0.1 only, reads the service's token itself and adds it to every request and socket
// it lets through. The service lets a browser page in only with a Tailscale login, so the checks that login and the
// service's gate give a page are made here instead (service/auth.ts gate, main.ts):
// - the connection was opened by a process of this user (peer.ts, looked up once per connection);
// - Host is 127.0.0.1:<port> or localhost:<port> (no DNS rebinding);
// - no cross-site request, except a top-level navigation to a page and an artifact page's own files (auth.ts);
// - writes, sockets and the reads the service checks as writes (the glance and chat feeds): the gate's own origin;
// - writes: x-shepherdr: 1 (sockets don't need it).
// Then Host is rewritten and Origin, Referer, sec-fetch-* and tailscale-* are dropped. No cookie and no code: a cookie
// doesn't keep to a port, and this user's other programs can read the token anyway.
// Keep in step with service/auth.ts and main.ts's gate call on every upstream sync.
import http from "node:http";
import net from "node:net";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { pageFile, pageLink } from "./auth.ts";
import { lsofPeer, lsofProblem, peerProblem, peerUid } from "./peer.ts";
import { spawnSync } from "./spawn.ts";

export const DEFAULT_PORT = 7790;
const READS = new Set(["GET", "HEAD"]);
// main.ts checks these reads as writes (gate's asWrite)
const AS_WRITE = new Set(["/api/glance", "/api/chat"]);
// hop-by-hop, or set here
const DROP = new Set(["host", "origin", "referer", "authorization", "proxy-authorization", "connection", "keep-alive",
  "proxy-connection", "transfer-encoding", "te", "trailer", "upgrade"]);

export type Refusal = { status: number; why: string };
export type Owner = { ok: true } | { ok: false; why: string };
/** Who opened the connection from 127.0.0.1:<callerPort> to the gate's 127.0.0.1:<gatePort>. */
export type OwnerCheck = (callerPort: number, gatePort: number) => Owner;
export type Target = { ok: true; port: number; token: string } | { ok: false; status: number; why: string };

/** The header checks for one request, before the connection's owner; null: it may go on. */
export function check(method: string, path: string, headers: Headers, port: number, socket: boolean): Refusal | null {
  const host = (headers.get("host") ?? "").toLowerCase();
  if (host !== `127.0.0.1:${port}` && host !== `localhost:${port}`) return { status: 421, why: "wrong host" };
  if (!path.startsWith("/")) return { status: 400, why: "bad request" };
  if (method === "OPTIONS") return { status: 403, why: "no cross-site requests" };
  const req = { method, url: `http://${host}${path}`, headers } as unknown as Request;
  if (headers.get("sec-fetch-site") === "cross-site" && !pageLink(req, socket) && !pageFile(req, socket)) return { status: 403, why: "cross-site" };
  const p = new URL(req.url).pathname.replace(/^\/shepherdr(?=\/)/, "");
  if (socket || !READS.has(method) || AS_WRITE.has(p)) {
    if (headers.get("origin") !== `http://${host}`) return { status: 403, why: "wrong origin" };
    if (!socket && headers.get("x-shepherdr") !== "1") return { status: 403, why: "missing x-shepherdr" };
  }
  return null;
}

const run = (argv: string[]) => {
  try { return spawnSync(argv, { stdin: "ignore", stdout: "pipe", stderr: "ignore" }).stdout.toString(); } catch { return ""; }
};

/** This user's own process, by the same lookup as the service's (peer.ts): root and other users are refused, and so
 *  is a connection whose owner can't be told. */
export const ownerOf: OwnerCheck = (callerPort, gatePort) => {
  const me = process.getuid?.() ?? -1;
  if (process.platform !== "darwin" && process.platform !== "linux") return { ok: false, why: `can't tell who opened this connection on ${process.platform}` };
  const uid = peerUid(callerPort, gatePort);
  if (uid !== null) return uid === me ? { ok: true } : { ok: false, why: "another user on this machine opened this connection" };
  if (process.platform === "darwin" && peerProblem) {
    const r = lsofPeer(callerPort, gatePort, run, me, process.pid, []);
    if (r === "owner") return { ok: true };
    return { ok: false, why: `can't tell who opened this connection: ${peerProblem}${lsofProblem ? `; ${lsofProblem}` : r === "system" ? "; another account holds it" : ""}` };
  }
  return { ok: false, why: "can't tell who opened this connection (no single owner found)" };
};

/** The running service (service.json, written by main.ts while it runs) and its token. Its health must give the id
 *  service.json names before the token goes to that port: another program there gets nothing. */
export function makeTarget(data: string) {
  let known = "";
  return async (): Promise<Target> => {
    let svc: { port?: number; id?: string };
    try { svc = JSON.parse(readFileSync(join(data, "service.json"), "utf8")); }
    catch { return { ok: false, status: 503, why: `Shepherdr's service isn't running on this Mac (no ${join(data, "service.json")}). Start it, then reload this page.` }; }
    const port = Number(svc.port);
    if (!Number.isInteger(port) || port <= 0 || !svc.id) return { ok: false, status: 503, why: "Shepherdr's service.json names no port: restart the service." };
    let token = "";
    try { token = readFileSync(join(data, "token"), "utf8").trim(); } catch {}
    if (!token) return { ok: false, status: 503, why: `Can't read Shepherdr's token (${join(data, "token")}).` };
    if (known !== `${port}:${svc.id}`) {
      let id: unknown = null;
      try {
        const r = await fetch(`http://127.0.0.1:${port}/api/health`, { signal: AbortSignal.timeout(3000) });
        id = ((await r.json()) as { id?: unknown }).id;
      } catch {
        return { ok: false, status: 503, why: `Shepherdr's service isn't running on this Mac (nothing answers on 127.0.0.1:${port}). Start it, then reload this page.` };
      }
      if (id !== svc.id) return { ok: false, status: 502, why: `Something other than Shepherdr's service answers on 127.0.0.1:${port}, so the token isn't sent there.` };
      known = `${port}:${svc.id}`;
    }
    return { ok: true, port, token };
  };
}

/** The request's headers for the service: Host rewritten, the token added, the browser's own and Tailscale's dropped. */
export function forwardHeaders(raw: string[], servicePort: number, token: string, socket = false): [string, string][] {
  const out: [string, string][] = [["Host", `127.0.0.1:${servicePort}`], ["Authorization", `Bearer ${token}`]];
  if (socket) out.push(["Upgrade", "websocket"], ["Connection", "Upgrade"]);
  for (let i = 0; i + 1 < raw.length; i += 2) {
    const name = raw[i]!.toLowerCase();
    if (DROP.has(name) || name.startsWith("sec-fetch-") || name.startsWith("tailscale-")) continue;
    out.push([raw[i]!, raw[i + 1]!]);
  }
  return out;
}

// pairs as an object for node's http (a repeated header as a list, as node gives set-cookie)
const asObject = (pairs: [string, string][]) => {
  const o: Record<string, string | string[]> = {};
  for (const [k, v] of pairs) {
    const n = k.toLowerCase(), had = o[n];
    o[n] = had === undefined ? v : Array.isArray(had) ? [...had, v] : [had, v];
  }
  return o;
};

const toHeaders = (raw: string[]) => {
  const h = new Headers();
  for (let i = 0; i + 1 < raw.length; i += 2) { try { h.append(raw[i]!, raw[i + 1]!); } catch {} }
  return h;
};

const words = (why: string) => `Shepherdr's local gate: ${why}\n`;

export type GateOpts = { port?: number; data: string; owner?: OwnerCheck; target?: () => Promise<Target>; log?: (line: string) => void };

export function createGate(o: GateOpts) {
  const owner = o.owner ?? ownerOf;
  const target = o.target ?? makeTarget(o.data);
  const log = o.log ?? ((l: string) => console.error(l));
  const seen = new WeakMap<net.Socket, Owner>();
  const server = http.createServer();
  const port = () => (server.address() as net.AddressInfo).port;

  // the header checks, then the connection's owner (looked up once per connection), then the service
  async function admit(req: http.IncomingMessage, socket: boolean): Promise<Refusal | (Target & { ok: true; path: string })> {
    const headers = toHeaders(req.rawHeaders);
    const bad = check(req.method ?? "GET", req.url ?? "", headers, port(), socket);
    if (bad) return bad;
    let who = seen.get(req.socket);
    if (!who) {
      who = req.socket.remotePort ? owner(req.socket.remotePort, port()) : { ok: false, why: "can't tell who opened this connection" };
      seen.set(req.socket, who);
      if (!who.ok) log(`refused a connection: ${who.why}`);
    }
    if (!who.ok) return { status: 403, why: who.why };
    const t = await target();
    if (!t.ok) return { status: t.status, why: t.why };
    const u = new URL(req.url ?? "/", "http://gate");
    return { ...t, path: u.pathname + u.search };
  }

  server.on("request", async (req, res) => {
    const a = await admit(req, false);
    if (!("ok" in a)) {
      res.writeHead(a.status, { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" });
      res.end(words(a.why));
      req.resume();
      return;
    }
    const up = http.request({ host: "127.0.0.1", port: a.port, method: req.method, path: a.path, headers: asObject(forwardHeaders(req.rawHeaders, a.port, a.token)) }, (r) => {
      const back: [string, string][] = [];
      for (let i = 0; i + 1 < r.rawHeaders.length; i += 2) {
        const n = r.rawHeaders[i]!.toLowerCase();
        if (n !== "connection" && n !== "keep-alive" && n !== "transfer-encoding") back.push([r.rawHeaders[i]!, r.rawHeaders[i + 1]!]);
      }
      res.writeHead(r.statusCode ?? 502, asObject(back));
      r.pipe(res);
    });
    up.on("error", (e) => {
      if (res.headersSent) { res.destroy(); return; }
      res.writeHead(503, { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" });
      res.end(words(`Shepherdr's service didn't answer on 127.0.0.1:${a.port} (${(e as Error).message}). Is it running?`));
    });
    res.on("close", () => up.destroy());
    req.pipe(up);
  });

  server.on("upgrade", async (req: http.IncomingMessage, sock: net.Socket, head: Buffer) => {
    sock.on("error", () => {});
    const refuse = (status: number, why: string) => {
      const body = words(why);
      sock.end(`HTTP/1.1 ${status} ${http.STATUS_CODES[status] ?? ""}\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Length: ${Buffer.byteLength(body)}\r\nConnection: close\r\n\r\n${body}`);
    };
    if ((req.headers.upgrade ?? "").toLowerCase() !== "websocket") return refuse(400, "only WebSocket upgrades");
    const a = await admit(req, true);
    if (!("ok" in a)) return refuse(a.status, a.why);
    const up = net.connect(a.port, "127.0.0.1");
    up.on("connect", () => {
      const lines = forwardHeaders(req.rawHeaders, a.port, a.token, true).map(([k, v]) => `${k}: ${v}`);
      up.write(`GET ${a.path} HTTP/1.1\r\n${lines.join("\r\n")}\r\n\r\n`);
      if (head.length) up.write(head);
      up.pipe(sock);
      sock.pipe(up);
    });
    up.on("error", (e) => { if (up.bytesRead === 0 && !sock.destroyed) refuse(503, `Shepherdr's service didn't answer on 127.0.0.1:${a.port} (${e.message}).`); else sock.destroy(); });
    sock.on("close", () => up.destroy());
    up.on("close", () => sock.destroy());
  });

  return {
    server,
    port,
    listen: (at = o.port ?? DEFAULT_PORT) => new Promise<number>((ok, fail) => {
      server.once("error", fail);
      server.listen(at, "127.0.0.1", () => { server.off("error", fail); ok(port()); });
    }),
    close: () => new Promise<void>((ok) => { server.close(() => ok()); server.closeAllConnections?.(); }),
  };
}

function usage(): never {
  console.log(`usage: bun service/local-gate.ts [--port N]
  This Mac's browser uses Shepherdr's web app through http://127.0.0.1:<port>/ (default ${DEFAULT_PORT}), without
  Tailscale. It runs until you press Ctrl+C or close the terminal.`);
  process.exit(0);
}

async function main(argv: string[]) {
  let port = DEFAULT_PORT;
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i]!;
    if (a === "-h" || a === "--help") usage();
    const v = a === "--port" ? argv[++i] : a.startsWith("--port=") ? a.slice(7) : null;
    if (v === null) { console.error(`local gate: unknown argument ${a} (--help)`); process.exit(2); }
    port = Number(v);
    if (!Number.isInteger(port) || port < 1 || port > 65535) { console.error(`local gate: ${v} isn't a port`); process.exit(2); }
  }
  const { DATA } = await import("./paths.ts");
  const gate = createGate({ port, data: DATA, log: (l) => console.error(`local gate: ${l}`) });
  try { await gate.listen(port); }
  catch (e) {
    const busy = (e as { code?: string }).code === "EADDRINUSE";
    console.error(`local gate: ${busy ? `127.0.0.1:${port} is already in use: pick another port with --port N` : (e as Error).message}`);
    process.exit(1);
  }
  const t = await makeTarget(DATA)();
  console.log(`Shepherdr's local gate: http://127.0.0.1:${port}/ (Ctrl+C or closing this terminal stops it)`);
  console.log(t.ok ? `  -> Shepherdr's service on 127.0.0.1:${t.port}` : `  ${t.why}`);
}

if (import.meta.main) await main(process.argv.slice(2));
