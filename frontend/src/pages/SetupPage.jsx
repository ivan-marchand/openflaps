import { useState, useEffect } from 'preact/hooks'
import { SplitFlapDisplay } from '../components/SplitFlapDisplay'
import { api } from '../api'
import { previewTemplate } from '../template'
import './ControlPage.css'

function formatOffset(seconds) {
  const sign = seconds >= 0 ? '+' : '-'
  const abs = Math.abs(seconds)
  const h = String(Math.floor(abs / 3600)).padStart(2, '0')
  const m = String(Math.floor((abs % 3600) / 60)).padStart(2, '0')
  return `UTC${sign}${h}:${m}`
}

// Group order, headings and the note shown when a group's source isn't
// available, for the Layouts card's field list (GET /api/layout_fields).
const FIELD_SOURCES = [
  ['time', 'Time', ''],
  ['weather', 'Outdoor weather', ''],
  ['sensor', 'Indoor sensor', 'No BME280 detected at boot. Layouts using these fields are hidden.'],
]

const isDashes = s => /^-+$/.test(s)

// A field's example drawn as miniature flaps, one per character.
function MiniFlaps({ text }) {
  return (
    <span class="mini-flaps" aria-label={text}>
      {[...text].map((c, i) => <span key={i} class="mini-flap">{c === ' ' ? '\u00a0' : c}</span>)}
    </span>
  )
}

// The template's text box, with a ↵ at each line return, so it isn't mistaken for
// a long line wrapping in the box. The marks are drawn on a copy of the text
// laid over the field: they are never part of the template. The copy also gives
// the box its height, so nothing scrolls and the two stay aligned.
function TemplateField({ rows, value, onInput }) {
  return (
    <div class="template-field">
      <textarea
        class="layout-template"
        rows={1}
        aria-label="Template"
        spellcheck={false}
        placeholder="{hours:02}{minutes:02}"
        value={value}
        onInput={e => onInput(e.target.value)}
      />
      <div class="layout-template template-marks" style={{ '--rows': rows }} aria-hidden="true">
        {value.split('\n').map((line, i) => (
          <>{i > 0 && <><span>↵</span>{'\n'}</>}{line}</>
        ))}
        {'\u200b' /* gives a last empty line its height */}
      </div>
    </div>
  )
}

// The template as it would show on the flaps, with current values.
function TemplatePreview({ template, fields, rows, rowAlign, align }) {
  if (!template || fields.length === 0 || rows.length === 0) return null
  const { text, fits, missing, error } = previewTemplate(template, fields, rows.map(r => r.length), align)
  const notes = error ? [error] : [
    missing === 'sensor' && 'Needs the indoor sensor, not found when the Pico started: hidden on the Control page.',
    !fits && "Doesn't fit your display: hidden on the Control page.",
  ].filter(Boolean)
  return (
    <div class="layout-preview">
      {!error && <SplitFlapDisplay text={text} rows={rows} align={rowAlign} />}
      {notes.map(note => <div key={note} class="layout-preview-note">{note}</div>)}
    </div>
  )
}

function FieldReference({ fields }) {
  if (fields.length === 0) return null
  return (
    <div class="field-ref">
      <div class="field-ref-row field-ref-head">
        <span>field</span><span>width</span><span>example</span>
      </div>
      {FIELD_SOURCES.map(([source, label, unavailableNote]) => {
        const group = fields.filter(f => f.source === source)
        if (group.length === 0) return null
        const groupAvailable = group.every(f => f.available)
        return (
          <div key={source} class="field-ref-group">
            <div class="field-label">{label}</div>
            {!groupAvailable && unavailableNote && <div class="field-ref-note">{unavailableNote}</div>}
            {group.map(f => (
              <div key={f.name} class={`field-ref-row${f.available ? '' : ' field-ref-off'}`}>
                <code class="field-ref-name">{`{${f.name}}`}</code>
                <span class="field-ref-width">{f.min_width === f.max_width ? f.min_width : `${f.min_width}–${f.max_width}`}</span>
                <span>
                  {!f.available ? null
                    : isDashes(f.example) ? <span class="field-ref-note">no data yet</span>
                    : <MiniFlaps text={f.example} />}
                </span>
              </div>
            ))}
          </div>
        )
      })}
    </div>
  )
}

