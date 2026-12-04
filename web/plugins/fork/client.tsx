// Settings › Fork: the fork's own settings (fork.language, fork.slug_max, fork.fix_rounds; service/fork-settings.ts).
// On Everywhere's page its values for every space; in a space, the language is the space's and the two task numbers
// are the repo's it sits on, as upstream keeps a task's settings (SHEP-335).
import { useEffect, useState } from 'react'
import { definePlugin, tryAct, useStore } from '@client/kernel.ts'
import { IB } from '@client/ui.tsx'
import { SRow } from '@client/settings.tsx'
import type { Config } from '../../shared/types.ts'
import type { ForkValues } from '../../shared/fork-types.ts'
import { messageRows, spaceRows, taskRows } from '../fork-open/open.ts'

export const NAME = 'Fork'
type Key = keyof ForkValues
export const RANGES = { slug_max: [10, 100, 5], fix_rounds: [0, 10, 1] } as const

const set = (place: string, key: Key, value: unknown) => tryAct({ type: 'config', place, key: `fork.${key}`, value })

/** what a page shows for each key: its value, whether this level set it, and the repo the task numbers belong to */
export function forkLevel(c: Config | null | undefined, place: string) {
  const f = c?.fork
  const d = f?.defaults ?? { language: '', slug_max: 40, fix_rounds: 3 }
  const all = f?.all ?? {}
  const repo = place === 'all' ? null : c?.repos?.find((r) => r.spaces.includes(place)) ?? null
  const space = place === 'all' ? {} : f?.spaces[place] ?? {}
  const rp = repo ? f?.repos[repo.key] ?? {} : {}
  const pick = <K extends Key>(k: K, own: ForkValues) => ({ value: (own[k] ?? all[k] ?? d[k]) as NonNullable<ForkValues[K]>, own: place !== 'all' && own[k] !== undefined })
  return { repo, language: pick('language', space), slug_max: pick('slug_max', rp), fix_rounds: pick('fix_rounds', rp) }
}

function Own({ place, own, k, where }: { place: string; own: boolean; k: Key; where: string }) {
  if (place === 'all') return null
  const reset = () => void set(place, k, null)
  return (
    <small>
      {own ? (
        <>
          Set {where} · <span className="lk" role="button" tabIndex={0} onClick={reset} onKeyDown={(e) => e.key === 'Enter' && reset()}>Reset</span>
        </>
      ) : (
        'Same as Everything'
      )}
    </small>
  )
}

function Language({ place, value }: { place: string; value: string }) {
  const [v, setV] = useState(value)
  useEffect(() => setV(value), [value])
  const save = () => {
    if (v.trim() !== value) void set(place, 'language', v.trim() || null)
  }
  return (
    <input className="inp" name="fork-language" aria-label="Language" placeholder="Follows you" value={v} autoComplete="off" spellCheck={false}
      onChange={(e) => setV(e.target.value)} onBlur={save} onKeyDown={(e) => e.key === 'Enter' && (e.currentTarget as HTMLInputElement).blur()} />
  )
}

function Stepper({ place, k, label, value, disabled }: { place: string; k: 'slug_max' | 'fix_rounds'; label: string; value: number; disabled?: boolean }) {
  const [lo, hi, by] = RANGES[k]
  const to = (n: number) => void set(place, k, Math.max(lo, Math.min(hi, n)))
  return (
    <span className="stp">
      <IB icon="minus" label={`Lower ${label}`} disabled={disabled || value <= lo} onClick={() => to(value - by)} />
      <span className="num">{value}</span>
      <IB icon="plus" label={`Raise ${label}`} disabled={disabled || value >= hi} onClick={() => to(value + by)} />
    </span>
  )
}

export function ForkSettings({ place }: { place: string }) {
  const c = useStore((s) => s.snap?.config)
  const lv = forkLevel(c, place)
  const noRepo = place !== 'all' && !lv.repo
  const where = lv.repo ? `for ${lv.repo.name}` : 'here'
  return (
    <>
      <p className="hint">This fork's own settings. Later tasks use them; changing one here only saves it.</p>
      <SRow label={<>Language<small>Empty: agents write in the language you last typed</small><Own place={place} own={lv.language.own} k="language" where="here" /></>} wrap>
        <Language place={place} value={lv.language.value} />
      </SRow>
      {place !== 'all' && <h3>{lv.repo ? `Tasks in ${lv.repo.name}` : 'Tasks'}</h3>}
      {noRepo && <p className="hint">This space isn't in a repo or folder tasks can use.</p>}
      <SRow label={<>Branch title length<small>Longest title part of a new task's branch name</small><Own place={place} own={lv.slug_max.own} k="slug_max" where={where} /></>}>
        <Stepper place={place} k="slug_max" label="branch title length" value={lv.slug_max.value} disabled={noRepo} />
      </SRow>
      <SRow label={<>Fix rounds<small>Failed-check fixes an agent tries before you take over</small><Own place={place} own={lv.fix_rounds.own} k="fix_rounds" where={where} /></>}>
        <Stepper place={place} k="fix_rounds" label="fix rounds" value={lv.fix_rounds.value} disabled={noRepo} />
      </SRow>
    </>
  )
}

export default definePlugin({
  name: 'fork',
  setup(reg) {
    reg.settings.push({ name: NAME, icon: 'branch', order: 95, scope: 'both', View: ForkSettings })
    reg.spaceMenu.push({ order: 30, rows: spaceRows })
    reg.taskMenu.push({ order: 30, rows: taskRows })
    reg.messageMenu.push({ order: 30, rows: messageRows })
  },
})
