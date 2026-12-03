// Fork: dependency lines in the Tasks panel (SHEP2-13, after v2's SHEP-103 variant B). The service puts `deps` on each
// task (service/fork-deps.ts); a row says "↓ then …" under it for the tasks waiting for it, and a short line with an
// arrowhead joins it to the very next row when that row waits for it.
import type { Snapshot, Task } from '@shared/types.ts'
import './deps.css'

export type TaskDeps = NonNullable<Task['deps']>

export const depsOf = (t: Task): TaskDeps => t.deps ?? { after: [], then: [] }

/** the next row waits for this one */
export const joinsNext = (t: Task, next?: Task): boolean => !!next && depsOf(next).after.includes(t.id)

/** under a row: the tasks still waiting for it, by name */
export function ThenLine({ snap, t }: { snap: Snapshot; t: Task }) {
  const names = depsOf(t).then.map((id) => snap.tasks.find((x) => x.id === id)?.name).filter(Boolean)
  if (!names.length) return null
  return (
    <span className="l2 fdthen" data-deps-then={t.id} aria-label={`Then: ${names.join(', ')}`}>
      <span className="fda" aria-hidden="true">↓ then</span>
      <span className="fdn" aria-hidden="true">{names.join(', ')}</span>
    </span>
  )
}

/** a thin line from under this row's status icon down to the next row's, when the next row waits for it */
export function JoinLine({ t, next }: { t: Task; next?: Task }) {
  if (!joinsNext(t, next)) return null
  return (
    <span className="fdlink" aria-hidden="true" data-deps-link={`${t.id}>${next!.id}`}>
      <span className="fdl" />
      <svg viewBox="0 0 7 4" fill="none" stroke="currentColor" strokeWidth="1.25" strokeLinecap="round" strokeLinejoin="round"><path d="M0.7 0.6 3.5 3.3 6.3 0.6" /></svg>
    </span>
  )
}
