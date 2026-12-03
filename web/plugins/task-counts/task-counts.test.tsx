import { expect, mock, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Registry } from '@client/kernel.ts'
import type { Snapshot, Task } from '@shared/types.ts'
import { snapshot, EV } from '../../demo/data.ts'

mock.module('@plugins/chat/markdown.tsx', () => ({ Markdown: ({ text }: { text: string }) => <div className="md">{text}</div>, toHtml: (t: string) => t, linked: (t: string) => t, withLinks: (t: string) => [t] }))
const { getState, setUI } = await import('@client/kernel.ts')
const tasksPlugin = (await import('../tasks/client.tsx')).default
const { taskCounts, TaskCountsLine } = await import('./client.tsx')

const base = { place: 'p1', created: '', age: '' }
const task = (id: string, status: Task['status'], x: Partial<Task> = {}) => ({ ...base, id, name: id, status, state: status, ...x }) as Task
const snapOf = (tasks: Task[], x: Partial<Snapshot> = {}) =>
  ({ name: '', host: 'mini', user: '', places: [{ id: 'p1', name: 'one', machine: 'mini' }], machines: [], tasks, needs: [], alerts: [], settings: [], ...x }) as unknown as Snapshot

/** the Tasks pane as the person sees it in Everything, with no filter: its group headers' numbers */
function paneGroups(snap: Snapshot, at: string): Record<string, number> {
  const reg = { header: [], bar: [], panes: [], views: {}, chatCards: [], commands: [] } as unknown as Registry
  tasksPlugin.setup(reg)
  const Pane = reg.panes.find((p) => p.id === 'tasks')!.View
  Object.assign(getState(), { snap })
  setUI({ at, pane: 'tasks', task: null, tab: 'Now' })
  const html = renderToStaticMarkup(<Pane />)
  return Object.fromEntries([...html.matchAll(/class="grp"[^>]*>([^<·]+?) · (?:<!-- -->)?(\d+)/g)].map((m) => [m[1]!.trim(), Number(m[2])]))
}

test('each state lands in its count, by the Tasks pane rules', () => {
  const at = Date.now()
  const snap = snapOf([
    task('need', 'need'),
    task('stopped', 'work', { stopped: { by: 'error', why: 'gone' } }),
    task('alerting', 'work'),
    task('asking', 'work'),
    task('ready', 'ready'),
    task('merging', 'merging'),
    task('accepting', 'ready', { accepting: true }),
    task('work', 'work'),
    task('todo', 'todo'),
    task('queued', 'queued'),
    task('done', 'done'),
    task('archived', 'ready', { archived: at }),
  ], {
    alerts: [{ id: 'a1', chat: 'alerting/worker', notify: true, at }],
    needs: [{ id: 'q1', chat: 'asking/worker', place: 'p1', task: 'asking', question: { id: 'q1', queued: true } }],
  } as unknown as Partial<Snapshot>)
  expect(taskCounts(snap)).toEqual({ needs: 4, ready: 1, merging: 2, working: 2 })
})

test('on the demo day the line adds up to the Tasks pane groups in Everything', () => {
  const snap = snapshot()
  const c = taskCounts(snap)
  const groups = paneGroups(snap, EV)
  expect(c.merging).toBeGreaterThan(0)
  expect(c.ready).toBeGreaterThan(0)
  expect(c.needs + c.ready).toBe(groups['Needs you'] ?? 0)
  expect(c.merging + c.working).toBe(groups.Working ?? 0)
  const html = renderToStaticMarkup(<TaskCountsLine snap={snap} />)
  for (const [k, n] of Object.entries(c)) expect(html).toContain(`data-count="${k}"><b class="c-`)
  expect(html).toContain(`>${c.ready}</b> Ready`)
  expect(html).toContain(`>${c.merging}</b> Merging`)
  expect(html).toContain('Open Tasks')
})

test('a zero count stays on the line, muted; nothing going on hides it', () => {
  const html = renderToStaticMarkup(<TaskCountsLine snap={snapOf([task('ready', 'ready'), task('done', 'done')])} />)
  expect(html).toContain('<b>0</b> Needs you')
  expect(html).toContain('<b class="c-ready">1</b> Ready')
  expect(renderToStaticMarkup(<TaskCountsLine snap={snapOf([task('done', 'done'), task('todo', 'todo')])} />)).toBe('')
})
