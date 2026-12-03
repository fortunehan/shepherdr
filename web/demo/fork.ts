// The demo's Settings › Fork: a fork key saved as the service keeps it (service/fork-settings.ts), in the snapshot only.
import type { Config } from '../shared/types.ts'

export function forkDemo(c: Config, place: string, key: string, value: unknown) {
  const f = c.fork ?? { defaults: { language: '', slug_max: 40, fix_rounds: 3 }, all: {}, spaces: {}, repos: {} }
  const field = key.slice(5)
  const perRepo = field !== 'language'
  const repo = place === 'all' ? null : place.startsWith('repo:') ? place.slice(5) : perRepo ? c.repos?.find((r) => r.spaces.includes(place))?.key ?? null : null
  const layer: Record<string, unknown> = { ...(place === 'all' ? f.all : repo ? f.repos[repo] : f.spaces[place]) }
  const v = typeof value === 'string' ? value.trim() || null : value
  if (v === null || v === undefined) delete layer[field]
  else layer[field] = v
  if (place === 'all') c.fork = { ...f, all: layer }
  else if (repo) c.fork = { ...f, repos: { ...f.repos, [repo]: layer } }
  else c.fork = { ...f, spaces: { ...f.spaces, [place]: layer } }
}
