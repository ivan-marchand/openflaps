// "Show on": the full screen (0) or one line. Nothing to choose on one row.
export function LinePicker({ rows, value, onChange, label = 'Show on', disabled = false }) {
  if (rows.length < 2) return null
  return (
    <label class="line-picker">
      <span class="field-label">{label}</span>
      <select value={value} disabled={disabled} onInput={e => onChange(Number(e.target.value))}>
        <option value={0}>Full screen</option>
        {rows.map(r => <option key={r.line} value={r.line}>Line {r.line} ({r.length})</option>)}
      </select>
    </label>
  )
}
