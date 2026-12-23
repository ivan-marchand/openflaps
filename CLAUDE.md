# OpenFlaps — Claude Code Instructions

## Project Overview

OpenFlaps is a networked split-flap display system. A Raspberry Pi Pico W hosts a WiFi web interface and communicates via I2C with ATtiny84 slave controllers, each driving a 28BYJ-48 stepper motor to flip individual character flaps.

## Git

- Default branch: `master`
- Never push directly to `master` — always open a PR, unless the user gives explicit permission to push directly.

## Repository Structure

```
firmware/pico/        # MicroPython: HTTP server, I2C master, web UI
firmware/attiny84/    # Arduino C++: I2C slave, stepper motor control
mechanical/stl/       # 3D-printable STL files
mechanical/           # PRINT-GUIDE.md assembly instructions
hardware/pcb/         # Gerbers, BOMs, pick-and-place, schematics, renders: controller (per character), daisy-chain (per 4), pico-controller, pico-connector (optional I²C adapter)
frontend/             # Vite + Preact SPA (source for the web UI)
tools/                # Python utilities: character flap 3MF generator, assembly guide generator, release script (builds to gitignored release/)
```

## Tech Stack

- **Pico firmware:** MicroPython (socket HTTP server, I2C, NTP, WiFi)
- **ATtiny84 firmware:** Arduino C++ (I2C slave, EEPROM, stepper control)
- **Frontend:** Vite + Preact 10 SPA, hash routing, plain CSS
- **Tools:** Python 3 with trimesh, Pillow, scikit-image, numpy

## Frontend

```bash
cd frontend
npm run dev      # local dev server — API calls fail without Pico connected
npm run build    # builds to frontend/dist/
npm test         # node --test: the pure modules (rows.js, liveText.js, template.js)
```

After building, copy assets to firmware:
```bash
cp frontend/dist/index.html firmware/pico/index.html
cp frontend/dist/assets/index.js firmware/pico/assets/index.js
cp frontend/dist/assets/index.css firmware/pico/assets/index.css
```

`npm run build` already does that copy step itself (its `copy` script). Note that
`./firmware/pico/deploy.sh` does **not** build the frontend — it only uploads what is
already in `firmware/pico/` — so run `npm run build` first or the device gets stale UI assets.

**Hash routing:**
- `/#/` — ControlPage (type on the display, ask Claude, pick a layout)
- `/#/setup` — SetupPage (timezone, weather location, Claude API key, WiFi)
- `/#/modules` — ModulesPage (calibrate I2C modules)
- `/#/reminders` — RemindersPage (schedule reminders)

**Typing on the flaps** (`components/FlapInput.jsx`): text and reminders are typed on flaps shaped
like the display, so there is no character count anywhere. An invisible `<textarea>` over the flaps
keeps the focus (phone keyboards, paste, screen readers); the flaps, cursor and selection are drawn
from it. While a phone keyboard is composing a word, the field keeps its raw text (`draft`) and is only
cleaned up on `compositionend`. On a full display, a letter typed at the cursor pushes the rest along and what no longer fits falls off the end;
"The display is full" only shows when there's nothing after the cursor to push off. The editing rules are pure functions in `src/rows.js` (`acceptEdit()`, `caretCell()`,
`indexAt()`, `sanitize()`). Its `CHARSET` must match `DISPLAY_CHARSET` in `app.py`.

**Live typing** (`src/liveText.js`). The Control page shows the display once, and it's also the text field:
tapping a line types over it, straight to the flaps, with no SEND button and no line to select. The line keeps
showing the layout until the first letter. `startEdit()` picks what a tap edits (that line's text, or the
full-screen text as a whole), `typedLines()` turns an edit into one `{line, text}` per changed line: text that
outgrows its line flows onto the ones below, and what they showed comes back when it shrinks again.
`applyTyped()` updates the page without waiting for the Pico; polls sent before the last change are ignored.
`typeQueue()` sends one request at a time, each with a line's whole text, so keystrokes can't arrive out of order
and only the newest text per line is sent. Only Ask Claude has Line / Full screen buttons, for the answer.

**Template preview** (`src/template.js`): SetupPage's Layouts card edits templates in a multi-line box
and shows each one on flaps. `TemplateField` draws a ↵ at each line return on a copy of the text laid over the
box, so the marks are never saved. `previewTemplate()` follows `split_rows()`, `render()` and `align_row()`
in `layout.py`, using the widths and example values from `GET /api/layout_fields`.
Under the preview, it says why the Control page hides a layout: it doesn't fit, or it needs the indoor sensor.

**Frontend API client** (`frontend/src/api.js`):

| Call | Endpoint |
|---|---|
| `api.state()` | `GET /api/state` |
| `api.typeText({ text, line })` | `POST /api/type` |
| `api.setMode(mode, layoutName)` | `POST /api/mode` |
| `api.home()` | `POST /api/home` |
| `api.askClaude(prompt, line)` | `POST /api/claude` |
| `api.saveWifi(ssid, pw)` | `POST /api/setup/wifi` |
| `api.saveApiKey(key)` | `POST /api/setup/apikey` |
| `api.getTimezone()` | `GET /api/timezone` |
| `api.saveTimezone(zone)` | `POST /api/setup/timezone` |
| `api.getLocation()` | `GET /api/location` |
| `api.saveLocation(lat, lon)` | `POST /api/setup/location` |
| `api.detectLocation()` | `POST /api/location/detect` |
| `api.getModules()` | `GET /api/modules` |
| `api.updateModule(...)` | `POST /api/modules` |
| `api.identifyModule(addr)` | `POST /api/modules/identify` |
| `api.powerDownModule(addr)` | `POST /api/modules/power_down` |
| `api.updateFirmware(zipFile)` | `POST /api/firmware/update` |
| `api.getRefreshInterval()` | `GET /api/refresh_interval` |
| `api.setRefreshInterval(minutes)` | `POST /api/setup/refresh_interval` |
| `api.getMaxConcurrentModules()` | `GET /api/max_concurrent_modules` |
| `api.setMaxConcurrentModules(maxConcurrent)` | `POST /api/setup/max_concurrent_modules` |
| `api.getLayout()` | `GET /api/layout` |
| `api.saveLayout({ char_per_row, row_align, reminder_line })` | `POST /api/setup/layout` |
| `api.getLayouts()` | `GET /api/layouts` |
| `api.saveLayouts(layouts, activeLayout)` | `POST /api/layouts` |
| `api.getLayoutFields()` | `GET /api/layout_fields` |
| `api.getReminders()` | `GET /api/reminders` |
| `api.createReminder(r)` | `POST /api/reminders` |
| `api.updateReminder(id, r)` | `POST /api/reminders/update` |
| `api.deleteReminder(id)` | `POST /api/reminders/delete` |
| `api.dismissReminder(id?)` | `POST /api/reminders/dismiss` |

## Key Files

