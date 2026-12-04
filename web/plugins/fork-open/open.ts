// Open in VS Code, iTerm2 or Finder (SHEP2-16): an "Open in" row in a task's and a space's menu, and a "Show in
// Finder" row in a message's menu for each path on this Mac it names. All of it runs on the Mac the service runs on
// (service/fork-open.ts), which says why when it can't. The fork plugin (../fork/client.tsx) registers these.
import { getState, tryAct, type MenuRow } from '@client/kernel.ts'
import type { Chat, Message, Place, Snapshot, Task } from '@shared/types.ts'

const TOOLS = [
  { how: 'vscode', label: 'VS Code', icon: 'prompt' },
  { how: 'iterm', label: 'iTerm2', icon: 'term' },
  { how: 'finder', label: 'Finder', icon: 'folder' },
] as const

/** a space on the machine the service runs on (only its folders can be opened from here) */
const local = (snap: Snapshot | null, place: string) => {
  const p = snap?.places.find((x) => x.id === place)
  return Boolean(p && snap && p.machine === snap.host)
}

function openRow(target: { task: string } | { place: string }): MenuRow[] {
  return [{
    icon: 'ext', label: 'Open in', line: true,
    sub: TOOLS.map((t) => ({ icon: t.icon, label: t.label, run: () => void tryAct({ type: 'fork-open', how: t.how, ...target }, `Opened in ${t.label}.`) })),
  }]
}

export const spaceRows = (p: Place): MenuRow[] => (local(getState().snap, p.id) ? openRow({ place: p.id }) : [])
export const taskRows = (t: Task): MenuRow[] => (local(getState().snap, t.place) ? openRow({ task: t.id }) : [])

const ROOTS = '~|/(?:Users|Volumes|Applications|Library|System|private|tmp|var|opt|usr|etc|home)(?=/|\\b)'
const PATH = new RegExp(`(?:^|[\\s\`'"(\\[<*_])((?:${ROOTS})(?:/[^\\s\`'"()<>\\[\\]*]*)?)`, 'g')

/** the paths on a machine a message's words name: absolute or under ~, in or out of code, at most five */
export function pathsIn(text: string | undefined): string[] {
  const out: string[] = []
  for (const m of (text ?? '').matchAll(PATH)) {
    const p = m[1]!.replace(/[.,;:!?。，；：、]+$/, '')
    if ((p === '~' || p.length > 2) && !out.includes(p)) out.push(p)
    if (out.length === 5) break
  }
  return out
}

/** the space a chat belongs to: its own, or its task's */
function placeOf(snap: Snapshot | null, chat: Chat): string | null {
  if (chat.key.startsWith('p:')) return chat.key.slice(2)
  const id = chat.key.split('/')[0]
  return snap?.tasks.find((t) => t.id === id)?.place ?? null
}

const short = (p: string) => p.split('/').filter(Boolean).slice(-2).join('/') || p

const reveal = (path: string, place: string) => void tryAct({ type: 'fork-open', how: 'reveal', path, place }, 'Shown in Finder.')

export function messageRows(msg: Message, chat: Chat): MenuRow[] {
  const snap = getState().snap
  const place = placeOf(snap, chat)
  if (!place || !local(snap, place)) return []
  const paths = pathsIn(msg.text)
  if (!paths.length) return []
  if (paths.length === 1) return [{ icon: 'folder', label: 'Show in Finder', value: short(paths[0]!), run: () => reveal(paths[0]!, place) }]
  const names = paths.map(short)
  const one = (n: string) => names.indexOf(n) === names.lastIndexOf(n)
  return [{ icon: 'folder', label: 'Show in Finder', sub: paths.map((p, i) => ({ icon: 'doc', label: one(names[i]!) ? names[i]! : p, run: () => reveal(p, place) })) }]
}
