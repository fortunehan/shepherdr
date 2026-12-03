import { expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import { LayerView, type LayerProps } from './layer.tsx'
import { addNote, compose, draftKey, draftText, emptyDraft, fits, markOf, NOTE_MAX, NOTES_MAX, pinsOf, readDraft, removeNote, setGeneral, setText, shortWhere, type Draft, type Mark } from './notes.ts'

// Fork: many numbered notes on an artifact page, changed or deleted before they go, sent as one message.

const at = { px: 200, py: 430, W: 400, H: 2000, rx: 0.5, ry: 0.5 }
const point = markOf({ shepherdr: 'mark', kind: 'point', x: 0.5, y: 0.215, ...at, path: 'body>p:nth-child(2)', tag: 'p', text: 'You will receive the report on Monday.' })!
const words = markOf({ shepherdr: 'sel', kind: 'quote', x: 0.15, y: 0.2, ...at, path: 'body>p:nth-child(2)', tag: 'p', text: '', quote: 'receive the', before: 'You will', after: 'report on Monday.' })!
const picture = markOf({ shepherdr: 'mark', kind: 'picture', x: 0.3, y: 0.28, ...at, path: 'body>img:nth-child(3)', tag: 'img', text: '', src: 'chart one.png', alt: 'Revenue by month', iw: 640, ih: 480, fx: 0.25, fy: 0.75 })!

const three = (): Draft => setText(setText(setText(addNote(addNote(addNote(emptyDraft(), point), words), picture), 1, 'Say when on Monday'), 2, 'Typo: "recieve"?'), 3, 'Crop the empty right side')

test("only a mark the page said is a mark, its numbers kept in range", () => {
  expect(point.kind).toBe('point')
  expect(words).toMatchObject({ kind: 'quote', quote: 'receive the', before: 'You will' })
  expect(picture).toMatchObject({ kind: 'picture', src: 'chart one.png', iw: 640, ih: 480 })
  expect(markOf({ shepherdr: 'mark', kind: 'point', x: 3, y: -1 })).toMatchObject({ x: 1, y: 0, path: '', tag: '' })
  expect(markOf({ shepherdr: 'sel' })).toBeNull()
  expect(markOf({ shepherdr: 'sel', kind: 'quote', x: 0.1, y: 0.1, quote: '  ' })).toBeNull()
  expect(markOf({ shepherdr: 'mark', kind: 'point', x: '0.5', y: 0.5 })).toBeNull()
  expect(markOf({ shepherdr: 'spot', x: 0.5, y: 0.5 })).toBeNull()
  expect(markOf(null)).toBeNull()
})

test('notes are added, changed and deleted; the ones after a deleted note are numbered again', () => {
  let d = three()
  expect(d.notes.map((n) => [n.id, n.text])).toEqual([[1, 'Say when on Monday'], [2, 'Typo: "recieve"?'], [3, 'Crop the empty right side']])
  expect(pinsOf(d).map((p) => p.n)).toEqual([1, 2, 3])
  d = setText(d, 2, 'Typo')
  expect(d.notes[1]!.text).toBe('Typo')
  d = removeNote(d, 1)
  expect(d.notes.map((n) => n.id)).toEqual([2, 3])
  // the page's pins follow: what was 2 is 1 now, on the same place
  expect(pinsOf(d)).toEqual([{ n: 1, x: 0.15, y: 0.2, path: 'body>p:nth-child(2)', rx: 0.5, ry: 0.5 }, { n: 2, x: 0.3, y: 0.28, path: 'body>img:nth-child(3)', rx: 0.5, ry: 0.5 }])
  // a new one is never given a deleted one's id
  expect(addNote(d, point).notes.at(-1)!.id).toBe(4)
  // a full draft takes no more
  let full = emptyDraft()
  for (let i = 0; i < NOTES_MAX + 3; i++) full = addNote(full, point)
  expect(full.notes).toHaveLength(NOTES_MAX)
})

test('Send all is one message: every note by its number, with where it is, then the words about all of it', () => {
  expect(compose(setGeneral(three(), 'Overall: less formal'))).toBe([
    '3 notes on this page, numbered as pinned on it:',
    '',
    '1. Say when on Monday',
    '   Where: on the <p> "You will receive the report on Monday.", 50% from the left, 22% from the top of the page (near the top center)',
    '',
    '2. Typo: "recieve"?',
    '   Where: on the words "receive the" (after "…You will", before "report on Monday.…") in a <p>',
    '',
    '3. Crop the empty right side',
    '   Where: on the picture chart one.png ("Revenue by month"), 640×480 px, 25% across and 75% down it; 30% from the left, 28% from the top of the page (near the top left)',
    '',
    'About all of it: Overall: less formal',
  ].join('\n'))
  // a note without words still says where it is
  expect(compose(setText(three(), 2, ' '))).toContain('2. (no words: just this place)\n   Where: on the words')
  expect(compose(setText(addNote(emptyDraft(), point), 1, 'Bigger'))).toStartWith('One note on this page, pinned on it as 1:\n\n1. Bigger')
  // only words about all of it: just those
  expect(compose(setGeneral(emptyDraft(), ' Shorter, please '))).toBe('Shorter, please')
  // nothing said yet: nothing to send
  expect(compose(addNote(emptyDraft(), point))).toBeNull()
  expect(compose(emptyDraft())).toBeNull()
})

test('a message too long for one note is flagged, never cut', () => {
  const long = setText(three(), 1, 'x'.repeat(NOTE_MAX))
  const text = compose(long)!
  expect(fits(text)).toEqual({ length: text.length, over: text.length - NOTE_MAX })
  expect(text).toContain('x'.repeat(NOTE_MAX))
  expect(fits(compose(three())).over).toBe(0)
})

const props = (draft: Draft, more: Partial<LayerProps> = {}): LayerProps => ({ draft, sel: null, sending: false, onText() {}, onRemove() {}, onGeneral() {}, onSel() {}, onSend() {}, ...more })

test('the layer lists the numbered notes with their places, offers selected words, and says when it is too long', () => {
  const html = renderToStaticMarkup(<LayerView {...props(three())} />)
  expect(html).toContain('aria-label="Note 3"')
  expect(html).toContain('aria-label="Delete note 2"')
  expect(html).toContain('Words: “receive the”')
  expect(html).toContain('Picture: chart one.png')
  expect(html).toContain('3 notes')
  expect(html).toContain('>Send all</button>')
  expect(html).not.toContain('role="alert"')
  expect(html).not.toContain('Comment on the selected words')
  expect(renderToStaticMarkup(<LayerView {...props(three(), { sel: words })} />)).toContain('Comment on the selected words')
  const over = renderToStaticMarkup(<LayerView {...props(setText(three(), 1, 'x'.repeat(NOTE_MAX)))} />)
  expect(over).toMatch(/role="alert">Too long for one message: 4,[0-9]{3} of 4,000 characters\. Shorten or delete a note, then send\./)
  expect(over).toMatch(/<button type="button" class="btn pri s" disabled="">Send all/)
  // empty: the hint, and nothing to send
  const empty = renderToStaticMarkup(<LayerView {...props(emptyDraft())} />)
  expect(empty).toContain('Tap the page to pin a numbered note')
  expect(empty).toMatch(/disabled="">Send</)
})

test('a draft is kept per artifact and version, and read back as it was', () => {
  const d = setGeneral(three(), 'all')
  expect(readDraft(draftText(d))).toEqual(d)
  expect(draftText(emptyDraft())).toBeNull()
  expect(readDraft('not json')).toEqual(emptyDraft())
  expect(readDraft('{"notes":[{"mark":{"kind":"nope"}},{"mark":{"kind":"point","x":0.1,"y":0.2},"text":"ok"}]}').notes.map((n) => n.text)).toEqual(['ok'])
  expect(draftKey('plan-1a2b', 3)).not.toBe(draftKey('plan-1a2b', 2))
  expect(draftKey('plan-1a2b', 3, 'mini')).not.toBe(draftKey('plan-1a2b', 3))
})

test('a short place for each row', () => {
  expect(shortWhere(point)).toBe('<p> “You will receive the report on Monday.”')
  expect(shortWhere({ ...point, text: '' } as Mark)).toBe('Spot near the top center')
})
