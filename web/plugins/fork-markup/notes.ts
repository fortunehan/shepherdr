// Fork (ADR 0001): the draft of many numbered notes on an artifact page, and the one message Send all gives to the
// agent that keeps it. The page's script (service/fork-markup.ts) says where each mark is; layer.tsx draws the draft.

/** The service's cap on one note (artifactAction's artifact-note): a longer message is refused here, never cut. */
export const NOTE_MAX = 4000
/** At most this many notes on one page. */
export const NOTES_MAX = 50

export type Where = { x: number; y: number; px: number; py: number; W: number; H: number; path: string; rx: number; ry: number; tag: string; text: string }
export type Mark = Where & (
  | { kind: 'point' }
  | { kind: 'picture'; src: string; alt: string; iw: number; ih: number; fx: number; fy: number }
  | { kind: 'quote'; quote: string; before: string; after: string })
export type Note = { id: number; mark: Mark; text: string }
export type Draft = { notes: Note[]; general: string; next: number }

export const emptyDraft = (): Draft => ({ notes: [], general: '', next: 1 })

const num = (v: unknown, lo = -1e7, hi = 1e7) => (typeof v === 'number' && Number.isFinite(v) ? Math.min(hi, Math.max(lo, v)) : null)
const str = (v: unknown, max: number) => (typeof v === 'string' ? v.slice(0, max) : '')

/** What the page said about a mark ({shepherdr:"mark"} or {shepherdr:"sel"}), checked; null for anything else. */
export function markOf(d: unknown): Mark | null {
  const m = d as Record<string, unknown> | null
  if (!m || typeof m !== 'object' || (m.shepherdr !== 'mark' && m.shepherdr !== 'sel')) return null
  const x = num(m.x, 0, 1), y = num(m.y, 0, 1)
  if (x === null || y === null) return null
  const w: Where = {
    x, y, px: num(m.px) ?? 0, py: num(m.py) ?? 0, W: num(m.W, 0) ?? 0, H: num(m.H, 0) ?? 0,
    path: str(m.path, 600), rx: num(m.rx, -100, 100) ?? 0, ry: num(m.ry, -100, 100) ?? 0, tag: str(m.tag, 20).toLowerCase(), text: str(m.text, 120),
  }
  if (m.kind === 'point') return { ...w, kind: 'point' }
  if (m.kind === 'picture') return { ...w, kind: 'picture', src: str(m.src, 200), alt: str(m.alt, 200), iw: num(m.iw, 0) ?? 0, ih: num(m.ih, 0) ?? 0, fx: num(m.fx, 0, 1) ?? 0, fy: num(m.fy, 0, 1) ?? 0 }
  if (m.kind === 'quote' && typeof m.quote === 'string' && m.quote.trim()) return { ...w, kind: 'quote', quote: str(m.quote, 1000), before: str(m.before, 80), after: str(m.after, 80) }
  return null
}

/** A new note on a mark, numbered after the others; a full draft stays as it is. */
export function addNote(d: Draft, mark: Mark, text = ''): Draft {
  if (d.notes.length >= NOTES_MAX) return d
  return { ...d, notes: [...d.notes, { id: d.next, mark, text }], next: d.next + 1 }
}
export const setText = (d: Draft, id: number, text: string): Draft => ({ ...d, notes: d.notes.map((n) => (n.id === id ? { ...n, text } : n)) })
/** Deleting a note numbers the ones after it again, as the page shows them. */
export const removeNote = (d: Draft, id: number): Draft => ({ ...d, notes: d.notes.filter((n) => n.id !== id) })
export const setGeneral = (d: Draft, general: string): Draft => ({ ...d, general })

/** The numbered pins the page draws: n is the note's number now. */
export const pinsOf = (d: Draft) => d.notes.map((n, i) => ({ n: i + 1, x: n.mark.x, y: n.mark.y, path: n.mark.path, rx: n.mark.rx, ry: n.mark.ry }))

const pct = (v: number) => `${Math.round(v * 100)}%`
function near(x: number, y: number) {
  const third = (v: number) => Math.min(2, Math.max(0, Math.floor(v * 3)))
  const yw = ['top', 'middle', 'bottom'][third(y)]!, xw = ['left', 'center', 'right'][third(x)]!
  return yw === 'middle' && xw === 'center' ? 'the middle' : yw === 'middle' ? `the middle ${xw}` : xw === 'center' ? `the ${yw} center` : `the ${yw} ${xw}`
}
const q = (s: string) => `"${s.replace(/\s+/g, ' ').trim()}"`

