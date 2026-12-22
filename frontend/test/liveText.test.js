import { test } from 'node:test'
import assert from 'node:assert/strict'
import { applyTyped, editedLines, startEdit, typedLines, typeQueue } from '../src/liveText.js'

const rows = [{ line: 1, length: 4, offset: 2 }, { line: 2, length: 6, offset: 0 }]
const layout = { rows, mode: 'layout', base_text: null, line_texts: [], reminder: null, text: '    10:42 ' }

test('tapping a layout types on that line, over nothing', () => {
  assert.deepEqual(startEdit(layout, 2), { line: 2, value: '', under: {} })
})

test('tapping text edits it where it is', () => {
  const under = { 1: 'HI' }
  const s = { ...layout, line_texts: [{ line: 1, text: 'HI' }] }
  assert.deepEqual(startEdit(s, 1), { line: 1, value: 'HI', under })
  assert.deepEqual(startEdit(s, 2), { line: 2, value: '', under })
  assert.deepEqual(startEdit({ ...layout, mode: 'text', base_text: 'A\nB' }, 2), { line: 0, value: 'A\nB', under: {} })
})

test('an erased display is typed on one line at a time', () => {
  assert.equal(startEdit({ ...layout, mode: 'text', base_text: '' }, 1).line, 1)
})

test('a reminder is replaced, not edited', () => {
  const s = { ...layout, line_texts: [{ line: 1, text: 'HI' }], reminder: { id: 'r1', text: 'GO', line: 1 } }
  assert.equal(startEdit(s, 1).value, '')
  assert.equal(applyTyped(s, { line: 1, text: 'A' }).reminder, null)
  assert.equal(applyTyped(s, { line: 2, text: 'A' }).reminder.id, 'r1')
})

test('one row is always the full screen', () => {
  assert.equal(startEdit({ ...layout, rows: [rows[1]] }, 1).line, 0)
})

test('only the line typed on is sent until the text flows onto the next', () => {
  const e = { line: 1, value: 'BIG', under: {} }
  assert.deepEqual(typedLines({ ...e, value: '' }, 'B', rows), [{ line: 1, text: 'B' }])
  assert.deepEqual(typedLines(e, 'BIG ', rows), [{ line: 1, text: 'BIG ' }])
  assert.deepEqual(typedLines({ ...e, value: 'BIG ' }, 'BIG D', rows), [{ line: 1, text: 'BIG' }, { line: 2, text: 'D' }])
  assert.deepEqual(editedLines({ ...e, value: 'BIG D' }, rows), [1, 2])
  assert.deepEqual(typedLines(e, 'BIG\n', rows), [])  // the next row stays until a letter
})

test('what the text flowed over comes back when it flows back', () => {
  assert.deepEqual(typedLines({ line: 1, value: 'BIG D', under: { 1: 'BIG', 2: 'ZOO' } }, 'BIG', rows), [{ line: 2, text: 'ZOO' }])
  assert.deepEqual(typedLines({ line: 1, value: 'BIG D', under: {} }, 'BIG', rows), [{ line: 2, text: '' }])
  assert.deepEqual(typedLines({ line: 1, value: 'B', under: { 1: 'BIG' } }, '', rows), [{ line: 1, text: '' }])
})

test('a row the text skips is blank, not the layout', () => {
  assert.deepEqual(typedLines({ line: 1, value: 'HELL', under: {} }, 'HELLO', rows), [{ line: 1, text: ' ' }, { line: 2, text: 'HELLO' }])
})

test('the last line has nowhere to flow', () => {
  assert.deepEqual(typedLines({ line: 2, value: '', under: {} }, 'ABC', rows), [{ line: 2, text: 'ABC' }])
})

test('text on a line leaves the other rows alone', () => {
  const s = applyTyped(layout, { line: 1, text: 'HI' })
  assert.equal(s.text, 'HI  10:42 ')
  assert.deepEqual(s.line_texts, [{ line: 1, text: 'HI' }])
  const gone = applyTyped(s, { line: 1, text: '' })
  assert.equal(gone.text, '    10:42 ')
  assert.deepEqual(gone.line_texts, [])
})

test('full-screen text wraps over every row and replaces line texts', () => {
  const s = applyTyped({ ...layout, line_texts: [{ line: 1, text: 'HI' }] }, { line: 0, text: 'BIG DAY' })
  assert.equal(s.text, 'BIG DAY   ')
  assert.deepEqual([s.mode, s.base_text, s.line_texts], ['text', 'BIG DAY', []])
  assert.equal(applyTyped(s, { line: 0, text: '' }).mode, 'layout')
})

// A send that each test finishes by hand.
function slow() {
  const sent = []
  const q = typeQueue(item => new Promise((ok, fail) => sent.push({ ...item, ok, fail })), { retryMs: 0, tries: 2 })
  return { sent, q, step: () => new Promise(r => setTimeout(r, 5)) }
}

test('only the newest text per line is sent, one at a time', async () => {
  const { sent, q, step } = slow()
  for (const text of ['A', 'AB', 'ABC']) q.push({ line: 1, text })
  assert.equal(sent.length, 1)
  sent[0].ok()
  await step()
  assert.deepEqual(sent.map(s => s.text), ['A', 'ABC'])
  sent[1].ok()
  await q.idle()
  assert.equal(q.busy(), false)
})

test("switching lines doesn't lose the last letters of the first", async () => {
  const { sent, q, step } = slow()
  q.push({ line: 1, text: 'A' })
  q.push({ line: 1, text: 'AB' })
  q.push({ line: 2, text: 'Z' })
  for (let i = 0; i < 3; i++) { sent[i].ok(); await step() }
  assert.deepEqual(sent.map(s => [s.line, s.text]), [[1, 'A'], [1, 'AB'], [2, 'Z']])
})

test('full-screen text replaces waiting lines', async () => {
  const { sent, q, step } = slow()
  for (const [line, text] of [[1, 'A'], [1, 'AB'], [2, 'Z'], [0, 'ALL']]) q.push({ line, text })
  sent[0].ok(); await step()
  assert.deepEqual([sent.length, sent[1].line, sent[1].text], [2, 0, 'ALL'])
})

test('a failed request is retried, then given up', async () => {
  let calls = 0, failed = 0
  const q = typeQueue(async () => { calls++; throw new Error('gone') }, { retryMs: 0, tries: 3, onFail: () => failed++ })
  await q.push({ line: 1, text: 'A' })
  assert.deepEqual([calls, failed, q.busy()], [3, 1, false])
})

test('a retry stays ahead of what was typed later, and gives way to newer text', async () => {
  const { sent, q, step } = slow()
  q.push({ line: 1, text: 'A' })
  q.push({ line: 2, text: 'Z' })
  sent[0].fail(); await step()
  assert.deepEqual([sent[1].line, sent[1].text], [1, 'A'])
  q.push({ line: 1, text: 'AB' })
  sent[1].fail(); await step()
  sent[2].ok(); await step()
  sent[3].ok(); await q.idle()
  assert.deepEqual(sent.slice(2).map(s => s.text), ['Z', 'AB'])
})
