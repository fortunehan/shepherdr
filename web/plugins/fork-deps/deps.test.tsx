import { expect, mock, test } from 'bun:test'
import type { ComponentType } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Snapshot, Task } from '@shared/types.ts'
import { snapshot, EV } from '../../demo/data.ts'

// SHEP2-13: the Tasks panel draws who waits for whom, and the lines follow the snapshot's dependencies as they change.

mock.module('@plugins/chat/markdown.tsx', () => ({ Markdown: ({ text }: { text: string }) => <div className="md">{text}</div>, toHtml: (t: string) => t, linked: (t: string) => t, withLinks: (t: string) => [t] }))
let snap: Snapshot = snapshot()
const kernel = await import('@client/kernel.ts')
mock.module('@client/kernel.ts', () => ({ ...kernel, useSnap: () => snap }))
const tasksPlugin = (await import('../tasks/client.tsx')).default
const panes: { id: string; View: ComponentType }[] = []
tasksPlugin.setup({ header: [], bar: [], panes, views: {}, chatCards: [], commands: [] } as never)
const Pane = panes.find((p) => p.id === 'tasks')!.View
kernel.setUI({ pane: 'tasks', task: null, tab: 'Now', at: EV })

const base = { place: EV, on: 'mac-mini', created: '', age: '', agent: undefined } as const
const t = (id: string, name: string, status: Task['status'], x: Partial<Task> = {}): Task => ({ ...base, id, name, status, state: status, ...x } as Task)
// A working, B after A, C after B: as the service sends them (service/fork-deps.ts)
const chain = (): Task[] => [
  t('X-1', 'Alpha', 'work', { started: 1, deps: { after: [], then: ['X-2'] } }),
  t('X-2', 'Bravo', 'queued', { afterTitle: 'Alpha', deps: { after: ['X-1'], then: ['X-3'] } }),
  t('X-3', 'Charlie', 'queued', { afterTitle: 'Bravo', deps: { after: ['X-2'], then: [] } }),
]
const render = (tasks: Task[]) => {
  snap = { ...snapshot(), tasks }
  return renderToStaticMarkup(<Pane />)
}
const links = (html: string) => [...html.matchAll(/data-deps-link="([^"]+)"/g)].map((m) => m[1]!.replace('&gt;', '>'))
const thens = (html: string) => [...html.matchAll(/data-deps-then="([^"]+)" aria-label="([^"]+)"/g)].map((m) => `${m[1]}: ${m[2]}`)

test('a chain of three: each row says what waits for it, and the two up-next rows are joined', () => {
  const html = render(chain())
  expect(thens(html)).toEqual(['X-1: Then: Bravo', 'X-2: Then: Charlie'])
  // Alpha works (its own group); Bravo and Charlie are next to each other under Up next
  expect(links(html)).toEqual(['X-2>X-3'])
  expect(html).toContain('↓ then')
})

test('once the first is done, its line goes and the rest of the chain stays', () => {
  const [a, b, c] = chain()
  const html = render([{ ...a!, status: 'done', state: 'done', doneAt: 1, deps: undefined }, { ...b!, deps: { after: [], then: ['X-3'] } }, c!])
  expect(thens(html)).toEqual(['X-2: Then: Charlie'])
  expect(links(html)).toEqual(['X-2>X-3'])
})

test('a removed task takes its lines with it', () => {
  const [a, , c] = chain()
  const html = render([{ ...a!, deps: undefined }, { ...c!, deps: undefined }])
  expect(thens(html)).toEqual([])
  expect(links(html)).toEqual([])
})

test('a changed dependency moves the line: Charlie now waits for Alpha, not Bravo', () => {
  const [a, b, c] = chain()
  const html = render([{ ...a!, deps: { after: [], then: ['X-3'] } }, { ...b!, deps: { after: ['X-1'], then: [] } }, { ...c!, afterTitle: 'Alpha', deps: { after: ['X-1'], then: [] } }])
  expect(thens(html)).toEqual(['X-1: Then: Charlie'])
  expect(links(html)).toEqual([])
})

test('a row is joined only to the very next row, and only when that row waits for it', () => {
  const [a, b, c] = chain()
  const html = render([a!, c!, b!])
  expect(links(html)).toEqual([])
})