/** Where a note is, in words for the agent. */
export function whereOf(m: Mark): string {
  const onPage = `${pct(m.x)} from the left, ${pct(m.y)} from the top of the page (near ${near(m.x, m.y)})`
  if (m.kind === 'quote') {
    const ctx = [m.before.trim() && `after ${q(`…${m.before}`)}`, m.after.trim() && `before ${q(`${m.after}…`)}`].filter(Boolean).join(', ')
    return `on the words ${q(m.quote)}${ctx ? ` (${ctx})` : ''}${m.tag ? ` in a <${m.tag}>` : ''}`
  }
  if (m.kind === 'picture') {
    return `on the picture ${m.src || '(no name)'}${m.alt.trim() ? ` (${q(m.alt)})` : ''}${m.iw && m.ih ? `, ${Math.round(m.iw)}×${Math.round(m.ih)} px` : ''}, ${pct(m.fx)} across and ${pct(m.fy)} down it; ${onPage}`
  }
  return `${m.tag ? `on the <${m.tag}>${m.text.trim() ? ` ${q(m.text)}` : ''}, ` : ''}${onPage}`
}

/** A note's place, short, for its row in the layer. */
export function shortWhere(m: Mark): string {
  const cut = (s: string, n: number) => { const t = s.replace(/\s+/g, ' ').trim(); return t.length > n ? `${t.slice(0, n - 1)}…` : t }
  if (m.kind === 'quote') return `Words: “${cut(m.quote, 60)}”`
  if (m.kind === 'picture') return `Picture: ${cut(m.src || m.alt || 'image', 50)}`
  return m.text.trim() ? `${m.tag ? `<${m.tag}> ` : ''}“${cut(m.text, 50)}”` : `Spot near ${near(m.x, m.y)}`
}

export const NO_WORDS = '(no words: just this place)'

/** The one message Send all sends: every note numbered as on the page, with where it is; null when there's nothing to
 *  say yet (no note has words and nothing about all of it). */
export function compose(d: Draft): string | null {
  const g = d.general.trim()
  const notes = d.notes.map((n) => ({ text: n.text.trim(), where: whereOf(n.mark) }))
  if (!g && !notes.some((n) => n.text)) return null
  if (!notes.length) return g
  const head = notes.length === 1 ? 'One note on this page, pinned on it as 1:' : `${notes.length} notes on this page, numbered as pinned on it:`
  const body = notes.map((n, i) => `${i + 1}. ${n.text || NO_WORDS}\n   Where: ${n.where}`).join('\n\n')
  return `${head}\n\n${body}${g ? `\n\nAbout all of it: ${g}` : ''}`
}

/** Whether a message fits in one note: its length and how far over the cap it is (0: it fits). */
export function fits(text: string | null) {
  const length = (text ?? '').trim().length
  return { length, over: Math.max(0, length - NOTE_MAX) }
}

/** Where a device keeps its draft for one version of an artifact (localStorage). */
export const draftKey = (id: string, v: number, machine?: string | null) => `shepherdr.fork.marks:${machine ?? ''}:${id}:v${v}`

/** A draft as text to keep; null when there's nothing to keep. */
export function draftText(d: Draft): string | null {
  if (!d.notes.length && !d.general.trim()) return null
  return JSON.stringify({ notes: d.notes.map((n) => ({ mark: n.mark, text: n.text })), general: d.general })
}

/** A kept draft read back; anything unreadable is an empty draft. */
export function readDraft(text: string | null | undefined): Draft {
  if (!text) return emptyDraft()
  let o: any
  try { o = JSON.parse(text) } catch { return emptyDraft() }
  let d = emptyDraft()
  for (const n of Array.isArray(o?.notes) ? o.notes : []) {
    const mark = markOf({ ...(n?.mark ?? {}), shepherdr: 'mark' })
    if (mark) d = addNote(d, mark, typeof n.text === 'string' ? n.text : '')
  }
  return { ...d, general: typeof o?.general === 'string' ? o.general : '' }
}
