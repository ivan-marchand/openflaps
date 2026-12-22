// Live typing on the Control page. Pure apart from the timers in typeQueue,
// tested with `npm test`. `state` is what GET /api/state returns.
import { wrapText } from './rows.js'

const covered = (reminder, line) => !!reminder && (reminder.line === 0 || line === 0 || reminder.line === line)

// What tapping `line` edits: { line, value, under }. Text typed from a line flows
// onto the ones below it; `under` is the text those lines had, to put back when
// it flows back. Line 0 is full-screen text, edited as a whole. A layout or a
// reminder isn't edited: it stays until the first letter replaces it.
export function startEdit(state, line) {
  const base = state.base_text || ''
  const under = Object.fromEntries((state.line_texts ?? []).map(t => [t.line, t.text]))
  if (state.rows.length < 2) return { line: 0, value: covered(state.reminder, 0) ? '' : base, under }
  if (covered(state.reminder, line)) return { line, value: '', under }
  if (under[line]?.trim()) return { line, value: under[line], under }
  return base && !(line in under) ? { line: 0, value: base, under } : { line, value: '', under }
}

// The text of each line that `edit` is on: { line: text }, from the line it
// started on down to the last one it reaches. Blank rows in between are a
// space, since a line without text shows what's underneath.
function reached({ line, value }, rows) {
  if (line === 0) return { 0: value }
  const texts = wrapText(value, rows.slice(line - 1).map(r => r.length)).rows
  while (texts.length > 1 && !texts[texts.length - 1]) texts.pop()
  return Object.fromEntries(texts.map((t, i) => [line + i, t || (value ? ' ' : '')]))
}

// The lines `edit` is on, for tapping elsewhere in the same text.
export const editedLines = (edit, rows) =>
  edit.line === 0 ? rows.map(r => r.line) : Object.keys(reached(edit, rows)).map(Number)

// What to send after `edit` became `value`: one { line, text } per changed line.
export function typedLines(edit, value, rows) {
  const before = reached(edit, rows)
  const after = reached({ ...edit, value }, rows)
  const lines = [...new Set([...Object.keys(before), ...Object.keys(after)])].map(Number)
  return lines
    .map(line => ({ line, text: after[line] ?? edit.under[line] ?? '' }))
    .filter(({ line, text }) => text !== (before[line] ?? edit.under[line] ?? ''))
}

// The state once the Pico has the text, so the page doesn't wait for it. When
// the text is gone its rows are blank here, until the next poll says what's
// underneath.
export function applyTyped(state, { text, line }) {
  const lengths = state.rows.map(r => r.length)
  const next = { ...state }
  let current = []
  let at = 0
  for (const n of lengths) {
    current.push((state.text ?? '').slice(at, at + n))
    at += n
  }
  if (line) {
    next.line_texts = (state.line_texts ?? []).filter(t => t.line !== line)
    if (text) next.line_texts = [...next.line_texts, { line, text }].sort((a, b) => a.line - b.line)
    current[line - 1] = text
  } else {
    next.mode = text ? 'text' : 'layout'
    next.base_text = text || null
    next.line_texts = []
    current = wrapText(text, lengths).rows
  }
  if (text && covered(state.reminder, line)) next.reminder = null
  next.text = current.map((t, i) => t.padEnd(lengths[i])).join('')
  return next
}

// Sends typed text one request at a time, so keystrokes can't arrive out of
// order. Each request holds the whole text, so only the newest one per line
// matters, and the full screen replaces them all.
export function typeQueue(send, { onFail = () => {}, retryMs = 300, tries = 6 } = {}) {
  const waiting = new Map()
  let running = null

  async function run() {
    while (waiting.size) {
      const [line, item] = waiting.entries().next().value
      waiting.delete(line)
      try {
        await send(item)
      } catch {
        await new Promise(r => setTimeout(r, retryMs))
        if (waiting.has(line) || waiting.has(0)) continue  // newer text is coming
        if (item.failed + 1 >= tries) {
          onFail()
          continue
        }
        // Back in front: what's waiting was typed later.
        const later = [...waiting]
        waiting.clear()
        for (const [k, v] of [[line, { ...item, failed: item.failed + 1 }], ...later]) waiting.set(k, v)
      }
    }
    running = null
  }

  return {
    push(item) {
      if (item.line === 0) waiting.clear()
      waiting.delete(item.line)
      waiting.set(item.line, { ...item, failed: 0 })
      running ??= run()
      return running
    },
    busy: () => running !== null,
    idle: () => running ?? Promise.resolve(),
  }
}
