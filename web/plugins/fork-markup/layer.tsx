// Fork (ADR 0001): the Mark up layer under an open artifact, in place of the single note box. Tap the page to pin a
// numbered note, tap a picture, or select words and comment on them; each note can be changed or deleted; Send all
// gives them to the agent that keeps the page as one message (notes.ts). The draft is kept on this device per version
// until it is sent. The artifacts plugin puts this in its pane's foot (one line in web/plugins/artifacts/client.tsx).
import { useEffect, useRef, useState } from 'react'
import { tryAct } from '@client/kernel.ts'
import { Btn, IB } from '@client/ui.tsx'
import type { Artifact } from '@shared/types.ts'
import { addNote, compose, draftKey, draftText, fits, markOf, NOTE_MAX, NOTES_MAX, pinsOf, readDraft, removeNote, setGeneral, setText, shortWhere, type Draft, type Mark } from './notes.ts'

const CSS = `.fmk{display:flex;flex-direction:column;gap:8px;padding-top:8px}
.fmk-hint{color:var(--muted);font-size:var(--sec);line-height:var(--secl)}
.fmk-list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px;max-height:min(38vh,320px);overflow:auto;overscroll-behavior:contain}
.fmk-list li{display:flex;align-items:flex-start;gap:8px}
.fmk-n{flex:none;min-width:22px;height:22px;margin-top:calc((var(--field,32px) - 22px) / 2);padding:0 6px;border-radius:11px;background:var(--fg);color:var(--canvas);font-size:12px;font-weight:600;line-height:22px;text-align:center}
.fmk-body{flex:1;min-width:0;display:flex;flex-direction:column;gap:2px}
.fmk-where{color:var(--muted);font-size:var(--sec);line-height:var(--secl);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.fmk-sel{align-self:flex-start}
.fmk-over{color:var(--red);font-size:var(--sec);line-height:var(--secl)}
.fmk-acts{display:flex;align-items:center;gap:8px}.fmk-acts .fmk-count{flex:1;color:var(--muted);font-size:var(--sec)}`

const save = (key: string, d: Draft) => {
  if (typeof localStorage === 'undefined') return
  try {
    const t = draftText(d)
    if (t) localStorage.setItem(key, t)
    else localStorage.removeItem(key)
  } catch {}
}
const load = (key: string) => {
  try { return readDraft(typeof localStorage === 'undefined' ? null : localStorage.getItem(key)) } catch { return readDraft(null) }
}

/** the open artifact's frames (the pane's or the full view's page) */
const frames = () => [...document.querySelectorAll<HTMLIFrameElement>('iframe.page')].map((f) => f.contentWindow).filter((w): w is Window => !!w)

export type LayerProps = {
  draft: Draft
  sel: Mark | null
  sending: boolean
  onText: (id: number, text: string) => void
  onRemove: (id: number) => void
  onGeneral: (text: string) => void
  onSel: () => void
  onSend: () => void
  focus?: number | null
}

