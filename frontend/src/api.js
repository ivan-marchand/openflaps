const BASE = ''  // same-origin

async function post(path, body = null, signal = undefined) {
  const res = await fetch(BASE + path, {
    method: 'POST',
    signal,
    headers: body ? { 'Content-Type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined,
  })
  return res.json()
}

export const api = {
  state: () => fetch(BASE + '/api/state').then(r => r.json()),
  // line: 1 is the top row, 0 the full screen.
  // Live typing. Safe to repeat, so it gives up early on a lost connection.
  typeText: ({ text, line }) => post('/api/type', { text, line }, AbortSignal.timeout(5000)),
  setMode: (mode, layoutName) => post('/api/mode', layoutName ? { mode, layout: layoutName } : { mode }),
  home: () => post('/api/home'),
  askClaude: (prompt, line = 0) => post('/api/claude', { prompt, line }),
  saveWifi: (ssid, password) => post('/api/setup/wifi', { ssid, password }),
  saveApiKey: (key) => post('/api/setup/apikey', { key }),
  getTimezone: () => fetch(BASE + '/api/timezone').then(r => r.json()),
  saveTimezone: (zone) => post('/api/setup/timezone', { zone }),
  getLocation: () => fetch(BASE + '/api/location').then(r => r.json()),
  saveLocation: (lat, lon) => post('/api/setup/location', { lat, lon }),
  detectLocation: () => post('/api/location/detect'),
  getMaxConcurrentModules: () => fetch(BASE + '/api/max_concurrent_modules').then(r => r.json()),
  getRefreshInterval: () => fetch(BASE + '/api/refresh_interval').then(r => r.json()),
  setRefreshInterval: (minutes) => post('/api/setup/refresh_interval', { interval_min: minutes }),
  setMaxConcurrentModules: (maxConcurrent) => post('/api/setup/max_concurrent_modules', { max_concurrent: maxConcurrent }),
  getLayout: () => fetch(BASE + '/api/layout').then(r => r.json()),
  // Any of { char_per_row, row_align, reminder_line }; an omitted key keeps its value.
  saveLayout: (settings) => post('/api/setup/layout', settings),
  getLayouts: () => fetch(BASE + '/api/layouts').then(r => r.json()),
  getLayoutFields: () => fetch(BASE + '/api/layout_fields').then(r => r.json()),
  saveLayouts: (layouts, activeLayout) => post('/api/layouts', { layouts, active_layout: activeLayout }),
  getModules: () => fetch(BASE + '/api/modules').then(r => r.json()),
  updateModule: (address, newAddress, speed, offset) =>
    post('/api/modules', { address, new_address: newAddress, speed, offset }),
  identifyModule: (address) => post('/api/modules/identify', { address }),
  powerDownModule: (address) => post('/api/modules/power_down', { address }),
  getReminders: () => fetch(BASE + '/api/reminders').then(r => r.json()),
  createReminder: (reminder) => post('/api/reminders', reminder),
  updateReminder: (id, reminder) => post('/api/reminders/update', { id, ...reminder }),
  deleteReminder: (id) => post('/api/reminders/delete', { id }),
  dismissReminder: (id) => post('/api/reminders/dismiss', id ? { id } : {}),
  updateFirmware: (zipFile) => fetch(BASE + '/api/firmware/update', {
    method: 'POST',
    headers: { 'Content-Type': 'application/zip' },
    body: zipFile,
  }).then(r => r.json()),
}
