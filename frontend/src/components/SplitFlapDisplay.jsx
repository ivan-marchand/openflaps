import { useState, useEffect, useRef } from 'preact/hooks'
import './SplitFlapDisplay.css'

const ONE_ROW = [{ line: 1, length: 4, offset: 0 }]
const ALIGN = { left: 'flex-start', center: 'center', right: 'flex-end' }

// For FlapInput: cursor 'before' or 'after' draws the typing cursor on that
// side, selected highlights the flap.
export function Tile({ char, cursor = false, selected = false }) {
  const [flipping, setFlipping] = useState(false)
  const prevChar = useRef(char)

  useEffect(() => {
    if (char !== prevChar.current) {
      prevChar.current = char
      setFlipping(true)
      const t = setTimeout(() => setFlipping(false), 200)
      return () => clearTimeout(t)
    }
  }, [char])

  const display = char === ' ' ? '\u00A0' : char

  return (
    <div class={`sfd-tile${flipping ? ' flipping' : ''}${cursor ? ` sfd-cursor sfd-cursor-${cursor}` : ''}${selected ? ' sfd-selected' : ''}`}>
      <div class="sfd-top" />
      <div class="sfd-seam" />
      <div class="sfd-bottom" />
      <span class="sfd-char">{display}</span>
    </div>
  )
}

// The flaps as they physically sit: rows top first, a shorter row placed per
// `align`. renderTile(rowIndex, columnIndex) draws one character. outlined: the
// lines to outline.
export function FlapGrid({ rows, align = 'right', renderTile, outlined = [] }) {
  const cols = Math.max(1, ...rows.map(r => r.length))
  return (
    <div class="sfd-grid" style={{ '--cols': cols }}>
      {/* As wide as the longest row, so shorter rows align to it and not to the card. */}
      <div class="sfd-rows">
        {rows.map((row, r) => (
          <div class={`sfd-row${outlined.includes(row.line) ? ' sfd-outlined' : ''}`} key={row.line} style={{ alignSelf: ALIGN[align] }}>
            {Array.from({ length: row.length }, (_, c) => renderTile(r, c))}
          </div>
        ))}
      </div>
    </div>
  )
}

// Where each row starts in the display's text.
export function rowStarts(rows) {
  let total = 0
  return rows.map(row => (total += row.length) - row.length)
}

// text: the whole display in reading order, as GET /api/state returns it.
export function SplitFlapDisplay({ text = '', rows, align }) {
  const shape = rows?.length ? rows : ONE_ROW
  const starts = rowStarts(shape)
  return (
    <FlapGrid
      rows={shape}
      align={align}
      renderTile={(r, c) => <Tile key={c} char={text[starts[r] + c] ?? ' '} />}
    />
  )
}
