import { beforeEach, expect, mock, test } from 'bun:test'
import type { Chat, Message, Snapshot } from '@shared/types.ts'
import type { MenuRow } from '@client/kernel.ts'
import { snapshot } from '../../demo/data.ts'

// SHEP2-16: "Open in" rows in a task's and a space's menu, and "Show in Finder" for the paths a message names; each
// sends the fork-open action. Only spaces and tasks on the serving Mac get them.

mock.module('@plugins/chat/markdown.tsx', () => ({ Markdown: () => null, toHtml: (t: string) => t, linked: (t: string) => t, withLinks: (t: string) => [t] }))
const sent: Record<string, unknown>[] = []
const kernel = await import('@client/kernel.ts')
mock.module('@client/kernel.ts', () => ({ ...kernel, tryAct: async (a: Record<string, unknown>) => (sent.push(a), true) }))
const fork = (await import('../fork/client.tsx')).default
const { taskRows: upstreamTaskRows } = await import('../tasks/client.tsx')
const { pathsIn } = await import('./open.ts')
fork.setup(kernel.registry)

const snap: Snapshot = snapshot()
const SHOP = 'p:mac-mini:shop', GARDEN = 'p:vm:garden-app'
const rowsOf = <T,>(list: { rows?: (a: T, b: never) => any[] }[], a: T, b?: unknown) => list.flatMap((m) => m.rows?.(a, b as never) ?? [])
const msg = (text: string) => ({ id: 'm1', from: 'agent', text }) as unknown as Message
const chat = (key: string) => ({ key, messages: [] }) as unknown as Chat

beforeEach(() => {
  sent.length = 0
  Object.assign(kernel.getState(), { snap })
})

test('a local task\'s menu has Open in with VS Code, iTerm2 and Finder; each opens the task', () => {
  const t = snap.tasks.find((x) => x.id === 'SHOP-12')!
  const rows = upstreamTaskRows(t, 'row')!
  const open = rows.find((r) => r.label === 'Open in')!
  expect(open.sub!.map((r) => r.label)).toEqual(['VS Code', 'iTerm2', 'Finder'])
  for (const r of open.sub!) r.run!()
  expect(sent).toEqual([
    { type: 'fork-open', how: 'vscode', task: 'SHOP-12' },
    { type: 'fork-open', how: 'iterm', task: 'SHOP-12' },
    { type: 'fork-open', how: 'finder', task: 'SHOP-12' },
  ])
})

test('a local space\'s menu opens its folder; another machine\'s task and space get no Open in', () => {
  const place = (id: string) => snap.places.find((p) => p.id === id)!
  const rows = rowsOf(kernel.registry.spaceMenu, place(SHOP), true)
  rows.find((r) => r.label === 'Open in')!.sub![2].run()
  expect(sent).toEqual([{ type: 'fork-open', how: 'finder', place: SHOP }])
  expect(rowsOf(kernel.registry.spaceMenu, place(GARDEN), true).some((r) => r.label === 'Open in')).toBe(false)
  const garden = snap.tasks.find((t) => t.place === GARDEN)!
  expect(upstreamTaskRows(garden, 'row')!.some((r) => r.label === 'Open in')).toBe(false)
})

test('a message naming one path: Show in Finder reveals it, with its space', () => {
  const rows = rowsOf(kernel.registry.messageMenu, msg('The proof is at `/Users/sam/dev/shop/proof/index.html`.'), chat(`p:${SHOP}`))
  const row = rows.find((r) => r.label === 'Show in Finder')!
  expect(row.value).toBe('proof/index.html')
  row.run()
  expect(sent).toEqual([{ type: 'fork-open', how: 'reveal', path: '/Users/sam/dev/shop/proof/index.html', place: SHOP }])
})

test('a task\'s message naming several paths lists each; a remote chat or one with no path gets no row', () => {
  const rows = rowsOf(kernel.registry.messageMenu, msg('Changed ~/dev/shop/src/app.ts:12 and /Users/sam/dev/shop/README.md, see https://x.y/Users/z'), chat('SHOP-12/worker'))
  const row = rows.find((r) => r.label === 'Show in Finder')!
  expect(row.sub!.map((r: MenuRow) => r.label)).toEqual(['src/app.ts:12', 'shop/README.md'])
  row.sub![1].run!()
  expect(sent).toEqual([{ type: 'fork-open', how: 'reveal', path: '/Users/sam/dev/shop/README.md', place: SHOP }])
  const same = rowsOf(kernel.registry.messageMenu, msg('/Users/sam/a/x.ts and /Users/sam/b/a/x.ts'), chat(`p:${SHOP}`)).find((r) => r.label === 'Show in Finder')!
  expect(same.sub!.map((r: MenuRow) => r.label)).toEqual(['/Users/sam/a/x.ts', '/Users/sam/b/a/x.ts'])
  expect(rowsOf(kernel.registry.messageMenu, msg('see /home/sam/dev/garden-app/x.ts'), chat(`p:${GARDEN}`)).some((r) => r.label === 'Show in Finder')).toBe(false)
  expect(rowsOf(kernel.registry.messageMenu, msg('All done, nothing to show.'), chat(`p:${SHOP}`)).some((r) => r.label === 'Show in Finder')).toBe(false)
})

test('paths: absolute under known roots or ~, punctuation trimmed, web paths and URLs left out', () => {
  expect(pathsIn('Open /Applications/Preview.app, or run ~/bin/go.command。')).toEqual(['/Applications/Preview.app', '~/bin/go.command'])
  expect(pathsIn('GET /api/state then https://example.com/Users/me and src/app.ts')).toEqual([])
  expect(pathsIn('a (/tmp/x.log) and "/Volumes/Disk/a b"')).toEqual(['/tmp/x.log', '/Volumes/Disk/a'])
})
