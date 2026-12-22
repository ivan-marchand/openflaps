import { useEffect, useRef, useState } from 'preact/hooks'
import { acceptEdit, caretCell, fitsRows, indexAt, oneLine, sanitize, wrap } from '../rows'
import { FlapGrid, Tile, rowStarts } from './SplitFlapDisplay'
import './FlapInput.css'

const clamp = (n, max) => Math.max(0, Math.min(n, max))

// Text typed directly on flaps shaped like the display, so nobody counts
// characters: words wrap onto the next row by themselves.
//
// The real text field is an invisible <textarea> over the flaps. It keeps the
// focus, so phone keyboards, paste and screen readers work as usual; the flaps
// and cursor are drawn from its value and caret.
//
// rows: the rows to type on, as GET /api/state describes them.
// growRows: optional. The rows to switch to once the text outgrows `rows`.
// screen: optional. Type on the display itself: every row is drawn from
//   { rows, text }, and only `rows` is typed on, from row number `first`.
//   outlined: the lines to outline when it doesn't have the focus.
//   onStart(line) when the field gets the focus. onPick(line) when the caret
//   goes to a line: false if that's another text, so it isn't placed here.
//   onPress(line) before a tap takes the focus: true keeps it away.
// hint: shown under the flaps when there's nothing else to say.
export function FlapInput({ rows, growRows, screen, align, value, onInput, onSubmit, label, hint = '' }) {
  const field = useRef(null)
  const flaps = useRef(null)
  const [[anchor, caret], setSelection] = useState([value.length, value.length])
  const [focused, setFocused] = useState(false)
  const [note, setNote] = useState('')
  // While a phone keyboard or IME is composing a word, the field's raw text;
  // otherwise null. Rewriting the field mid-word makes keyboards repeat or
  // lose letters, so it's cleaned up when the word is done.
  const [draft, setDraft] = useState(null)
  const pressed = useRef(null)  // the line a tap is on, until the focus follows
  const typed = useRef(value)  // the last value this field produced itself

  const widest = growRows ?? rows
  const multiline = widest.length > 1
  const limit = widest.map(r => r.length)
  const grown = growRows && (value.includes('\n') || !fitsRows(value, rows.map(r => r.length)))
  const shape = grown ? growRows : rows
  const lengths = shape.map(r => r.length)
  const { spans, fits } = wrap(value, lengths)
  const first = screen?.first ?? 0
  const starts = screen && rowStarts(screen.rows)
  const cursor = caretCell(value, lengths, Math.min(caret, value.length))

  useEffect(() => {
    const track = () => {
      if (document.activeElement === field.current) {
        setSelection([field.current.selectionStart, field.current.selectionEnd])
      }
    }
    document.addEventListener('selectionchange', track)
    return () => document.removeEventListener('selectionchange', track)
  }, [])

  // The page replaced the text (sent, or another reminder opened): the note
  // was about the old one.
  useEffect(() => {
    if (value === typed.current) return
    typed.current = value
    setDraft(null)
    setNote('')
    setSelection([value.length, value.length])
    if (document.activeElement === field.current) {
      field.current.setSelectionRange(value.length, value.length)
    }
  }, [value])

  // A note about one line says nothing about another.
  useEffect(() => setNote(''), [first, rows.length, focused])

  // The rows the text is on, so it's clear what is being replaced.
  const lastRow = Math.max(cursor.row, spans.findLastIndex(([a, b]) => b > a))
  const onRows = focused ? shape.slice(0, lastRow + 1).map(r => r.line) : []

  function moveCaret(index) {
    field.current.setSelectionRange(index, index)
    setSelection([index, index])
  }

  function edit(e) {
    const el = e.target
    const composing = e.type === 'input' && e.isComposing
    const clean = raw => {
      const r = sanitize(raw)
      return multiline ? r : { ...r, text: oneLine(r.text) }
    }
    const next = clean(el.value)
    const at = clean(el.value.slice(0, el.selectionEnd)).text.length
    const { text, caret: index, cut } = acceptEdit(value, next.text, at, limit)
    // Set it here too: when the edit is refused, `value` doesn't change and
    // a re-render alone would leave the refused text in the field.
    setDraft(composing ? el.value : null)
    if (composing) {
      setSelection([index, index])
    } else {
      if (el.value !== text) el.value = text
      moveCaret(index)
    }
    setNote(cut ? 'The display is full.' : next.dropped ? "Some characters aren't on the flaps." : '')
    typed.current = text
    if (text !== value) onInput(text)
  }

  function moveRow(e, step) {
    const row = cursor.row + step
    if (e.shiftKey) return
    if (screen?.rows[first + row] && !screen.onPick(first + row + 1)) return e.preventDefault()
    if (row < 0 || row >= shape.length) return
    e.preventDefault()
    // Same physical column, whatever the two rows' positions.
    const col = cursor.col + shape[cursor.row].offset - shape[row].offset
    moveCaret(indexAt(value, lengths, row, clamp(col, lengths[row])))
  }

  function onKeyDown(e) {
    if (e.isComposing) return
    if (e.key === 'Escape' && screen) field.current.blur()
    if (e.key === 'ArrowUp') moveRow(e, -1)
    if (e.key === 'ArrowDown') moveRow(e, 1)
    if (e.key === 'Enter' && (!multiline || e.metaKey || e.ctrlKey)) {
      e.preventDefault()
      onSubmit?.()
    }
  }

  const rowElements = () => [...flaps.current.querySelectorAll('.sfd-row')]

  function rowAt(e) {
    const rects = rowElements().map(r => r.getBoundingClientRect())
    const row = rects.findIndex(r => e.clientY < r.bottom)
    return row === -1 ? rects.length - 1 : row
  }

  function onMouseDown(e) {
    if (!screen) return
    const line = rowAt(e) + 1
    if (screen.onPress(line)) e.preventDefault()
    else pressed.current = line
  }

  function onFocus() {
    setFocused(true)
    screen?.onStart(pressed.current)
    pressed.current = null
  }

  // The field's own text isn't laid out like the flaps, so place the caret
  // from the flap under the pointer.
  function onClick(e) {
    if (document.activeElement !== field.current) return
    const at = rowAt(e)
    pressed.current = null
    if (screen && !screen.onPick(at + 1)) return
    const row = at - first
    const col = [...rowElements()[at].children].filter(t => {
      const r = t.getBoundingClientRect()
      return e.clientX > r.left + r.width / 2
    }).length
    moveCaret(indexAt(value, lengths, row, col))
  }

  return (
    <div class="flap-input-wrap">
      <div class={`flap-input${focused ? ' focused' : ''}${screen ? ' flap-screen' : ''}`} ref={flaps}>
        <FlapGrid
          rows={screen?.rows ?? shape}
          align={align}
          outlined={screen && (focused ? (screen.rows.length > 1 ? onRows : []) : screen.outlined)}
          renderTile={(at, c) => {
            const shown = screen && (screen.text[starts[at] + c] ?? ' ')
            const r = at - first
            if (r < 0 || r >= shape.length) return <Tile key={c} char={shown} />
            const index = spans[r][0] + c
            const filled = index < spans[r][1]
            const atCursor = focused && anchor === caret
              && cursor.row === r && Math.min(cursor.col, lengths[r] - 1) === c
            return (
              <Tile
                key={c}
                char={shown ?? (filled ? value[index] : ' ')}
                cursor={atCursor && (cursor.col < lengths[r] ? 'before' : 'after')}
                selected={focused && filled && index >= anchor && index < caret}
              />
            )
          }}
        />
        <textarea
          ref={field}
          class="flap-input-field"
          aria-label={label}
          aria-invalid={!fits}
          value={draft ?? value}
          autocomplete="off"
          autocorrect="off"
          autocapitalize="characters"
          spellcheck={false}
          onInput={edit}
          oncompositionend={edit}
          onKeyDown={onKeyDown}
          onClick={onClick}
          onMouseDown={onMouseDown}
          onFocus={onFocus}
          onBlur={() => setFocused(false)}
        />
      </div>
      <div class="flap-input-note" role="status">
        {note || (fits ? '' : "Doesn't fit: shorten it.") || hint}
      </div>
    </div>
  )
}