/** What the layer shows for a draft (no state of its own). */
export function LayerView({ draft, sel, sending, onText, onRemove, onGeneral, onSel, onSend, focus }: LayerProps) {
  const text = compose(draft)
  const { length, over } = fits(text)
  const n = draft.notes.length
  const full = n >= NOTES_MAX
  return (
    <div className="fmk">
      <style>{CSS}</style>
      {!n && <div className="fmk-hint">Tap the page to pin a numbered note, tap a picture, or select words to comment on them.</div>}
      {sel?.kind === 'quote' && !full && <Btn small className="fmk-sel" onClick={onSel}>Comment on the selected words</Btn>}
      {n > 0 && (
        <ol className="fmk-list" aria-label="Notes">
          {draft.notes.map((x, i) => (
            <li key={x.id}>
              <span className="fmk-n" aria-hidden="true">{i + 1}</span>
              <span className="fmk-body">
                <input className="inp" name={`note-${x.id}`} aria-label={`Note ${i + 1}`} placeholder="What should change here?" autoComplete="off"
                  autoFocus={focus === x.id} value={x.text} onChange={(e) => onText(x.id, e.target.value)} />
                <span className="fmk-where">{shortWhere(x.mark)}</span>
              </span>
              <IB icon="bin" label={`Delete note ${i + 1}`} onClick={() => onRemove(x.id)} />
            </li>
          ))}
        </ol>
      )}
      <input className="inp" name="note-all" aria-label="About all of it" placeholder={n ? 'Anything else, about all of it? (optional)' : 'Or say what to change about all of it.'}
        autoComplete="off" enterKeyHint="send" value={draft.general} onChange={(e) => onGeneral(e.target.value)}
        onKeyDown={(e) => e.key === 'Enter' && text && !over && !sending && onSend()} />
      {full && <div className="fmk-over" role="status">That's the most notes one message takes ({NOTES_MAX}). Send these first.</div>}
      {over > 0 && (
        <div className="fmk-over" role="alert">
          Too long for one message: {length.toLocaleString('en-US')} of {NOTE_MAX.toLocaleString('en-US')} characters. Shorten or delete a note, then send.
        </div>
      )}
      <div className="fmk-acts">
        <span className="fmk-count">{n === 0 ? '' : n === 1 ? '1 note' : `${n} notes`}</span>
        <Btn kind="pri" small disabled={!text || over > 0 || sending} onClick={onSend}>{sending ? 'Sending…' : n > 1 ? 'Send all' : 'Send'}</Btn>
      </div>
    </div>
  )
}

/** The layer for one open artifact at a version; done() ends Mark up once it went. */
export function MarkupLayer({ a, v, done }: { a: Artifact; v: number; done: () => void }) {
  const key = draftKey(a.id, v, a.machine)
  const [draft, setDraft] = useState<{ key: string; d: Draft }>(() => ({ key, d: load(key) }))
  const d = draft.key === key ? draft.d : load(key)
  const [sel, setSel] = useState<Mark | null>(null)
  const [sending, setSending] = useState(false)
  const [focus, setFocus] = useState<number | null>(null)
  const latest = useRef(d)
  latest.current = d
  const update = (next: Draft, pins = true, clear = false) => {
    setDraft({ key, d: next })
    save(key, next)
    if (pins) for (const w of frames()) w.postMessage({ shepherdr: 'marks', list: pinsOf(next), ...(clear ? { clear: true } : {}) }, '*')
  }
  useEffect(() => {
    const on = (e: MessageEvent) => {
      const from = e.source as Window | null
      if (!from || !frames().includes(from)) return
      const m = e.data as { shepherdr?: unknown } | null
      if (m?.shepherdr === 'marks?') return void from.postMessage({ shepherdr: 'marks', list: pinsOf(latest.current) }, '*')
      if (m?.shepherdr === 'sel') return setSel(markOf(m))
      const mark = m?.shepherdr === 'mark' ? markOf(m) : null
      if (!mark) return
      const next = addNote(latest.current, mark)
      if (next === latest.current) return
      setFocus(latest.current.next)
      update(next)
    }
    addEventListener('message', on)
    return () => removeEventListener('message', on)
  }, [key])
  // the pins of this version's draft, as soon as the layer opens (the page also asks when it starts)
  useEffect(() => { for (const w of frames()) w.postMessage({ shepherdr: 'marks', list: pinsOf(latest.current) }, '*') }, [key])
  const send = async () => {
    const text = compose(latest.current)
    if (!text || fits(text).over || sending) return
    setSending(true)
    // one message to the agent that made it (or its space's chat when it's gone); one that did not go through stays,
    // every note with it, to send again
    const ok = await tryAct({ type: 'artifact-note', place: a.place, artifact: a.id, v, note: text }, 'Sent to the agent that made it')
    setSending(false)
    if (!ok) return
    update(readDraft(null))
    done()
  }
  return (
    <LayerView draft={d} sel={sel} sending={sending} focus={focus}
      onText={(id, t) => update(setText(latest.current, id, t), false)}
      onRemove={(id) => update(removeNote(latest.current, id))}
      onGeneral={(t) => update(setGeneral(latest.current, t), false)}
      onSel={() => { if (sel) { setFocus(latest.current.next); update(addNote(latest.current, sel), true, true); setSel(null) } }}
      onSend={() => void send()} />
  )
}
