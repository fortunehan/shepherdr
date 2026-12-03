// Fork plugin: a thin line at the top of the page with how many tasks need you, are ready, merging and working,
// across every space and machine. It counts with the Tasks pane's own rules (nowGroups, taskAlerts), so the
// numbers add up to its "Needs you" and "Working" groups.
import { definePlugin, setUI, useSnap } from '@client/kernel.ts'
import { taskAlerts } from '@shared/needs-you.ts'
import type { Snapshot, Task } from '@shared/types.ts'
import { nowGroups, tstate } from '@shared/view.ts'
import './task-counts.css'

export interface TaskCounts { needs: number; ready: number; merging: number; working: number }

const merging = (t: Task) => t.status === 'merging' || !!t.accepting

export function taskCounts(snap: Snapshot): TaskCounts {
  const groups = nowGroups(snap.tasks, taskAlerts(snap))
  const of = (name: string) => groups.find((g) => g.name === name)?.tasks ?? []
  const needsYou = of('Needs you')
  const working = of('Working')
  const live = new Set(snap.tasks.filter((t) => !t.archived).map((t) => t.id))
  const queued = (snap.needs ?? []).filter((n) => n.question?.queued && n.task && live.has(n.task)).length
  return {
    needs: needsYou.filter((t) => tstate(t) !== 'ready').length + queued,
    ready: needsYou.filter((t) => tstate(t) === 'ready').length,
    merging: working.filter(merging).length,
    working: working.filter((t) => !merging(t)).length,
  }
}

const ITEMS: { key: keyof TaskCounts; word: string; tone: string }[] = [
  { key: 'needs', word: 'Needs you', tone: 'red' },
  { key: 'ready', word: 'Ready', tone: 'ready' },
  { key: 'merging', word: 'Merging', tone: 'working' },
  { key: 'working', word: 'Working', tone: 'working' },
]

export function TaskCountsLine({ snap }: { snap: Snapshot }) {
  const c = taskCounts(snap)
  if (!ITEMS.some((i) => c[i.key])) return null
  const words = ITEMS.map((i) => `${c[i.key]} ${i.word.toLowerCase()}`).join(', ')
  return (
    <button type="button" className="tcounts" data-task-counts aria-label={`Tasks in all spaces: ${words}. Open Tasks`}
      onClick={() => setUI({ pane: 'tasks', task: null, art: null, artWide: false, drawer: false })}>
      <span className="all">All spaces</span>
      {ITEMS.map((i) => (
        <span key={i.key} className={c[i.key] ? 'tc on' : 'tc'} data-count={i.key}>
          <b className={c[i.key] ? `c-${i.tone}` : undefined}>{c[i.key]}</b> {i.word}
        </span>
      ))}
    </button>
  )
}

function Line() {
  const snap = useSnap()
  return snap ? <TaskCountsLine snap={snap} /> : null
}

export default definePlugin({
  name: 'task-counts',
  setup(reg) {
    reg.topBars.push(Line)
  },
})