- `firmware/pico/app.py` — Main Pico controller (HTTP server, I2C master, display logic). Shipped precompiled as `app.mpy` (see Deploying to Pico)
- `firmware/pico/main.py` — Boot stub: removes any `.py` that has a `.mpy` next to it, then `import app`
- `firmware/pico/rows.py` — Pure row geometry and text placement: `geometry()` (row lengths, top first), `wrap()` (word wrapping, mirrored by `frontend/src/rows.js`), `place()`, `fit_words()`; host-tested in `firmware/pico/test/`
- `firmware/pico/layout.py` — Layout template engine: field registry, `parse_template()`, `split_rows()`, `render()`, `align_row()`, `required_width()`, `uses_weather()`, `available()`, `field_catalog()` (see Display Modes below)
- `firmware/pico/reminders.py` — Pure reminder scheduling (calendar maths on local epoch seconds, `latest_occurrence()`, `next_occurrence()`, `active()`, `finished()`, `validate()`); host-tested in `firmware/pico/test/`
- `firmware/pico/refresh.py` — Clock-aligned refresh schedule and 2 h expiry for weather/sensor readings (`slot()`, `Source`); host-tested in `firmware/pico/test/`
- `firmware/pico/dispatch.py` — `Dispatcher.settle()`: moves the flaps to the wanted content, a few modules at a time, and redirects them when it changes on the way; host-tested in `firmware/pico/test/`
- `firmware/pico/bme280.py` — BME280 indoor sensor driver (I2C1, GP2/GP3); pure compensation functions + `BME280(i2c).read()`; host-tested in `firmware/pico/test/`
- `firmware/pico/tz.py` — Timezone table with DST rules (~35 zones), `get_offset()`, `zone_list()`. Rule hours are local wall-clock time (in the offset before the change); transitions use `reminders.py`'s calendar maths, not `time.mktime()`; host-tested in `firmware/pico/test/`
- `firmware/pico/deploy.sh` — Deploys all firmware files to Pico via `mpremote` (USB) or `POST /api/firmware/update` (`--ota [host]`)
- `firmware/pico/index.html` — Built Preact SPA (served to browser)
- `firmware/pico/setup.html` — AP provisioning page (served when no WiFi config)
- `firmware/attiny84/split_flap_display_async/split_flap_display_async.ino` — Motor controller

## Configuration (Pico)

