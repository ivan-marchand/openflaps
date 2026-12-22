import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { acceptEdit, caretCell, indexAt, sanitize, wrap, wrapText } from '../src/rows.js'

// The same cases check the Pico's wrap() in firmware/pico/test/test_rows.py.
const cases = JSON.parse(readFileSync(new URL('../../firmware/pico/test/rows_cases.json', import.meta.url), 'utf8'))

for (const c of cases) {
  test(`wrap: ${c.name}`, () => {
    assert.deepEqual(wrapText(c.text, c.lengths), { rows: c.rows, fits: c.fits })
  })
}

const L = [8, 16]

test('sanitize cleans a paste', () => {
  assert.deepEqual(sanitize('hi\r\n@home'), { text: 'HI\nHOME', dropped: true })
  assert.deepEqual(sanitize('72°f'), { text: '72°F', dropped: false })
})

test('pasted dashes and spaces are converted, not lost', () => {
  assert.deepEqual(sanitize('10\u201311am\tmon\u2014fri\u00a0\u22125'), { text: '10-11AM MON-FRI -5', dropped: false })
})

test('a full display refuses more typing', () => {
  const full = 'TAKE THE BINS OUT TONIGHT'
  assert.deepEqual(acceptEdit(full, full + 'S', full.length + 1, L), { text: full, caret: full.length, cut: true })
})

test('a long paste keeps what fits', () => {
  assert.deepEqual(acceptEdit('', 'ABCDEFGHIJ', 10, [4]), { text: 'ABCD', caret: 4, cut: true })
})

test('typing on a full display pushes the rest along, off the end', () => {
  assert.deepEqual(acceptEdit('ABCD', 'AXBCD', 2, [4]), { text: 'AXBC', caret: 2, cut: false })
  assert.deepEqual(acceptEdit('TAKE THE BINS OUT TONIGHT', 'TAKE THE BIGNS OUT TONIGHT', 12, L),
    { text: 'TAKE THE BIGNS OUT TONIGH', caret: 12, cut: false })
})

test('the letter goes in at the caret, also next to the same letter', () => {
  assert.deepEqual(acceptEdit('ALLY', 'ALLLY', 3, [4]), { text: 'ALLL', caret: 3, cut: false })
  assert.deepEqual(acceptEdit('ALL', 'ALLL', 2, [3]), { text: 'ALL', caret: 2, cut: false })
})

test('a paste in the middle pushes the rest off, and is cut if it is too long itself', () => {
  assert.deepEqual(acceptEdit('AD', 'ABBBD', 4, [4]), { text: 'ABBB', caret: 4, cut: false })
  assert.deepEqual(acceptEdit('AD', 'ABBBBD', 5, [4]), { text: 'ABBB', caret: 4, cut: true })
})

test('a new row that has no room changes nothing', () => {
  assert.deepEqual(acceptEdit('HI\nTHERE', 'HI\nTH\nERE', 6, L), { text: 'HI\nTHERE', caret: 5, cut: true })
})

test('a word being composed keeps pushing, and what it pushed off comes back', () => {
  // The field isn't rewritten until the word is done, so it still has the D.
  assert.equal(acceptEdit('ABCD', 'ABXCD', 3, [4]).text, 'ABXC')
  assert.deepEqual(acceptEdit('ABXC', 'ABXYCD', 4, [4]), { text: 'ABXY', caret: 4, cut: false })
  assert.equal(acceptEdit('ABXY', 'ABXCD', 3, [4]).text, 'ABXC')
  assert.equal(acceptEdit('ABXC', 'ABXCD', 3, [4]).text, 'ABXC')
  assert.equal(acceptEdit('ABXC', 'ABCD', 2, [4]).text, 'ABCD')
})

test('deleting always works, even if words join and stop fitting', () => {
  assert.equal(wrap('AAA BBB CC', [3, 6]).fits, true)
  assert.equal(wrap('AAABBB CC', [3, 6]).fits, false)
  assert.deepEqual(acceptEdit('AAA BBB CC', 'AAABBB CC', 3, [3, 6]), { text: 'AAABBB CC', caret: 3, cut: false })
})

test('the caret moves down at the end of a row', () => {
  assert.deepEqual(caretCell('TAKE', L, 4), { row: 0, col: 4 })
  assert.deepEqual(caretCell('TAKE THE', L, 8), { row: 1, col: 0 })
  assert.deepEqual(caretCell('GOOD MORN', L, 9), { row: 1, col: 4 })
  assert.deepEqual(caretCell('HI\n', L, 3), { row: 1, col: 0 })
  assert.deepEqual(caretCell('ABCD', [4], 4), { row: 0, col: 4 })
})

test('the caret follows spaces typed at the end of a row', () => {
  assert.deepEqual(caretCell('HI ', L, 3), { row: 0, col: 3 })
  assert.deepEqual(caretCell('TAKE THE ', L, 9), { row: 1, col: 0 })
  assert.deepEqual(caretCell('GOOD MORN', L, 5), { row: 1, col: 0 })
})

test('moving to a full row keeps the caret on that row', () => {
  const text = 'TAKE THE BINS OUT TONIGHT'
  assert.equal(indexAt(text, L, 0, 8), 7)
  assert.equal(indexAt(text, L, 1, 16), 25)
})

test('tapping a flap puts the caret there', () => {
  assert.equal(indexAt('GOOD MORNING', L, 1, 2), 7)
  assert.equal(indexAt('HI', L, 0, 6), 2)
  assert.equal(indexAt('HI', L, 1, 3), 2)
})
