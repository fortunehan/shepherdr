# Local gate (fork)

The web app lets a browser page in only with a Tailscale login. On a Mac where Tailscale can't be installed, the local
gate lets that Mac's own browser use the web app instead (ADR 0002). It is a separate program: nothing in the service's
own sign-in changes, and neither does the Herdr window's Open Shepherdr button.

## Start it

```sh
bun ~/.local/share/shepherdr/service/local-gate.ts            # http://127.0.0.1:7790/
bun ~/.local/share/shepherdr/service/local-gate.ts --port 7795
```

From a checkout: `bun service/local-gate.ts`. It runs in the foreground until Ctrl+C or until its terminal closes.
Open `http://127.0.0.1:7790/` (or `http://localhost:7790/`) and keep it as a bookmark. It finds the running service
by itself (its port in the service's `service.json`, and its `token`; `SHEPHERDR_DATA` moves both, as for the service)
and adds the token to every request and socket it lets through. The token never shows on a command line or in the
browser.

When the service isn't running, or the gate can't tell who opened a connection, the page shows one sentence saying so.

## What it lets through

It listens on 127.0.0.1 only. A request must pass every check, else it is refused:

- **Connection owner**: the connection was opened by a process of the user running the gate, found as the service
  does it (`service/peer.ts`: netstat and ps on macOS, lsof when netstat gives no table; the kernel's socket table on
  Linux). No owner, more than one, root or another user: refused. Each connection is looked up once.
- **Host**: `127.0.0.1:<port>` or `localhost:<port>` (no DNS rebinding).
- **Cross-site**: `sec-fetch-site: cross-site` is refused, except a top-level navigation to a page and an artifact
  page's own files, as the service allows them (`service/auth.ts` `pageLink`, `pageFile`).
- **Origin**: writes, sockets, and the reads the service checks as writes (`/api/glance`, `/api/chat`) must come from
  the gate's own address (`http://` plus the Host it was reached on).
- **x-shepherdr**: writes need `x-shepherdr: 1`; sockets don't.

What passes goes to the service with Host rewritten, the token added, and Origin, Referer, `sec-fetch-*` and every
`tailscale-*` header removed. Before the token goes to the service's port, the service's health must answer with the
id its `service.json` names, so another program on that port never gets it.

No cookie and no access code: a cookie doesn't keep to a port, so it can't stop a page on another port of this Mac,
and this user's own programs can read the token file anyway.

## Known limits

- **MCP views that need an origin of their own** (`_meta.ui.domain`, embedded sites) fall back to the plain sandbox:
  they keep no state between openings, and a site they embed may refuse to show. Those origins are tailnet ports.
- **"Open as page" links to this machine** point at a tailnet address and fail here: open the page by hand.
- Phones and other machines still need Tailscale (or Ovis); the gate is for this Mac's own browser only.

## Keeping it in step

The gate repeats the service's browser rules. On every upstream sync, compare `service/local-gate.ts` with
`service/auth.ts` (`gate`, `pageLink`, `pageFile`) and with main.ts's call to `gate` (its socket paths and the reads
checked as writes). Its tests: `bun test service/local-gate.test.ts`.
