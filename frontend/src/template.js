// Preview of a layout template in the Setup page, rendered from the field list
// the Pico returns (GET /api/layout_fields). Follows split_rows(), render()
// and align_row() in firmware/pico/layout.py.
import { wrap } from './rows.js'

const MAX_WIDTH = 120  // as in layout.py

// The same checks as _parse_field_spec() in layout.py.
function parseWidth(field, spec) {
  const { name } = field
  const width = Number(spec)
  const zeroPad = spec.length > 1 && spec[0] === '0'
  if (!/^\d+$/.test(spec)) throw new Error(`Invalid width '${spec}' for field '${name}'`)
  if (zeroPad && field.zero_pad === false) throw new Error(`Field '${name}' does not support zero-padding`)
  if (field.widths) {
    if (!field.widths.includes(width)) throw new Error(`Field '${name}' width must be ${field.widths.join(' or ')}`)
  } else if (width < field.min_width) {
    throw new Error(`Field '${name}' width must be at least ${field.min_width}`)
  } else if (width > MAX_WIDTH) {
    throw new Error(`Field '${name}' width must be at most ${MAX_WIDTH}`)
  }
  return { width, zeroPad }
}

function parse(template, fields) {
  const tokens = []
  let pos = 0
  while (pos < template.length) {
    const open = template.indexOf('{', pos)
    if (open === -1) {
      tokens.push({ literal: template.slice(pos) })
      break
    }
    if (open > pos) tokens.push({ literal: template.slice(pos, open) })
    const close = template.indexOf('}', open)
    if (close === -1) throw new Error("Unterminated '{' in template")
    const inner = template.slice(open + 1, close)
    const colon = inner.indexOf(':')
    const name = colon === -1 ? inner : inner.slice(0, colon)
    const field = fields.find(f => f.name === name)
    if (!field) throw new Error(`Unknown field '${name}'`)
    const padding = colon === -1 ? { width: null, zeroPad: false } : parseWidth(field, inner.slice(colon + 1))
    tokens.push({ field, ...padding })
    pos = close + 1
  }
  return tokens
}

const maxWidth = t => t.literal !== undefined ? t.literal.length : t.width ?? t.field.max_width

function render({ literal, field, width, zeroPad }) {
  if (literal !== undefined) return literal
  const value = field.example
  if (value == null || /^-+$/.test(value)) return '-'.repeat(width ?? 3)
  if (width === null) return value
  if (!/^-?\d+$/.test(value)) return value.slice(0, width).padEnd(width)
  const sign = value[0] === '-' ? '-' : ''
  const digits = value.slice(sign.length)
  if (value.length > width) return sign + digits.slice(-(width - sign.length))
  return zeroPad ? sign + digits.padStart(width - sign.length, '0') : value.padStart(width)
}

function alignRow(text, length, align) {
  const cut = text.slice(0, length)
  const gap = length - cut.length
  const left = align === 'right' ? gap : align === 'center' ? Math.floor(gap / 2) : 0
  return cut.padStart(cut.length + left).padEnd(length)
}

// text: the whole display in reading order. fits: whether the template's
// widest values fit the rows. missing: the source of a field this display doesn't
// have ("sensor"), or null. error: what's wrong with the template, or null.
export function previewTemplate(template, fields, lengths, align) {
  let tokens
  try {
    tokens = parse(template, fields)
  } catch (e) {
    return { text: '', fits: false, missing: null, error: e.message }
  }

  // Breaks come from each field's widest value, so rows don't jump around.
  const worst = tokens.map(t => t.literal ?? 'X'.repeat(maxWidth(t))).join('')
  let { spans, fits } = wrap(worst, lengths, false)
  if (!fits) {
    let start = 0
    const lines = worst.split('\n').map(line => {
      const span = [start, start + line.length]
      start += line.length + 1
      return span
    })
    spans = lengths.map((_, i) => lines[i] ?? [worst.length, worst.length])
  }

  const text = spans.map(([start, end], i) => {
    let pos = 0
    let row = ''
    for (const t of tokens) {
      const width = maxWidth(t)
      const a = Math.max(start, pos)
      const b = Math.min(end, pos + width)
      if (a < b) row += t.literal !== undefined ? t.literal.slice(a - pos, b - pos) : render(t)
      pos += width
    }
    return alignRow(row, lengths[i], align)
  }).join('')
  const missing = tokens.find(t => t.field?.available === false)?.field.source ?? null
  return { text: text.toUpperCase(), fits, missing, error: null }
}
