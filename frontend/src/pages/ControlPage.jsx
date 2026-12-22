import { useState, useEffect, useRef } from 'preact/hooks'
import { FlapInput } from '../components/FlapInput'
import { SplitFlapDisplay } from '../components/SplitFlapDisplay'
import { api } from '../api'
import { applyTyped, editedLines, startEdit, typedLines, typeQueue } from '../liveText'
import { oneLine } from '../rows'
import { NO_HOME_HINT, toHex } from '../moduleFaults'
import wordmark from '../assets/wordmark.svg'
import './ControlPage.css'

// Keeps the focus, and the phone keyboard, where they are.
const keepFocus = e => e.preventDefault()

// The display is also the text field: what's typed on it goes straight to the
// flaps (see liveText.js), over the tapped line and the ones it flows onto.
export function ControlPage() {
  const [state, setState] = useState({ mode: '', text: '', status: '', rows: null, row_align: 'right', active_layout: '' })
  const [active, setActive] = useState(null)  // what has the focus: 'type', 'claude' or null
  const [edit, setEdit] = useState(null)      // the text being typed, see startEdit()
  const [claudeLine, setClaudeLine] = useState(0)
  const [claudeInput, setClaudeInput] = useState('')
  const [claudeError, setClaudeError] = useState('')
  const [layouts, setLayouts] = useState([])
  const [busy, setBusy] = useState(false)
  const [lost, setLost] = useState(false)
  const card = useRef(null)
  const changes = useRef(0)  // a poll that left before the last change is out of date
  const queue = useRef(null)
  queue.current ??= typeQueue(api.typeText, { onFail: () => setLost(true) })

  async function poll() {
    const asked = changes.current
    const fresh = await api.state().catch(() => null)
    if (fresh && asked === changes.current && !queue.current.busy()) setState(fresh)
  }

  useEffect(() => {
    poll()
    api.getLayouts().then(data => setLayouts(data.layouts || [])).catch(() => {})
    const interval = setInterval(poll, 1000)
    return () => clearInterval(interval)
  }, [])

  const rows = state.rows ?? []
  const several = rows.length > 1
  // The line may be gone if modules were unplugged.
  const typing = active === 'type' && edit && edit.line <= rows.length ? edit : null
  const claudeTarget = several && claudeLine <= rows.length ? claudeLine : 0
  const answerLines = active !== 'claude' || !several ? [] : claudeTarget ? [claudeTarget] : rows.map(r => r.line)

  // Everything else the page asks for goes after what was typed.
  async function withBusy(fn) {
    setBusy(true)
    try {
      await queue.current.idle()
      changes.current++
      return await fn()
    } finally {
      changes.current++
      setBusy(false)
      poll()
    }
  }

  function send(items) {
    if (!items.length) return
    changes.current++
    setLost(false)
    setState(s => items.reduce(applyTyped, s))
    const sending = queue.current.busy()
    for (const item of items) queue.current.push(item)
    if (!sending) queue.current.idle().then(poll)  // once per burst
  }

  function onText(value) {
    if (!typing) return
    setEdit({ ...typing, value })
    send(typedLines(typing, value, rows))
  }

  function start(line) {
    setActive('type')
    setEdit(startEdit(state, line ?? 1))
  }

  // The caret goes to another line: the same text if it's on it, else that line's.
  function pick(line) {
    if (!typing || editedLines(typing, rows).includes(line)) return true
    setEdit(startEdit(state, line))
    return false
  }

  // Before a tap on the display takes the focus: while asking Claude for one
  // line, it only chooses that line.
  function press(line) {
    if (active !== 'claude' || !claudeTarget) return false
    setClaudeLine(line)
    return true
  }

  function clearLine(line) {
    if (typing) document.activeElement.blur()
    send([{ line, text: '' }])
  }

  function onFocusOut(e) {
    if (card.current.contains(e.relatedTarget)) return
    setActive(null)
    setEdit(null)
  }

  function selectLayout(name) {
    if (!busy && name) withBusy(() => api.setMode('layout', name)).catch(() => {})
  }

  function askClaude() {
    if (busy || !claudeInput) return
    setClaudeError('')
    withBusy(() => api.askClaude(claudeInput, claudeTarget)).then(r => {
      if (!r.ok) return setClaudeError(r.error || 'Claude request failed.')
      setClaudeInput('')
      setClaudeLine(0)
    }).catch(() => setClaudeError("Couldn't reach the display."))
  }

  return (
    <div class="control-page">
      <div class="page-header">
        <img class="wordmark" src={wordmark} alt="OpenFlaps" width="213" height="26" />
        <nav class="page-icons">
          <a href="#/modules" title="Modules" aria-label="Modules">⊞</a>
          <a href="#/reminders" title="Reminders" aria-label="Reminders">◷</a>
          <a href="#/setup" title="Setup" aria-label="Setup">{'⚙\uFE0E'}</a>
        </nav>
      </div>

      {state.module_faults?.length > 0 && (
        <div class="display-card fault-banner" title={NO_HOME_HINT}>
          <span>
            ⚠ {state.module_faults.length === 1 ? 'Module' : 'Modules'}{' '}
            <strong>{state.module_faults.map(f => toHex(f.address)).join(', ')}</strong>{' '}
            {state.module_faults.every(f => f.status === 'home_not_found')
              ? "couldn't find home and powered down. The display may be wrong until it's fixed."
              : 'reported a fault. The display may be wrong until it\'s fixed.'}
          </span>
          <a class="setup-link" style="margin-top:0;" href="#/modules">MODULES</a>
        </div>
      )}

      {state.reminder && (
        <div class="display-card reminder-banner">
          <span>Reminder: <strong>{oneLine(state.reminder.text)}</strong></span>
          <button class="btn" disabled={busy} onClick={() => withBusy(() => api.dismissReminder(state.reminder.id))}>
            DISMISS
          </button>
        </div>
      )}

      <div class="display-card live-card" ref={card} onFocusOut={onFocusOut}>
        {rows.length > 0 ? (
          <div class="live-display">
            <FlapInput
              rows={typing?.line ? rows.slice(typing.line - 1) : rows}
              screen={{
                rows,
                text: state.text,
                first: typing?.line ? typing.line - 1 : 0,
                outlined: answerLines,
                onStart: start,
                onPick: pick,
                onPress: press,
              }}
              align={state.row_align}
              value={typing?.value ?? ''}
              onInput={onText}
              onSubmit={() => document.activeElement.blur()}
              label="Text on the display"
              hint={active ? '' : 'Tap a line to type over it.'}
            />
            <div class="line-clears">
              {several && rows.map(r => (
                <div key={r.line}>
                  {state.line_texts?.some(t => t.line === r.line) && (
                    <button title={`Clear line ${r.line}`} aria-label={`Clear line ${r.line}`} onMouseDown={keepFocus} onClick={() => clearLine(r.line)}>×</button>
                  )}
                </div>
              ))}
            </div>
          </div>
        ) : (
          <>
            <SplitFlapDisplay text={state.text} rows={state.rows} align={state.row_align} />
            {state.rows && <div class="status-line">No modules detected.</div>}
          </>
        )}

        <div class="live-slot">
          {several && active === 'claude' ? (
            <div class="scope" role="group" aria-label="Show the answer on">
              {[...rows.map(r => r.line), 0].map(n => (
                <button
                  key={n}
                  class={n === claudeTarget ? 'on' : ''}
                  aria-pressed={n === claudeTarget}
                  onMouseDown={keepFocus}
                  onClick={() => setClaudeLine(n)}
                >{n ? `Line ${n}` : 'Full screen'}</button>
              ))}
            </div>
          ) : (
            <div class={`status-line${lost ? ' claude-error' : ''}`} role="status">
              {lost ? "Couldn't reach the display." : state.status}
            </div>
          )}
        </div>

        {state.claude_configured && (
          <>
            <div class="input-row ask-row">
              <input
                type="text"
                placeholder="Ask Claude…"
                aria-label="Ask Claude"
                value={claudeInput}
                onFocus={() => { setActive('claude'); setEdit(null) }}
                onInput={e => { setClaudeInput(e.target.value); setClaudeError('') }}
                onKeyDown={e => e.key === 'Enter' && askClaude()}
              />
              <button class="btn" disabled={busy || !claudeInput} onClick={askClaude}>ASK</button>
            </div>
            {claudeError && <div class="char-count claude-error">{claudeError}</div>}
          </>
        )}
      </div>

      <div class="layout-bar">
        <label>
          <span class="field-label">Layout</span>
          <select
            value={state.mode === 'layout' ? state.active_layout : ''}
            disabled={busy}
            onInput={e => selectLayout(e.target.value)}
          >
            <option value="" disabled>Choose…</option>
            {layouts
              .filter(l => l.fits !== false && l.available !== false)
              .map(l => <option key={l.name} value={l.name}>{l.name}</option>)}
          </select>
        </label>
        <button class="btn" disabled={busy} onClick={() => withBusy(api.home).catch(() => {})}>ERASE</button>
      </div>
    </div>
  )
}