Config is stored in JSON files on Pico flash — all are gitignored:
- `wifi_config.json` — `{"ssid": "...", "password": "..."}`
- `api_config.json` — `{"key": "sk-ant-..."}` — Claude API key
- `timezone_config.json` — `{"zone": "America/New_York"}` — IANA timezone name
- `location_config.json` — `{"lat": 51.5074, "lon": -0.1278}` — weather location in decimal degrees (lat in [-90, 90], lon in [-180, 180]), set via SetupPage's "Weather Location" card (`POST /api/setup/location`). Deliberately not hardcoded in the repo. When absent, `get_weather()` falls back to an approximate location from the public IP (`detect_location()`, ip-api.com's free plain-HTTP endpoint), looked up once per boot and kept in memory only (`detected_location`, never saved; retried on the next weather refresh if it fails — weather fields show dashes meanwhile). `GET /api/location` returns the effective `lat`/`lon` plus `source` (`"saved"`, `"detected"` or `null`). The card's DETECT button calls `POST /api/location/detect`, which returns a fresh lookup without saving it, so the user reviews it before pressing Save. Saving a new location resets `last_weather_update` so the next tick refetches.
- `refresh_config.json` — `{"interval_min": 15}` — minutes between outdoor weather and indoor sensor reads, one of `refresh.INTERVALS` (1/5/10/15/30/60, default 15). Set via SetupPage's "Weather & Sensor Refresh" card (`POST /api/setup/refresh_interval`; `GET /api/refresh_interval` also returns the `choices`). Saving it re-reads both sources on the next tick.
- `max_concurrent_modules_config.json` — `{"max_concurrent": 4}` — max modules allowed to move simultaneously. Renamed from `energy_config.json`; `load_max_concurrent()` migrates an existing device's old file to the new name on first boot after the rename, then deletes the old one.
- `layout_config.json` — `{"char_per_row": -1, "row_align": "right", "reminder_line": 0, "layouts": [{"name": "Clock", "template": "{hours:02}{minutes:02}", "align": "left"}], "active_layout": "Clock"}` — `char_per_row`: modules per physical row (`-1` = single row spanning every detected module); `row_align`: where a shorter top row physically sits (`left`/`center`/`right`, default `right`; only affects the preview and the reported offsets); `reminder_line`: the line every reminder shows on (`0`, the default, is the full screen); `layouts`: the named template catalog (always ≥1 entry; `align` is `left`/`center`/`right`, and a missing or unrecognized value means `left`); `active_layout`: which one is currently live (always names an entry in `layouts`)
- `reminders_config.json` — `{"reminders": [{"id": "r3", "text": "DR APPT 10AM", "repeat": "once", "start_date": "2026-09-30", "time": "09:30", "duration": 45, "expires": null, "dismissed": null}], "next_id": 4}` — scheduled reminders (max 20). `repeat` is `once`/`daily`/`weekly` (+ `weekdays`, 0 = Mon)/`monthly`/`yearly`; times are device-local; `duration` minutes or `null` (until dismissed / next occurrence / expiry); `expires` `YYYY-MM-DD HH:MM` or `null`; `dismissed` is Pico-internal (the dismissed occurrence's start). Finished reminders (expired, or a `once` that ended/was dismissed) are deleted automatically.

Constants in `app.py`:
- `BASE_ADDR = 0x11` — First I2C device address (0x10 is reserved for pairing mode). Modules are wired right-to-left, so `BASE_ADDR` is the rightmost character and address increases leftward.
- `AP_SSID = "OpenFlap-Setup"`, `AP_PASSWORD = "openflap1"` — AP mode credentials
- `MDNS_HOSTNAME = "openflaps"` — device is reachable at `http://openflaps.local/` once on WiFi
- NTP re-syncs every 3600 seconds

## mDNS

`openflaps.local` resolution comes entirely from MicroPython's own built-in mDNS
responder (rp2 port, lwIP-backed) — there is no custom responder code in this repo.
`connect_wifi()` calls `network.hostname(MDNS_HOSTNAME)` before `wlan.connect()`;
that alone is what makes the built-in responder come up and answer for
`openflaps.local` once WiFi connects. Requires MicroPython **v1.25.0+** — the rp2
port's mDNS was previously initialized but never actually attached to the WiFi
interface (fixed in [micropython#17057](https://github.com/micropython/micropython/pull/17057)),
so it silently did nothing on older builds. An earlier version of this project
shipped a hand-rolled UDP responder (`firmware/pico/mdns.py`, bound directly to
`224.0.0.251:5353`) before this native support was verified working; it was removed
because it crashed boot outright (`OSError: [Errno 98] EADDRINUSE` binding a port
the built-in responder already held) rather than just being redundant.

## Concurrency (`mutation_lock`)

`app.py`'s HTTP server runs on `uasyncio`, so multiple requests (plus the
background `tick_loop`) interleave at every `await`. A single module-level
`mutation_lock` (`asyncio.Lock`) serializes the parts that can't tolerate that.
Any new route or background task must preserve these invariants:

- **Every I2C bus operation** — reads (`i2c.scan()`, `i2c.readfrom()`,
  `get_module_addresses()`) as well as writes — **and every persistent
  config-file write** must happen inside `async with mutation_lock:`. An
  interleaved read landing inside the ATtiny's documented 20 ms single-slot
  buffer window can drop a legitimate command. This applies to the module
  bus (I2C0) only — the indoor BME280 lives on I2C1, a separate bus, and
  `read_sensor()` is fully synchronous (no `await`), so its transactions
  can't interleave with anything and don't need the lock.
- **The lock is non-reentrant.** Never acquire it from code that may already
  hold it in the same task — in particular, do not add an acquisition inside
  `get_module_addresses()` itself, since `refresh_display()` calls it from within
  its own locked section. Lock the external call sites instead.
- **Never hold it across a slow or unbounded wait**, especially a network call
  (`call_claude()`, `get_weather()`). Acquire it around the actual
  I2C/config-write critical section only, as late and as briefly as possible.
  The one intentional exception is `POST /api/firmware/update`, which holds
  it across the whole upload — acceptable because the device reboots
  afterward regardless, so nothing else needs to run concurrently with it.
- **Status polls must not take it at all.** `GET /api/state` and
  `GET /api/layout` read in-memory state only; `module_count` comes from the
  `cached_module_count` global that `update_led()` refreshes (under the lock)
  every `LED_I2C_RECHECK_INTERVAL`. That makes it up to 5 s stale, which is the
  accepted tradeoff — the alternative is a health check that stalls for the
  several seconds a display dispatch takes.

## Display Modes

| Mode constant | Value | Behaviour |
|---|---|---|
| `MODE_LAYOUT` | `"layout"` | Renders the active named layout's template, auto-updating (time/date fields every minute, weather/sensor on the clock-aligned refresh interval) |
| `MODE_TEXT` | `"text"` | Shows user text or Claude response, static |
| `MODE_REMINDER` | `"reminder"` | A reminder has taken the full screen; the base underneath comes back when it ends. Only reported by `GET /api/state`, never stored in `mode` |

`MODE_LAYOUT` replaced the old fixed `MODE_TIME`/`MODE_TEMP` modes with a
user-configurable template system. A **layout** is a `{name, template}`
pair (SetupPage's "Layouts" card manages the catalog; ControlPage's
dropdown picks which one is live — see `layout_config.json` above).
`app.py`'s `refresh_display()` computes the current
timezone-adjusted `time.localtime()` tuple and the last-known outdoor
weather dict (`get_weather()`, one open-meteo `current=` request), then calls `layout.render()` to produce the display string
and per-character energize mask; `tick()` calls it whenever the minute
changes or (for a template using a weather field) the refresh
interval elapses.

**Template syntax** (`firmware/pico/layout.py`): a template mixes literal
characters with `{field}` placeholders.
- `{field}` — natural width, no padding (e.g. `hours12` renders `"1"` or
  `"12"`).
- `{field:N}` — space-padded/truncated to width `N`.
- `{field:0N}` — zero-padded/truncated to width `N` (leading `0` in the
  width digits selects zero-padding).

Numeric fields truncate by keeping the rightmost digits when narrower
than the natural value; text fields keep the leftmost characters. That's right
for `{year:2}`, but it would show a wrong number for a measurement (-15 °C
as `-5`, 100 % as `00`, 1013 hPa as `013`). So the outdoor measurement fields
and `pressure_hpa` have a minimum width equal to their maximum. Indoor
temperature and humidity keep a minimum of 2, since indoors never reaches 100
or goes below -9. A layout saved under the older, lower minimums is widened
to the new minimum when the layouts load (`layout.widen_template()` in
`load_layouts()`, e.g. `{humidity:2}` → `{humidity:3}`, keeping zero-padding),
and the result is written back once, so no saved layout stops loading.

| Field | Meaning | Min explicit width | Max natural width |
|---|---|---|---|
| `month` | 1-12 | 2 | 2 |
| `month_name` | `JAN`..`DEC` (no zero-pad) | 3 | 3 |
| `day` | 1-31 | 2 | 2 |
| `year` | full year; width must be `2` or `4` (omitted = 4) | 2 | 4 |
| `hours` | 0-23 | 2 | 2 |
| `hours12` | 1-12 | 2 | 2 |
| `minutes` | 0-59 | 2 | 2 |
| `ampm` | `"AM"`/`"PM"` (no zero-pad) | 2 | 2 |
| `weekday` | `MON`..`SUN` (no zero-pad) | 3 | 3 |
| `temperature_f` | outdoor °F | 3 | 3 |
| `temperature_c` | outdoor °C | 3 | 3 |
| `humidity` | outdoor relative humidity, 0-100 | 3 | 3 |
| `wind_mph` | wind speed, mph | 3 | 3 |
| `wind_kmh` | wind speed, km/h | 3 | 3 |
| `wind_deg` | wind direction in degrees, 0-359 | 3 | 3 |
| `wind_dir` | 16-point compass (`N`, `NNE`, .. `NNW`; no zero-pad) | 2 | 3 |
| `condition` | WMO weather code as text: `CLR`, `PCLD`, `CLD`, `FOG`, `DRZL`, `ICE`, `RAIN`, `SNOW`, `SHWR`, `TSTM` (no zero-pad) | 3 | 4 |
| `indoor_temp_f` | indoor °F (BME280) | 2 | 3 |
| `indoor_temp_c` | indoor °C (BME280) | 2 | 3 |
| `indoor_humidity` | indoor relative humidity (BME280) | 2 | 3 |
| `pressure_hpa` | barometric pressure, hPa (BME280) | 4 | 4 |

The weather fields (`temperature_*` through `condition`) all come from the
same `get_weather()` fetch, which returns a dict of raw readings
(`temp_c`, `humidity`, `code`, `wind_kmh`, `wind_deg`); each field derives
its value from that dict.

**Refresh schedule and expiry** (`firmware/pico/refresh.py`). Weather and the
sensor are read on the clock, not every N seconds from the last read: local
minutes are split into slots of `refresh_interval` minutes (`refresh_config.json`),
all dividing an hour, so 15 means :00, :15, :30 and :45 in device-local time.
Each source (`weather_src`, `sensor_src`, a `refresh.Source`) is read once per
slot, only while the active template uses it. A failed read retries once a
minute until one succeeds in that slot. The first read happens as soon as a
layout needs the source, so nothing waits a whole interval for its first value;
saving a new location (weather) or interval (both) forces a read on the next
tick. Between reads the measurement fields hold still while the time fields keep
updating every minute. A reading older than `refresh.MAX_AGE_MS` (2 h, measured
with `time.ticks_ms()`/`ticks_diff` so an NTP clock jump can't change its age)
is dropped, and its fields render as dashes. `tick()` re-renders as soon as
that happens rather than waiting for the next slot. open-meteo publishes on the
quarter hour, so a fetch right at :15 may still return the previous value for one
more interval; that's accepted rather than adding an offset.

**Indoor sensor.** The `indoor_temp_f`/`indoor_temp_c`/`indoor_humidity`/
`pressure_hpa` fields come from a BME280 on I2C1 (GP2 SDA / GP3 SCL,
physical pins 4/5), address `0x76` or `0x77`, detected once at boot (not
retried) and read on the refresh schedule above, but only when the
active template actually uses a sensor field. The read happens outside
`mutation_lock` since I2C1 is a separate bus from the module chain on I2C0.
If no sensor was detected, or a reading has never succeeded, every sensor
field renders as dashes the same way weather fields do; a failed/implausible
read afterward keeps showing the last good values until they are 2 h old (see
the refresh schedule above).

The sensor is optional and auto-detected: nothing is configured. Whether it was
found at boot is reported as `temp_sensor_present` by `GET /api/state` and
`GET /api/layout`. Without it, `tick()` never schedules a sensor refresh, `GET
/api/layouts` marks every layout using a sensor field `available: false`
(`layout.available(tokens, layout_sources())`), and ControlPage's dropdown
hides those layouts. That's display-only filtering, like `required_width`:
saving such a layout is still allowed, and one that is already active keeps
rendering dashes. `layout_sources()` in `app.py` is the single place
that decides which field sources exist on this device (`time`, `weather`, plus
`sensor` when detected). A future sensor gets its own `source` and its own
`*_present` flag.

`GET /api/layout_fields` returns `layout.field_catalog()`: every template
field in display order (`layout.FIELD_NAMES`, an explicit tuple because
MicroPython dicts aren't ordered) with `source`, `min_width`, `max_width`,
`widths` (the only widths allowed, or `null`), `zero_pad` (whether it can be zero-padded),
`available`, and an `example` rendered at natural width from current data.
The example is dashes when that data is missing, and `null` when the field
is unavailable. Weather and the sensor are normally read only while a layout
uses them, so the endpoint fetches whichever has never been read: one
open-meteo request (outside `mutation_lock`, since it doesn't touch I2C) and
one sensor read. SetupPage's Layouts card builds its field reference from
this endpoint instead of hardcoding it. The reference shows each example as
miniature flaps, says "no data yet" for dashes, and adds a group note when
the sensor is missing.

A width below a field's minimum or above `MAX_WIDTH` (120), a zero-pad flag on `ampm`/`weekday`, or
a `year` width other than 2/4 are all rejected at save time (`POST
/api/layouts`) with a descriptive error. `parseWidth()` in `template.js` makes the same checks for the preview.

`layout.split_rows(tokens, lengths)` divides a template over the display's
rows with the same wrapping rules as text (see Rows below), except that the
breaks come from each field's **maximum** width, so a layout doesn't jump
between rows when a value gets shorter or longer, and a field (with anything
attached to it) is never split. It also returns whether the template fits:
`GET /api/layouts` reports that as `fits`, and ControlPage's dropdown hides
layouts that don't. That's display-only filtering, not enforced at save time;
an active layout that doesn't fit puts its lines on successive rows, cut at
the row's edge. `required_width` (the total worst-case length) is still
returned per layout.

If the outdoor weather has never been successfully fetched, or the last
good reading is more than 2 h old, every weather field renders as dashes
filling its width (or `"---"` if no width given) instead of blocking the rest
of the template; a later failed refetch keeps showing the last known values
until they reach that age. A single reading the API
omits, or a weather code with no text mapping, renders as dashes the same
way.

**Alignment.** Each layout has an `align` of `left` (default), `center` or
`right`, set per layout on SetupPage's "Layouts" card and via the
`align` key on `POST /api/layouts` (an unrecognized value is rejected at
save time). It positions each rendered row's text within its physical row
(`layout.align_row()`); centering an odd gap puts the extra space on the
right, and the `keep_energized` mask shifts with the text. Natural width
fields (`{hours12}`, `{day}`) are what make alignment visible, since a field
padded with `{field:N}` already fills its width with spaces. Only layouts are
aligned; text set by the user, Claude responses and reminders are always
left-aligned in their row. Not to be confused with `row_align`, which says
where a short row physically sits.

**Reminders.** `tick()` calls `evaluate_reminders()` once per minute, when the minute changes (immediately when `reminders_dirty`) — reminder times, durations and expiries are whole minutes, so every start/end lands on a minute boundary — only after the first successful NTP sync. It is stateless: `reminders.active()` picks the active reminder whose occurrence started most recently, so overlapping reminders fall back naturally. The result goes in `shown_reminder`; the base (`mode`, `base_text`) is never overwritten, so it simply reappears when nothing is active any more. New content dismisses a showing reminder only if it covers it (`dismiss_showing_reminders(line)`, `rows.replaces()`): full-screen text always does, text on a line does if the reminder is on that line or full screen, and switching layouts does if it is full screen. Dismissing covers every active occurrence, so another one doesn't pop up in its place. Reminder text is static and left-aligned. All reminder times use `reminders.to_ts()` on `time.localtime()` fields rather than `time.mktime()`, whose epoch differs between MicroPython and CPython. When a Claude request fails, `POST /api/claude` leaves the display (and any showing reminder) untouched and returns an error instead (see Claude API Integration). A reminder that fires while a Claude request is in flight is dismissed once the request succeeds and the response arrives (the explicit action wins).

**Rows.** Display width is auto-detected: `get_module_addresses()` walks `i2c.scan()` results from `BASE_ADDR` upward to find the contiguous module count (also returned as `module_count` by `GET /api/state` / `GET /api/layout`; nothing is hardcoded). `char_per_row` splits those modules into physical rows; `-1` (default) keeps one row. **Line 1 is the top row.** The bottom row holds the lowest addresses and is always full; modules added later form the row above it, the only one that can be shorter. Both endpoints describe the result as `rows: [{"line", "length", "offset"}]`, top first, where `offset` is the number of empty columns left of the row given `row_align`. 24 modules at 16 per row, right-aligned, is 8 characters (offset 8) over 16 (offset 0).

`dispatcher.settle()` (`dispatch.py`) takes the whole display in reading order, already laid out. Modules are chained right to left and then upward, so reading order is simply the highest address down to the lowest, however the rows are split. Modules are dispatched in that order, like natural writing.

`refresh_display()` is the only way content reaches the flaps after boot: it refreshes weather/sensor readings if the visible layout needs them (outside the lock), then under `mutation_lock` reads the module count, builds every row from the current state (`mode`, `base_text`, `line_texts`, `shown_reminder`, combined by `rows.compose()`), sets `last_text` and dispatches. Change the state first, then call it; never call it with the lock held.

**Live typing** (`POST /api/type`, `{"text", "line"}`) sends the whole text typed so far. It changes the state, answers at once and leaves the moving to `tick()` (`redisplay_pending`). With an empty `text` the line text goes, or for the full screen the layout comes back; without a `text` key it's a `400`. Any route answers `400` to a body that was cut off. There is a single writer: `settle()` runs under `mutation_lock` until every flap is right, and reads the state again whenever `dispatcher.changed` is set, so it always works towards the newest text. A module that is still moving just gets a new `D` (the ATtiny accepts one while homing or moving). Anything that changes the content sets `dispatcher.changed` (`refresh_display()` does it), so flaps never finish old content first. `GET /api/state` also returns `base_text`, the full-screen text as typed (`null` under a layout), which the web UI edits. A reminder that comes due while someone is typing shows once the flaps stop.

**Layers.** Each row shows the top one of: the reminder, then `line_texts`, then the base (the active layout, or full-screen text). A **line text** is text sent with `"line": n` to `POST /api/text`, `/api/type` or `/api/claude`: it covers only that row, the layout keeps updating on the others, and it stays until `POST /api/text/clear` (`{"line": n}`, or no line for all) or full-screen text. It must fit its row, can't contain `\n`, and isn't saved across reboots. In the API a line is a 1-based row number, and `0` or an omitted line is the full screen; on a one-row display line 1 is the full screen, and line texts left from when it had more rows aren't shown. Line numbers count from the top, so adding a row on top renumbers them.

All reminders use the one `reminder_line` setting (`POST /api/setup/layout`, shown on RemindersPage); deliberately not a per-reminder choice, to keep setting one up simple. A reminder that is too long for that line, has several lines, or whose line no longer exists takes the full screen (`rows.reminder_target()`). `GET /api/state` returns `line_texts` and `reminder.line`.

**ERASE** (`POST /api/home`) makes the base empty full-screen text: line texts go, a showing reminder is dismissed, and the display stays blank until new text, a layout choice or a reminder that comes due. Like any text it isn't saved, so a reboot brings the layout back.

**Wrapping** (`rows.wrap()`). Text fills the rows from the top. `\n` starts a new row, and an empty line leaves one blank. Otherwise words move whole to the next row; spaces at an automatic break aren't shown (other spaces are kept, including trailing ones that fit, since they shift centered and right-aligned layouts), a row too short for the next word stays blank, and only a word longer than the longest row is cut. Text that doesn't fit is refused with a `400` (`rows.fit_error()`) by `POST /api/text` and `/api/reminders`. `frontend/src/rows.js` has the same function for the preview and the flap input; `firmware/pico/test/rows_cases.json` checks both, so change them together.

`settle()` skips re-sending a `D` command to any module whose target `(char, keep_energized)` hasn't changed since the last dispatch (tracked in the module-level `last_displayed_chars` cache). This matters because `request_char_index()` on the ATtiny always re-homes when coils are off, even if the target position equals the current one — so blindly resending an unchanged character to a de-energized module used to force a pointless re-home every time. ERASE clears the cache so that every module re-homes, and `POST /api/modules/power_down` evicts just that module's entry (so a manually powered-down module isn't skipped next time even if its target char is unchanged).

A module that shows up after the Pico has already rendered (powered on later, or plugged in) is picked up by `update_led()`'s periodic bus recheck: it evicts the new address from `last_displayed_chars` and sets `redisplay_pending`, and the next `tick()` redraws with `refresh_display()`. A module that leaves triggers the same redraw, since the rows change shape. The cache makes that cheap — only the new modules get a `D`. Without it, a module that no longer homes itself at boot would sit unhomed and blank until the next render (up to a minute in layout mode, indefinitely in text mode).

## Energy Saving

- By default, each ATtiny84 de-energizes its stepper coils (`PowerManagedStepper.deactivate()`) as soon as it reaches its target position or finishes homing, so idle modules draw no holding current. Because the 28BYJ-48 has no absolute position sensor, de-energized coils mean the rotor can drift under load — so the next `D` (display character) command re-homes first if the coils are off, before moving to the new target.
- The `D` command takes an optional `keep_energized` byte (see protocol table below) so a field that updates frequently (a template's `minutes` field — every 60s) can leave coils powered between updates and skip the re-home each time, since re-homing every minute would be slower, noisier, and wear the limit switch. `layout.render()` leaves it off (default) for every field except `minutes`, and for static text (`MODE_TEXT`, Claude responses) — anything that can sit idle for a long time (or between infrequent changes) benefits most from de-energizing.
- Holding two coils continuously energized indefinitely is real, sustained heating — a 28BYJ-48 driven full-step (see `STEPPERH_SEQ` in `split_flap_controller.h`) always has two windings on at full current with no PWM current-limiting, so a clock-like layout can't just hold every digit energized forever. The flags next to the text are one `keep_energized` bool per character, in reading order. `layout.render()` only holds the **last rendered character of a `minutes` field** — the one digit that changes on every single update, always the ones digit regardless of the field's width/padding style — and even that gets a rest once every 10 minutes, right when it reaches `'9'` rather than `'0'`. Every other field/character (hours, date fields, weather, etc.) is left at `False` and just de-energizes/re-homes normally like any other infrequent update. A template that omits `minutes` entirely gets no special-cased hold at all.
- The rest lands on `'9'`, not `'0'`, because of where the home/limit-switch reference sits relative to `char_set`'s digit order: resting at `'9'` means the next forced re-home (`'9'`→`'0'`) retraces the same ~36-step sweep a direct move would take anyway (9 steps back to the switch + 27 more to `'0'`), so it costs nothing extra. Resting at `'0'` instead would mean the *following* update (`'0'`→`'1'`, normally a single step) pays for a 46-step round trip instead (18 back to the switch, 28 forward to `'1'`) — a wasted detour purely from choosing the wrong digit to rest on.
- A `P` command explicitly de-energizes a module's coils on demand (no-op while it's busy); reachable from the Pico/UI via `POST /api/modules/power_down`.
- Each module's live `energized` state is included in `GET /api/modules`, so the number of currently-energized modules can be used as a rough live estimate of holding-current draw. The ModulesPage shows it per module with a "PWR OFF" button.
- The Pico limits how many modules are allowed to move at the same time, capping peak current draw across the bus. `Dispatcher.settle()` sends up to `max_concurrent_modules` commands at a time, then polls each module's status byte (byte 3) and starts the next queued one as slots free up. A module counts as busy only while it reports status `1`; any fault code (`2` or higher, including codes a future firmware may add) frees its slot, so one stuck module can't hold `mutation_lock` forever. `is_module_busy()` prints a log line when a module reports a fault. All `D` commands go through it — **any new command that starts a move or a homing run must too.**
- **The ATtiny never homes on its own at boot.** Every module powering on together would otherwise home at the same time, bypassing that limit before the Pico is even up. A booted module sits de-energized and unhomed (`setup()` ends with `controller.power_down()`, not `initialize()`), and its first `D` re-homes it first because the coils are off — so the Pico's first render at startup brings the whole display up in throttled batches. That render always happens: `mode` starts as `MODE_LAYOUT`, `minutes` starts as `None` (forcing a render on the first tick), and a missing/invalid layout config falls back to the default `Clock`. Text shorter than the display is space-padded, and a `D ' '` homes a module like any other character. Until then a module simply holds the flap it last showed. Only a pairing-mode long press or an explicit `I` (which the Pico no longer sends) homes a module outside the Pico's throttled dispatch, and both are deliberate, one module at a time.
- **Homing is step-capped.** Each homing phase (`HOME_CLEAR_IF_NEEDED`: the switch is closed at the start and must release; `HOME_SEEK_EDGE`: the switch must close and then release) is limited to `home_step_cap()` = `_number_of_steps * 3 / 2` steps (about 1.5 drum revolutions, 5119 steps), counted separately per phase. A working switch is always found well within that. When a phase hits the cap, `abort_homing()` stops homing, de-energizes the coils, drops any pending `D` move, leaves the position unknown, and sets a sticky "home not found" flag. The module then reports status `2` and is not busy, so `P` works normally. The flag clears only when a later homing run succeeds. A new `D` re-homes first (the coils are off) and `I` re-homes too; both attempts are capped as well. The cause is deliberately not split further: a jammed drum, a broken or disconnected limit switch, or a motor/driver fault can each make the switch never close or never release. Without the cap, a jammed drum or broken switch kept the module stepping forever with its coils energized, and the old Pico waited on it forever.
- `max_concurrent_modules` defaults to `4` and is configurable via `GET /api/max_concurrent_modules` / `POST /api/setup/max_concurrent_modules` (SetupPage "Max Modules Moving at Once"). Lowering it trades display update latency for lower peak power draw.

## ATtiny84 I2C Protocol

- Read: `i2c.readfrom(address, 5)` → `[speed, offset, avg_missed_steps, status, energized]` (`energized` is 1 while coils are powered). `status` (byte 3, `MODULE_STATUS_*` in `split_flap_controller.h`) is:
  - `0` ready;
  - `1` busy (homing or moving to a target);
  - `2` home not found: homing hit its step cap (see Energy Saving). Sticky until a later homing succeeds; busy (`1`) takes precedence while a retry runs.

  Byte 3 used to be a 0/1 busy flag; the response is still 5 bytes. `module_status()` in `attiny_protocol.h` (simulator + host tests) and `request_event()` in the `.ino` both emit it from `controller.status()` and must stay in sync.
- `GET /api/modules` returns, per module, `status` (`"ready"`, `"busy"`, `"home_not_found"`, or `"fault_<n>"` for any other code of 2 or more; `null` if the read failed) alongside the `busy` bool, which is true only for status `1`. The ModulesPage shows a red **NO HOME** marker (tooltip with the likely causes) on a `home_not_found` module. The Pico also remembers every faulted module in memory (`module_faults`, address → code), updated by each status read (dispatch polls, `GET /api/modules`). `update_led()`'s periodic bus recheck re-reads only the flagged modules, so one fixed by hand (e.g. a button press that homes it) drops out within `LED_I2C_RECHECK_INTERVAL`. `GET /api/state` returns them as `module_faults: [{"address", "status"}]` without taking the lock, and ControlPage shows a red warning banner linking to the Modules page while the list is non-empty.
- **No automatic retry.** A faulted module keeps its `last_displayed_chars` entry, so the Pico doesn't resend the same character. It retries (a capped re-home) only when its target character changes, on ERASE, or on a button press. This avoids a 1.5-revolution grind every minute in layout mode; the UI warning is what tells the user it needs attention.
- **Compatibility / upgrade order.** A new Pico with old modules is fully compatible (old firmware only sends 0/1). An old Pico with new modules reads `2` as busy, so a stuck module still freezes the display as before, although the motor itself is protected. Upgrade the Pico first, then re-flash the modules at any pace.
- Write commands (2 bytes, except `D` which takes an optional 3rd byte):

| Byte 0 | Byte 1 | Byte 2 | Action |
|---|---|---|---|
| `I` | `\x00` | — | Initialize / home |
| `D` | `<char>` | `<keep_energized>` (optional, default 0) | Display character. If the coils are currently off, the module re-homes first since position may have drifted, then moves. `keep_energized` nonzero leaves coils powered after the move (skips re-homing next time); 0 (default) de-energizes once idle. |
| `P` | `\x00` | — | De-energize coils now. No-op if the module is currently homing or moving. |
| `S` | `<speed>` | — | Set speed (saved to EEPROM) |
| `O` | `<offset>` | — | Set offset (saved to EEPROM) |
| `C` | `<addr>` | — | Change I2C address (saved to EEPROM) |
| `A` | `\x00` | — | Display address character |

**Critical:** Wait 20 ms between writes — ATtiny has a single-slot message buffer and `EEPROM.write` blocks ~3.3 ms.

Character set (45 chars): ` ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.,:-!?/°`

## Physical Button (per module)

Each ATtiny84 module has a physical button (`BUTTON_PIN`), independent of I2C/the Pico:
- **Short press (paired module)** — advances that module one character forward through `char_set` (`next_char()`), wrapping at the end. Coils stay energized after the step (like `keep_energized`) so repeated presses don't each pay for a re-home; unlike a Pico-driven hold there's no guaranteed follow-up command, so it auto-de-energizes after `BUTTON_IDLE_TIMEOUT_MS` (10s) of inactivity, or immediately once a `D` command from the Pico governs the hold instead. Useful for manually calibrating/testing a single module.
- **Short press (unpaired module, EEPROM address `0xFF`)** — displays `?` (`display_char('?')`) instead of stepping, homing first since the coils are off. It's the on-demand "the electronics work" check for a fresh module, since modules no longer home at boot (see Energy Saving). `apply_short_press()` in `attiny_protocol.h` picks between the two.
- **Long press (3s)** — enters pairing mode: sets the module's I2C address to `0x10` and re-homes as visual confirmation.
- Every homing a press triggers (short press with the coils off, or pairing mode) has the same step cap as a Pico-driven one. On a module in the "home not found" state (status `2`), a press is therefore a capped retry: it clears the fault if the switch is now found, or gives up again after about 1.5 revolutions.

A fresh module (`EEPROM_I2C_ADDRESS` unset, i.e. `0xFF`) does **not** join the I2C bus at boot — it stays off the bus until the user long-presses the button to explicitly enter pairing mode. This keeps multiple newly wired-up modules from all defaulting to the same `0x10` address (and colliding on the bus) before they've been individually assigned a real address. Like any module it does not home at boot — a batch of fresh modules powered together must not all home at once, and it's off the bus so the Pico can't throttle it. Instead a short press shows `?` (a per-module sign of life); entering pairing mode re-homes and displays `P` to show it's ready to be assigned a real address by the Pico. After pairing mode the EEPROM address is `0x10`, so the module counts as paired and short presses step characters again.

## Deploying to Pico

`deploy.sh` supports two transports — USB (default) and WiFi/OTA:

**Precompiled app.** The controller code lives in `app.py` but ships as
bytecode, `app.mpy`; the device's `main.py` is a small stub that imports it.
Compiling ~90 KB of source on the Pico at boot exhausts its heap
(`MemoryError` before any code runs, so the device never reaches WiFi); loading
the ~33 KB `.mpy` doesn't. The smaller modules (`MODULES` in `deploy.sh`) ship
as `.mpy` too: the Pico can compile them, but that fragments its heap (see
Claude API Integration).
A `.py` left on the device wins over its `.mpy`, so `main.py` deletes
the old sources at every boot (the OTA manifest doesn't know files copied over USB).
Both deploy modes first build the `.mpy` files (gitignored; `--build` does only that)
with `mpy-cross`, which must emit the `.mpy` format of the device's MicroPython.
`deploy.sh` pins it (`MPY_CROSS_VERSION`, currently `1.29.0.post2`) and on
first run installs it into its own gitignored venv,
`firmware/pico/.mpy-cross-venv/` (only `python3` needed; reinstalled when the
pin changes). `MPY_CROSS=/path/to/mpy-cross` overrides it. USB deploys read
the Pico's MicroPython version and `.mpy` format before uploading anything:
they stop if the format differs from what `mpy-cross` emits, or if MicroPython
is older than 1.25 (mDNS, see above), and only warn if the version merely
differs from the pin. OTA deploys can't check the device first, so after
upgrading the Pico's MicroPython, bump `MPY_CROSS_VERSION` and deploy over USB
once. Never upload `app.py` to
the device: it would be imported instead of `app.mpy` and hit the same
`MemoryError`. To see a boot traceback, plug in USB and run
`mpremote connect auto exec "import main"`.

```bash
cd firmware/pico
./deploy.sh                  # USB, via mpremote
./deploy.sh --ota [host]     # WiFi, via POST /api/firmware/update (host defaults to openflaps.local)
```

- **USB** finds the Pico on `/dev/cu.usbmodem*` (macOS) or `/dev/ttyACM*` (Linux), uploads
  `main.py`, `app.mpy`, `tz.mpy`, `rows.mpy`, `layout.mpy`, `reminders.mpy`, `bme280.mpy`, `refresh.mpy`, `dispatch.mpy`, `index.html`, `favicon.svg`, `setup.html`,
  `assets/index.js`, `assets/index.css` via `mpremote`, then reboots. Requires `mpremote` (`pip install mpremote`).
- **`--ota [host]`** (host defaults to `openflaps.local` via mDNS) zips those same fourteen
  files (from `firmware/pico/`, so entry names match what the device expects) plus a
  generated `manifest.json` listing them, and POSTs the zip
  to `http://<host>/api/firmware/update` with `curl`; the Pico streams it straight to flash,
  unpacks it, and reboots. Requires `curl` and `zip`. Useful for a Pico that's already
  reachable over WiFi and not physically accessible for USB. The equivalent manual steps,
  if not using the script:

  ```bash
  cd firmware/pico
  ./deploy.sh --build   # compiles the .mpy files
  echo '["main.py","app.mpy","tz.mpy","rows.mpy","layout.mpy","reminders.mpy","bme280.mpy","refresh.mpy","dispatch.mpy","index.html","favicon.svg","setup.html","assets/index.js","assets/index.css"]' > manifest.json
  zip -0 -r update.zip main.py app.mpy tz.mpy rows.mpy layout.mpy reminders.mpy bme280.mpy refresh.mpy dispatch.mpy index.html favicon.svg setup.html assets/index.js assets/index.css manifest.json
  rm manifest.json
  curl -X POST -H "Content-Type: application/zip" --data-binary @update.zip http://<host>/api/firmware/update
  ```

  `-0` (store, no compression) matters here, not just style — see the endpoint notes below.

### `POST /api/firmware/update` (the OTA endpoint itself)

- The zip must contain a `manifest.json` entry: a JSON array of the file paths in that
  update, e.g. `["main.py", "app.mpy", ..., "assets/index.js"]`. `main.py` and `app.mpy` must
  both be in it — the update is rejected otherwise, since a device that boots without either is bricked
  until re-flashed over USB. Every path the manifest lists must also actually be present as
  an entry in the zip, or the whole update is rejected before anything is written.
- Only files named in the manifest are ever written — this is also the path-traversal
  guard (each name is checked for `..`/absolute-path components); anything else in the zip
  (e.g. `__MACOSX/`, `.DS_Store`) is silently skipped.
- After a successful update, the manifest is compared against the previous one (persisted
  on flash as `firmware_manifest.json`, gitignored) and any file present in the old manifest
  but not the new one is deleted — this is how a file dropped from the firmware (e.g. a
  renamed asset) gets cleaned up instead of lingering on flash. That comparison, and the
  deletion, only happen after every file in the new manifest has been written successfully.
- Supports zip entries compressed with `deflate` (method 8, what `zip`
  normally produces) or `stored` (method 0, `zip -0`). Requires a
  MicroPython build with the `deflate` module (stdlib since v1.21).
  "Streamed" entries using a trailing data descriptor (rare; only produced
  when writing to a non-seekable stream) aren't supported.
- **`deploy.sh` packages with `zip -0` (store) deliberately**, not just for
  simplicity: decompressing a `deflate`-compressed entry needs a 32K window
  buffer (`deflate.DeflateIO`'s `wbits=15` — see below) that the Pico W's
  fragmented heap can fail to allocate unpredictably (worked or failed
  depending on uptime/fragmentation in testing), even with every other
  buffer in the unpack path already minimized. Stored entries skip
  `deflate.DeflateIO` entirely, so there's no large allocation at all —
  worth the bigger upload (this file set is ~130 KB stored, well under
  `FIRMWARE_UPDATE_MAX_BYTES`) for updates that
  work deterministically instead of only when the heap happens to be
  unfragmented enough. `deflate` decoding is still fully supported server-side
  for anyone packaging a zip a different way, just not exercised by this
  script.
- Decompression passes `wbits=15` (32K window) to `deflate.DeflateIO` explicitly —
  `RAW` format has no header to infer the window size from, so it otherwise
  defaults to an 8 (256-byte) window, which fails with `OSError EINVAL` on any
  back-reference further back than that (i.e. on any file past a couple hundred
  bytes — `zip` itself uses the full 32K window).
- `deflate.DeflateIO` requires its source to implement MicroPython's native
  C-level stream protocol (checked on first read via `mp_get_stream_raise`,
  which then calls the source's C read function pointer directly, never a
  Python-level `.read()`) — a pure-Python object doesn't qualify, however it
  implements `.read(n)`, and fails with `OSError("stream operation not
  supported")`. `io.BytesIO` does qualify, so `_iter_inflate()` buffers one
  entry's *compressed* bytes there (via `_BoundedReader`, in
  `_ZIP_CHUNK_SIZE` reads) before decompressing — only the larger
  *decompressed* output is streamed out in `_ZIP_CHUNK_SIZE` chunks, so peak
  RAM per file is roughly its compressed size (often well under its
  decompressed size for compressible text/code) plus the 32K deflate window.
- The upload itself is streamed straight to a temporary `firmware_update.zip`
  on flash (gitignored) in fixed-size chunks rather than buffered in RAM, and
  `_scan_zip_entries()` reads each entry's raw bytes from that file on demand
  via `_BoundedReader` rather than upfront (skipping unread remainders with
  `skip_rest()` so the file position stays correct for the next entry --
  `_BoundedReader.read()` also caps an unbounded/no-size-argument call to
  `_ZIP_CHUNK_SIZE`, since callers like the compressed-byte-buffering loop
  above may ask for "everything" and a large single read defeats the point).
  `gc.collect()` runs after each extracted file to reclaim its buffers before
  the next one. The Pico W's free heap is too tight (~264 KB SRAM total,
  shared with the WiFi stack, HTTP server, etc.) to buffer whole large files.
- Capped at `FIRMWARE_UPDATE_MAX_BYTES` (256 KB); not atomic across files —
  if a later entry in the zip fails, files already unpacked from earlier
  entries stay updated. Re-uploading a known-good zip is the recovery path.
- The SetupPage "Firmware Update" card wraps this with a file picker.

## Claude API Integration

- Model: `claude-haiku-4-5`
- Prompt is system-constrained to return exactly `module_count` characters from the display charset (auto-detected, not hardcoded)
- The prompt asks for *at most* `module_count` characters and lists examples from `CLAUDE_EXAMPLES` that fit, since Haiku counts characters poorly
- Response is sanitized by `fit_to_display()`: non-charset characters stripped, then words that don't fit are dropped from the end rather than cut mid-word (a single over-long word is hard-cut), using the display's row lengths (`rows.fit_words()`)
- `GET /api/state` returns `claude_configured` (whether `api_config.json` holds a key). ControlPage hides the Ask Claude field when it's false, and SetupPage's Claude card says whether a key is saved. The key lives only on the Pico's flash, so a replacement board starts without one.
- A failed request never puts anything on the display: `call_claude()` returns `(text, None)` or `(None, error)`, and `POST /api/claude` answers `400` (no key) or `502` (API error or network failure) with `{"ok": false, "error": "..."}`, which ControlPage shows under the field.
- The TLS handshake to `api.anthropic.com` needs one free block of about 16.7 KB and another of 4.4 KB. Free memory isn't the problem (about 95 KB), fragmentation is: by default MicroPython only collects when the heap is full, so long-lived objects get scattered everywhere and the handshake fails with `OSError(12)`, ENOMEM. `gc.threshold(16 * 1024)` at the top of `app.py` prevents that; don't remove it. Measured on the device with the web UI polling, page loads and text changes between requests: 25 of 25 requests succeeded with it, 1 of 15 without. After a change that uses more memory, test Ask Claude that way, not just once after a reboot. `call_claude()` also runs `gc.collect()` right before connecting, collects the response as a list of chunks joined once, and closes the socket in a `finally` so a failed request doesn't leak its TLS buffers.

## Sensitive Files

**Never commit:**
- `firmware/pico/wifi_config.json`
- `firmware/pico/api_config.json`
- `firmware/pico/timezone_config.json`

All three are gitignored.

## No Formal Build System

- Pico: upload via `./firmware/pico/deploy.sh` (USB via `mpremote`, or `--ota [host]` over WiFi)
- ATtiny84: compile/upload via Arduino IDE with ATTinyCore, or `firmware/attiny84/upload.sh` (`arduino-cli`, macOS/Linux/Raspberry Pi; `--setup` once to install the pinned ATTinyCore 1.5.7, then USBasp by default; `--fuses` for a new chip, `--compile-only`, `--read-fuses`). Board options live in its `FQBN`; keep them in sync with `INSTALL-attiny84.md`.
- Frontend: `npm run build` in `frontend/`
- Tools: `python tools/generate_flaps.py`
- Assembly guide: `python tools/generate_assembly_guide.py --character "Character Assembly.3mf"` (plus
  `--four "Daisy Chain.3mf"` / `--pico "Pico Case.3mf"`) regenerates `mechanical/images/`, `mechanical/ASSEMBLY-GUIDE.md` and
  the parts block in `PRINT-GUIDE.md` after an STL or CAD change. The guide follows the assembly video:
  18 steps in 3 parts (1–10 build one character, 11–15 the first block of four with the Pico case, cables and
  pairing, 16–18 more blocks, back covers and end caps), and its step numbers match the video's chapters.
  An optional Part 4 follows: 19 a second row on top (Double Character Attachment Clips, the row-to-row I²C
  cable, bottom row paired first) and 20 the BME280 sensor. Steps 14, 15, 19 and 20 have no CAD figures; a new printed part goes in `PRINTED` in the script, with the steps it's used in. The CAD assembly 3MFs are not in the repo;
  `--no-images` / `--check` need none. Edit `tools/assembly_guide/assembly-guide.md.tmpl` for text; never
  hand-edit `ASSEMBLY-GUIDE.md`. The fan of flaps in the figures shows the real printed characters from
  the 45 flap 3MFs in `mechanical/stl/flaps/` (`tools/generate_flaps.py` output; `--flap-glyphs DIR`
  points it at another set). Photos of a real build sit next to the figures; they are shrunk
  copies in `mechanical/images/photos/`, re-imported with `--photos "path/to/photos"` (full-size originals
  and the step notes live outside the repo, in the design folder's `build-log/`). `--photos` re-saves as
  JPEG, so an animated GIF (step 11's blinking LED) is copied in by hand. The PDF shows a GIF's **last**
  frame (MuPDF), so the loop is ordered to start and end with the LED on.
- Release: `tools/release.sh <version> [--dry-run]` (calendar version `YYYY.MM`, or `YYYY.MM.N` for a
  second one in a month; used verbatim as the tag) builds the **hardware kit**
  `release/<version>/openflaps-<version>.zip` — STLs, flap 3MFs, the two guides as PDFs (`markdown-pdf`,
  pinned with a PyMuPDF version that has an Intel-Mac wheel, in the gitignored `tools/release/.venv/`), `hardware/pcb/`, both licenses, a start-here README
  from `tools/release/README.md.tmpl`, and the catalog photos in `mechanical/images/catalog/` if any — plus
  `release/<version>/catalog/` (the zip and loose STL/3MF/photo files for Thingiverse/Printables). Relative
  links in the PDFs and the PCB README are rewritten to GitHub URLs at the tag (guide-to-guide links point to
  the other PDF). No firmware is built: the kit points to the repo for that. Without `--dry-run`, it needs a
  clean `master` in sync with `origin`, asks for confirmation, then tags, pushes the tag and runs
  `gh release create --repo ivan-marchand/openflaps`. If that stops part-way (push or upload failed), re-running the
  same version finishes it: an existing tag is accepted only when it marks HEAD and has no GitHub release yet. Logic lives in `tools/release/kit.py`; tests: `python3 -m unittest discover -s
  tools/release`.

## Testing & Simulation

- **Pico host unit tests:** `cd firmware/pico && python3 -m unittest discover -s test` — covers the pure `rows.py`, `reminders.py`, `refresh.py` and `dispatch.py` modules (the last with random typing and deleting while flaps move), `tz.py`'s DST transitions, the `bme280.py` driver, the `layout.py` sensor fields, `main.py`'s clean-up and the lists of shipped files (`deploy.sh`, SetupPage) (CPython, no MicroPython needed); `app.py` itself stays manual.
- **ATtiny84 host unit tests:** `cd firmware/attiny84/test-host && python3 -m platformio test -e native`
  (characterization tests + 1 toolchain-harness check, PlatformIO `native`
  env + ArduinoFake + Unity). Covers the extracted headers
  `split_flap_controller.h` (stepper timing, homing state machine,
  `display_char`/`next_char`) and `attiny_protocol.h` (`I/D/S/O/C/A` command
  handling, `module_status` byte layout, `classify_button_press`, `apply_short_press`).
- **ATtiny84 C++11 check:** `firmware/attiny84/check-cxx11.sh` — syntax-checks
  both extracted headers at `-std=gnu++11 -Wall -Wextra -Werror` (what
  ATTinyCore 1.5.2 builds them with). Neither the host suite nor the simulator
  compiles at C++11, so this is the only guard against a newer-standard
  construct creeping into the shared headers.
- **ATtiny84 module simulator:** `firmware/attiny84/sim/` — see
  `firmware/attiny84/sim/INSTALL-sim.md`. Compiles the real controller +
  protocol headers to WebAssembly (`./build.sh` → git-ignored `web/sim.wasm.js`,
  needs `brew install emscripten`) and drives one module from a plain-JS page
  (`cd web && python3 -m http.server 8000`). ABI smoke test: `node test_smoke.mjs`.
  One module only; no USI/Wire byte-level timing.

## CI

`.github/workflows/`:

- **`attiny-host-tests.yml`** — runs the PlatformIO native test suite
  (`firmware/attiny84/test-host/`) on PRs and `master` pushes touching
  `firmware/attiny84/**`.
- **`attiny-sim-build.yml`** — builds the ATtiny84 module simulator to wasm
  (via `mymindstorm/setup-emsdk`) and runs `test_smoke.mjs` against it, on PRs
  and `master` pushes touching `firmware/attiny84/sim/**` or
  `firmware/attiny84/split_flap_display_async/**`. Every run uploads the built
  `web/` directory as a GitHub Actions artifact. On `master` pushes only, it
  also force-publishes `web/` to the `gh-actions` branch (squashed, no
  accumulated history), which GitHub Pages serves at
  https://ivan-marchand.github.io/openflaps/firmware/attiny84/sim/web/ (Pages source: the
  `gh-actions` branch, root; `.nojekyll` keeps Jekyll out of it). The Features
  list in `README.md` links there. Not jsDelivr: it serves GitHub-hosted HTML
  as plain text, so the page wouldn't render.

## Manual Testing (Pico / sketch)

Pico (`firmware/pico/`) and the `.ino` sketch itself have no automated tests —
testing there is manual via the web UI and serial debug output (`mpremote
connect auto repl`), plus an Arduino IDE **Verify** for the sketch. The ATtiny84
control/protocol logic the sketch delegates to is covered by the host suite
above.