export function SetupPage() {
  const [ssid, setSsid] = useState('')
  const [password, setPassword] = useState('')
  const [apiKey, setApiKey] = useState('')
  const [claudeConfigured, setClaudeConfigured] = useState(null)
  const [zones, setZones] = useState([])
  const [selectedZone, setSelectedZone] = useState('')
  const [lat, setLat] = useState('')
  const [lon, setLon] = useState('')
  const [locationSource, setLocationSource] = useState(null)
  const [maxConcurrent, setMaxConcurrent] = useState('')
  const [refreshInterval, setRefreshInterval] = useState('')
  const [refreshChoices, setRefreshChoices] = useState([])
  const [charPerRow, setCharPerRow] = useState('')
  const [rowAlign, setRowAlign] = useState('right')
  const [display, setDisplay] = useState({ rows: [], row_align: 'right' })  // as saved on the Pico
  const [moduleCount, setModuleCount] = useState(null)
  const [layoutRows, setLayoutRows] = useState([])
  const [activeLayout, setActiveLayout] = useState('')
  const [layoutFields, setLayoutFields] = useState([])
  const [firmwareFile, setFirmwareFile] = useState(null)
  const [status, setStatus] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api.getTimezone().then(data => {
      setZones(data.zones || [])
      setSelectedZone(data.current || '')
    }).catch(() => {})
    api.getLocation().then(data => {
      setLat(data.lat != null ? String(data.lat) : '')
      setLon(data.lon != null ? String(data.lon) : '')
      setLocationSource(data.source || null)
    }).catch(() => {})
    api.getMaxConcurrentModules().then(data => {
      setMaxConcurrent(String(data.max_concurrent ?? ''))
    }).catch(() => {})
    api.getRefreshInterval().then(data => {
      setRefreshInterval(String(data.interval_min ?? ''))
      setRefreshChoices(data.choices || [])
    }).catch(() => {})
    api.getLayout().then(data => {
      setDisplay(data)
      setCharPerRow(data.char_per_row > 0 ? String(data.char_per_row) : '')
      setRowAlign(data.row_align || 'right')
      setModuleCount(data.module_count ?? null)
    }).catch(() => {})
    api.getLayouts().then(data => {
      setLayoutRows((data.layouts || []).map(l => ({ name: l.name, template: l.template, align: l.align || 'left' })))
      setActiveLayout(data.active_layout || '')
    }).catch(() => {})
    api.getLayoutFields().then(data => setLayoutFields(data.fields || [])).catch(() => {})
    api.state().then(data => setClaudeConfigured(!!data.claude_configured)).catch(() => {})
  }, [])

  async function saveWifi(e) {
    e.preventDefault()
    if (!ssid) return
    setBusy(true)
    setStatus('Saving WiFi and rebooting...')
    try { await api.saveWifi(ssid, password) }
    catch { setStatus('Saved. Device rebooting...') }
    finally { setBusy(false) }
  }

  async function saveKey(e) {
    e.preventDefault()
    if (!apiKey) return
    setBusy(true)
    try {
      const r = await api.saveApiKey(apiKey)
      setStatus(r.ok ? 'API key saved.' : r.error || 'Error.')
      if (r.ok) { setApiKey(''); setClaudeConfigured(true) }
    } finally { setBusy(false) }
  }

  async function saveTimezone(e) {
    e.preventDefault()
    if (!selectedZone) return
    setBusy(true)
    try {
      const r = await api.saveTimezone(selectedZone)
      setStatus(r.ok ? 'Timezone saved.' : r.error || 'Error.')
    } finally { setBusy(false) }
  }

  async function saveLocation(e) {
    e.preventDefault()
    const latValue = parseFloat(lat)
    const lonValue = parseFloat(lon)
    if (Number.isNaN(latValue) || Number.isNaN(lonValue)) return
    setBusy(true)
    try {
      const r = await api.saveLocation(latValue, lonValue)
      setStatus(r.ok ? 'Location saved.' : r.error || 'Error.')
      if (r.ok) setLocationSource('saved')
    } finally { setBusy(false) }
  }

  async function detectLocation() {
    setBusy(true)
    try {
      const r = await api.detectLocation()
      if (r.ok) {
        setLat(String(r.lat))
        setLon(String(r.lon))
        setStatus('Approximate location detected. Check it, then SAVE LOCATION to keep it.')
      } else {
        setStatus(r.error || 'Error.')
      }
    } catch {
      setStatus('Could not detect location.')
    } finally { setBusy(false) }
  }

  async function saveMaxConcurrent(e) {
    e.preventDefault()
    const value = parseInt(maxConcurrent, 10)
    if (!value || value < 1) return
    setBusy(true)
    try {
      const r = await api.setMaxConcurrentModules(value)
      setStatus(r.ok ? 'Max concurrent modules saved.' : r.error || 'Error.')
    } finally { setBusy(false) }
  }

  async function saveRefreshInterval(e) {
    e.preventDefault()
    const value = parseInt(refreshInterval, 10)
    if (!value) return
    setBusy(true)
    try {
      const r = await api.setRefreshInterval(value)
      setStatus(r.ok ? 'Refresh interval saved.' : r.error || 'Error.')
    } finally { setBusy(false) }
  }

  async function saveLayout(e) {
    e.preventDefault()
    const value = charPerRow.trim() === '' ? -1 : parseInt(charPerRow, 10)
    if (value !== -1 && (!value || value < 1)) return
    setBusy(true)
    try {
      const r = await api.saveLayout({ char_per_row: value, row_align: rowAlign })
      setStatus(r.ok ? 'Rows saved.' : r.error || 'Error.')
      if (r.ok) setDisplay(await api.getLayout())
    } finally { setBusy(false) }
  }

  function updateLayoutRow(index, field, value) {
    setLayoutRows(rows => rows.map((r, i) => i === index ? { ...r, [field]: value } : r))
  }

  function addLayoutRow() {
    setLayoutRows(rows => [...rows, { name: '', template: '', align: 'left' }])
  }

  function removeLayoutRow(index) {
    setLayoutRows(rows => rows.length > 1 ? rows.filter((_, i) => i !== index) : rows)
  }

  async function saveLayouts(e) {
    e.preventDefault()
    setBusy(true)
    try {
      const names = layoutRows.map(r => (r.name || '').trim())
      const active = names.includes(activeLayout) ? activeLayout : undefined
      const r = await api.saveLayouts(layoutRows, active)
      setStatus(r.ok ? 'Layouts saved.' : r.error || 'Error.')
      if (r.ok) {
        const data = await api.getLayouts()
        setLayoutRows((data.layouts || []).map(l => ({ name: l.name, template: l.template, align: l.align || 'left' })))
        setActiveLayout(data.active_layout || '')
      }
    } finally { setBusy(false) }
  }

  async function updateFirmware(e) {
    e.preventDefault()
    if (!firmwareFile) return
    setBusy(true)
    setStatus('Uploading firmware and rebooting...')
    try {
      const r = await api.updateFirmware(firmwareFile)
      setStatus(r.ok ? 'Firmware updated. Device rebooting...' : r.error || 'Error.')
      if (r.ok) setFirmwareFile(null)
    } catch {
      // fetch can lose the race against the device's own reboot
      setStatus('Uploaded. Device rebooting...')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div class="control-page">
      <div class="page-header">
        <a href="#/" class="setup-link" style="margin-top:0;">← BACK</a>
        <span class="page-title">SETUP</span>
      </div>

      <div class="display-card" style="margin-bottom:12px;">
        <div class="field-label">Timezone</div>
        <form onSubmit={saveTimezone}>
          <select
            value={selectedZone}
            onInput={e => setSelectedZone(e.target.value)}
            style="width:100%;margin-bottom:10px;"
          >
            {zones.map(z => (
              <option key={z.name} value={z.name}>
                ({formatOffset(z.offset)}) {z.label}
              </option>
            ))}
          </select>
          <button class="btn" type="submit" disabled={busy || !selectedZone}>
            SAVE TIMEZONE
          </button>
        </form>
      </div>

      <div class="display-card" style="margin-bottom:12px;">
        <div class="field-label">Weather Location</div>
        <form onSubmit={saveLocation}>
          <input
            type="number"
            step="any"
            min="-90"
            max="90"
            placeholder="Latitude"
            value={lat}
            onInput={e => setLat(e.target.value)}
            style="margin-bottom:8px;"
          />
          <input
            type="number"
            step="any"
            min="-180"
            max="180"
            placeholder="Longitude"
            value={lon}
            onInput={e => setLon(e.target.value)}
            style="margin-bottom:8px;"
          />
          <div style="margin-bottom:10px;font-size:0.85em;opacity:0.7;">
            Decimal degrees (e.g. 51.5074, -0.1278). DETECT looks up an approximate location from your internet connection's public IP address.
            {locationSource === 'detected' && ' Currently using a detected location; save one to pin it.'}
          </div>
          <div style="display:flex;gap:8px;">
            <button class="btn" type="submit" disabled={busy || lat === '' || lon === ''}>SAVE LOCATION</button>
            <button class="btn" type="button" onClick={detectLocation} disabled={busy}>DETECT</button>
          </div>
        </form>
      </div>

      <div class="display-card" style="margin-bottom:12px;">
        <div class="field-label">Weather &amp; Sensor Refresh</div>
        <form onSubmit={saveRefreshInterval}>
          <select
            value={refreshInterval}
            onInput={e => setRefreshInterval(e.target.value)}
            style="width:100%;margin-bottom:8px;"
          >
            {refreshChoices.map(m => (
              <option key={m} value={String(m)}>
                {m === 60 ? 'Every hour' : m === 1 ? 'Every minute' : `Every ${m} minutes`}
              </option>
            ))}
          </select>
          <div style="margin-bottom:10px;font-size:0.85em;opacity:0.7;">
            Outdoor weather and the indoor sensor are read on the clock: every 15 minutes means :00, :15, :30 and :45. A reading more than 2 hours old shows as dashes.
          </div>
          <button class="btn" type="submit" disabled={busy || !refreshInterval}>SAVE</button>
        </form>
      </div>

      <div class="display-card" style="margin-bottom:12px;">
        <div class="field-label">Claude API Key</div>
        <div style="margin-bottom:10px;font-size:0.85em;opacity:0.7;">
          Powers Ask Claude. To get a key, sign in to the{' '}
          <a href="https://platform.claude.com/settings/keys" target="_blank" rel="noopener noreferrer" style="color:#f0a500;">Claude Console</a>,
          add credits under Billing, then create a key under API Keys. API usage is billed separately from a Claude.ai subscription.
        </div>
        {claudeConfigured !== null && (
          <div style="margin-bottom:10px;font-size:0.85em;opacity:0.7;">
            {claudeConfigured
              ? 'A key is saved. Enter a new one to replace it.'
              : 'No key saved: Ask Claude is hidden until you add one.'}
          </div>
        )}
        <form onSubmit={saveKey}>
          <input type="password" placeholder={claudeConfigured ? 'sk-ant-... (saved)' : 'sk-ant-...'} value={apiKey} onInput={e => setApiKey(e.target.value)} autocomplete="off" />
          <div style="margin-top:10px;">
            <button class="btn" type="submit" disabled={busy || !apiKey}>SAVE API KEY</button>
          </div>
        </form>
      </div>

      <div class="display-card" style="margin-bottom:12px;">
        <div class="field-label">Max Modules Moving at Once</div>
        <form onSubmit={saveMaxConcurrent}>
          <input
            type="number"
            min="1"
            placeholder="4"
            value={maxConcurrent}
            onInput={e => setMaxConcurrent(e.target.value)}
            style="margin-bottom:8px;"
          />
          <div style="margin-bottom:10px;font-size:0.85em;opacity:0.7;">
            Lower values save power by moving fewer flap motors at the same time, at the cost of slower updates.
          </div>
          <button class="btn" type="submit" disabled={busy || !maxConcurrent}>SAVE</button>
        </form>
      </div>

      <div class="display-card" style="margin-bottom:12px;">
        <div class="field-label">Rows{moduleCount != null ? ` (${moduleCount} modules detected)` : ''}</div>
        <form onSubmit={saveLayout}>
          <div class="field-label">Characters per row</div>
          <input
            type="number"
            min="1"
            placeholder="single row"
            value={charPerRow}
            onInput={e => setCharPerRow(e.target.value)}
            style="margin-bottom:8px;"
          />
          <div style="margin-bottom:10px;font-size:0.85em;opacity:0.7;">
            Leave blank for a single row spanning all modules.
          </div>
          <div class="field-label">Short row position</div>
          <select value={rowAlign} onInput={e => setRowAlign(e.target.value)} style="width:100%;margin-bottom:8px;">
            <option value="left">Left</option>
            <option value="center">Center</option>
            <option value="right">Right</option>
          </select>
          <div style="margin-bottom:10px;font-size:0.85em;opacity:0.7;">
            Extra modules form a new row on top. If that row is shorter, choose where it sits.
          </div>
          <button class="btn" type="submit" disabled={busy}>SAVE</button>
        </form>
      </div>

      <div class="display-card" style="margin-bottom:12px;">
        <div class="field-label">Layouts</div>
        <form onSubmit={saveLayouts}>
          {layoutRows.map((row, i) => (
            <div class="input-row layout-row" style="margin-bottom:8px;" key={i}>
              <input
                type="text"
                placeholder="Name"
                value={row.name}
                onInput={e => updateLayoutRow(i, 'name', e.target.value)}
              />
              <TemplateField
                rows={Math.max(1, display.rows?.length ?? 1)}
                value={row.template}
                onInput={template => updateLayoutRow(i, 'template', template)}
              />
              <select
                value={row.align || 'left'}
                onInput={e => updateLayoutRow(i, 'align', e.target.value)}
                title="Alignment within the display row"
              >
                <option value="left">Left</option>
                <option value="center">Center</option>
                <option value="right">Right</option>
              </select>
              <button type="button" class="btn" disabled={layoutRows.length <= 1} onClick={() => removeLayoutRow(i)}>DEL</button>
              <TemplatePreview
                template={row.template}
                fields={layoutFields}
                rows={display.rows ?? []}
                rowAlign={display.row_align}
                align={row.align || 'left'}
              />
            </div>
          ))}
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:14px;">
            <button type="button" class="btn" onClick={addLayoutRow}>+ ADD LAYOUT</button>
            <button class="btn" type="submit" disabled={busy || layoutRows.length === 0}>SAVE LAYOUTS</button>
          </div>
          <div style="margin-bottom:10px;font-size:0.85em;opacity:0.7;">
            Use {'{field}'} for natural width, {'{field:N}'} to space-pad/truncate, {'{field:0N}'} to zero-pad/truncate.
            Text fills the rows from the top and wraps by itself; press Enter to start the next row.
            Alignment positions the text within each display row when it is shorter than the row.
          </div>
          <FieldReference fields={layoutFields} />
        </form>
      </div>

      <div class="display-card" style="margin-bottom:12px;">
        <div class="field-label">Firmware Update</div>
        <form onSubmit={updateFirmware}>
          <input
            type="file"
            accept=".zip"
            onInput={e => setFirmwareFile(e.target.files[0] || null)}
            style="margin-bottom:10px;"
          />
          <div style="margin-bottom:10px;font-size:0.85em;opacity:0.7;">
            Upload a zip of the built firmware (main.py, app.mpy, tz.mpy, rows.mpy, layout.mpy, reminders.mpy, bme280.mpy, refresh.mpy, dispatch.mpy, index.html, favicon.svg, setup.html, assets/index.js, assets/index.css) with a manifest.json listing them. Leaving one out can stop the device from starting. The device unpacks it onto flash and reboots.
          </div>
          <button class="btn" type="submit" disabled={busy || !firmwareFile}>UPLOAD &amp; REBOOT</button>
        </form>
      </div>

      <div class="display-card">
        <div class="field-label">WiFi Network</div>
        <form onSubmit={saveWifi}>
          <input type="text" placeholder="SSID" value={ssid} onInput={e => setSsid(e.target.value)} style="margin-bottom:8px;" />
          <input type="password" placeholder="Password" value={password} onInput={e => setPassword(e.target.value)} />
          <div style="margin-top:10px;">
            <button class="btn" type="submit" disabled={busy || !ssid}>UPDATE WIFI &amp; REBOOT</button>
          </div>
        </form>
      </div>

      {status && <div class="status-line" style="margin-top:12px;">{status}</div>}
    </div>
  )
}
