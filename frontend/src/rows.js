// How text is laid out over the display's rows. Pure functions, tested with
// `npm test`. wrap() is a copy of the one in firmware/pico/rows.py: change
// them together, the same cases (firmware/pico/test/rows_cases.json) check both.

// Lays text out over rows of the given lengths, from the top. Returns one
// [start, end] slice of text per row, and whether all of it was placed.
export function wrap(text, lengths, cutWords = true) {
  const spans = []
  const total = lengths.length
  const longest = Math.max(0, ...lengths)
  const size = text.length
  let fits = true
  let start = 0
  while (fits && start <= size) {
    let end = text.indexOf('\n', start)
    if (end === -1) end = size
    let pos = start
    while (true) {
      let last = end
      while (last > pos && text[last - 1] === ' ') last--
      if (spans.length === total) {
        fits = false
        break
      }
      const n = lengths[spans.length]
      if (last - pos <= n) {
        // Trailing spaces that fit are kept: they count when aligning.
        spans.push([pos, Math.min(end, pos + n)])
        break
      }
      let cut = pos + n
      while (cut >= pos && text[cut] !== ' ') cut--
      if (cut < pos) {
        let wordEnd = pos
        while (wordEnd < last && text[wordEnd] !== ' ') wordEnd++
        const word = wordEnd - pos
        if (word > longest) {
          if (!cutWords) {
            fits = false
            break
          }
          spans.push([pos, pos + n])
          pos += n
        } else if (lengths.slice(spans.length + 1).some(m => m >= word)) {
          spans.push([pos, pos])
        } else {
          fits = false
          break
        }
        continue
      }
      let stop = cut
      while (stop > pos && text[stop - 1] === ' ') stop--
      spans.push([pos, stop])
      pos = cut
      while (text[pos] === ' ') pos++
    }
    start = end + 1
  }
  while (spans.length < total) spans.push([size, size])
  return { spans, fits }
}

export function wrapText(text, lengths) {
  const { spans, fits } = wrap(text, lengths)
  return { rows: spans.map(([a, b]) => text.slice(a, b)), fits }
}

export const fitsRows = (text, lengths) => wrap(text, lengths).fits

export const oneLine = text => text.replace(/\n/g, ' ')

// Must match DISPLAY_CHARSET in firmware/pico/app.py.
const CHARSET = ' ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.,:-!?/°'

// What typed or pasted text becomes on the flaps. `dropped` is true when some
// characters don't exist there.
export function sanitize(text) {
  const all = text.replace(/\r\n?/g, '\n')
    .replace(/[^\S\n]/g, ' ')                     // tabs, no-break spaces...
    .replace(/[\u2010-\u2015\u2212]/g, '-')       // typographic dashes, minus sign
    .toUpperCase()
  const kept = [...all].filter(c => c === '\n' || CHARSET.includes(c)).join('')
  return { text: kept, dropped: kept.length !== all.length }
}

// The text after an edit of `prev` into `next` that left the caret at `at`.
// What was inserted before the caret pushes the rest along, and what no longer
// fits falls off the end. Only when there's no room for the insertion itself is
// it shortened (`cut`). An edit that only removes text always goes through,
// even if two words join and stop fitting.
export function acceptEdit(prev, next, at, lengths) {
  let head = 0
  while (head < at && prev[head] === next[head]) head++
  if (head === at && next.length < prev.length) return { text: next, caret: at, cut: false }
  let keep = at
  while (keep > head && !fitsRows(next.slice(0, keep), lengths)) keep--
  const before = next.slice(0, keep)
  const after = next.slice(at)
  let left = after.length
  while (left > 0 && !fitsRows(before + after.slice(0, left), lengths)) left--
  return { text: before + after.slice(0, left), caret: keep, cut: keep < at }
}

// Where the caret at `index` shows. At the end of a full row that's the start
// of the next one; col equals the row's length only at the very end.
export function caretCell(text, lengths, index) {
  const { spans } = wrap(text, lengths)
  for (let row = 0; row < spans.length; row++) {
    const [start, end] = spans[row]
    const next = spans[row + 1]
    const col = Math.max(0, index - start)
    if (!next) return { row, col: Math.min(col, lengths[row]) }
    const nextHasText = next[1] > next[0]
    if (nextHasText && index >= next[0]) continue
    if (text.slice(end, Math.max(end, index)).includes('\n')) continue
    if (col < lengths[row]) return { row, col }
  }
  return { row: 0, col: 0 }
}

// The caret position for a tap on a flap: the end of the row's text if it's
// past it. The end of a full row would show on the next one (see caretCell),
// so there it's the last flap instead.
export function indexAt(text, lengths, row, col) {
  const [start, end] = wrap(text, lengths).spans[row]
  const index = Math.min(start + col, end)
  const spills = index > start && caretCell(text, lengths, index).row > row
  return spills ? index - 1 : index
}
