from time import sleep
import time
import gc
# Collect regularly, not only when the heap is full. Otherwise long-lived objects
# end up scattered over the whole heap, and the TLS handshake (Ask Claude) finds
# no gap for its 16 KB buffer although half the heap is free. Set before the
# other imports, which allocate most of what stays.
gc.threshold(16 * 1024)
from machine import I2C, Pin
import network
import ntptime
import socket
import sys
import ujson
import uasyncio as asyncio
import tz
import rows
import layout
import reminders
import bme280
import refresh
import dispatch


# ----------------------------
# CONFIG
# ----------------------------
CONFIG_FILE = "wifi_config.json"
API_CONFIG_FILE = "api_config.json"
TIMEZONE_CONFIG_FILE = "timezone_config.json"
LOCATION_CONFIG_FILE = "location_config.json"
MAX_CONCURRENT_MODULES_CONFIG_FILE = "max_concurrent_modules_config.json"
_LEGACY_ENERGY_CONFIG_FILE = "energy_config.json"  # pre-rename filename; migrated on first load, then removed
LAYOUT_CONFIG_FILE = "layout_config.json"
REFRESH_CONFIG_FILE = "refresh_config.json"

REMINDERS_CONFIG_FILE = "reminders_config.json"

# Must match char_set in firmware/attiny84/split_flap_display_async/split_flap_controller.h.
DISPLAY_CHARSET = " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.,:-!?/\xb0"

DEFAULT_MAX_CONCURRENT_MODULES = 4  # matches display width -> no limiting by default
DEFAULT_CHAR_PER_ROW = -1  # -1 = single row (all modules in one line)
DEFAULT_ROW_ALIGN = "right"  # where a shorter top row sits; modules are chained from the right
DEFAULT_REMINDER_LINE = 0  # 0 = full screen
DEFAULT_LAYOUTS = [{"name": "Clock", "template": "{hours:02}{minutes:02}"}]
DEFAULT_ACTIVE_LAYOUT = "Clock"

# I2C
i2c = I2C(0, freq=100000, scl=Pin(1), sda=Pin(0))
BASE_ADDR = 0x11   # first character module address

# Indoor BME280 on its own controller (I2C1, GP2/GP3 = physical pins 4/5).
# A separate bus from the modules, so reads never take mutation_lock --
# that lock exists to keep module-bus traffic from interleaving.
sensor_i2c = I2C(1, freq=100000, sda=Pin(2), scl=Pin(3))

# Tracks the (char, keep_energized) last actually sent to each address, so
# dispatch.py can skip modules whose target hasn't changed. Resending an
# unchanged char to a de-energized module would otherwise force a pointless
# re-home every time (request_char_index() always re-homes when coils are
# off, even if the target position equals the current one) -- see
# split_flap_controller.h. Cleared by ERASE, so every module re-homes.
last_displayed_chars = {}

# Serializes anything touching the I2C bus (reads and writes -- the bus is a
# single shared physical resource, so even a status *read* must not run
# concurrently with a display *write*) or writing a persistent config file.
# Acquired for the duration of each such operation; a second request that
# needs it simply waits its turn (asyncio.Lock queues FIFO), no busy/409
# error. Declared here (module scope, before any route handler references
# it) rather than inside main(), since handle_request/tick()/
# handle_firmware_update all need to reference the same lock instance.
mutation_lock = asyncio.Lock()

# Onboard status LED. On the Pico W this is actually wired through the
# CYW43 wifi chip rather than a plain GPIO, but MicroPython's Pin("LED", ...)
# abstracts that away so it can be driven like any other output pin.
led = Pin("LED", Pin.OUT)
LED_I2C_RECHECK_INTERVAL = 5   # seconds between background I2C liveness scans
LED_BLINK_SLOW_MS = 500        # WiFi connected, no I2C modules found
LED_BLINK_FAST_MS = 150        # I2C modules found, WiFi not connected

NTP_RETRY_INTERVAL = 300    # seconds between NTP retries on failure
NTP_SYNC_INTERVAL = 3600    # seconds between successful NTP syncs
WIFI_CONNECT_TIMEOUT_S = 30 # seconds to wait for saved WiFi creds to connect
                            # before assuming they're stale (network changed,
                            # password rotated, device moved) and falling
                            # back to AP provisioning

# ----------------------------
# WiFi credential storage (flash filesystem = persistent like EEPROM)
# ----------------------------
def load_wifi_config():
    try:
        with open(CONFIG_FILE, "r") as f:
            cfg = ujson.load(f)
            return cfg.get("ssid", ""), cfg.get("password", "")
    except:
        return "", ""

def save_wifi_config(ssid, password):
    try:
        with open(CONFIG_FILE, "w") as f:
            ujson.dump({"ssid": ssid, "password": password}, f)
        return True
    except Exception as e:
        print("Failed to save config:", e)
        return False

def load_api_key():
    try:
        with open(API_CONFIG_FILE, "r") as f:
            return ujson.load(f).get("key", "")
    except:
        return ""

def save_api_key(key):
    global api_key
    try:
        with open(API_CONFIG_FILE, "w") as f:
            ujson.dump({"key": key}, f)
        api_key = key
        return True
    except Exception as e:
        print("Failed to save API key:", e)
        return False

def load_timezone():
    try:
        with open(TIMEZONE_CONFIG_FILE, "r") as f:
            return ujson.load(f).get("zone", "UTC")
    except:
        return "UTC"

def save_timezone(zone):
    global current_timezone
    try:
        with open(TIMEZONE_CONFIG_FILE, "w") as f:
            ujson.dump({"zone": zone}, f)
        current_timezone = zone
        return True
    except Exception as e:
        print("Failed to save timezone:", e)
        return False

def valid_location(lat, lon):
    # bool is an int subclass; reject it so {"lat": true} isn't taken as 1
    for v in (lat, lon):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return False
    return -90 <= lat <= 90 and -180 <= lon <= 180

def load_location():
    # (lat, lon), or None when no location is saved -- get_weather() then
    # falls back to detect_location().
    try:
        with open(LOCATION_CONFIG_FILE, "r") as f:
            data = ujson.load(f)
        lat, lon = data.get("lat"), data.get("lon")
        if valid_location(lat, lon):
            return (lat, lon)
    except:
        pass
    return None

def save_location(lat, lon):
    global current_location
    try:
        with open(LOCATION_CONFIG_FILE, "w") as f:
            ujson.dump({"lat": lat, "lon": lon}, f)
        current_location = (lat, lon)
        return True
    except Exception as e:
        print("Failed to save location:", e)
        return False

def load_max_concurrent():
    try:
        with open(MAX_CONCURRENT_MODULES_CONFIG_FILE, "r") as f:
            return int(ujson.load(f).get("max_concurrent", DEFAULT_MAX_CONCURRENT_MODULES))
    except Exception:
        pass
    # One-time migration from the pre-rename "energy" config filename, so an
    # already-deployed device doesn't silently lose its saved setting.
    try:
        with open(_LEGACY_ENERGY_CONFIG_FILE, "r") as f:
            value = int(ujson.load(f).get("max_concurrent", DEFAULT_MAX_CONCURRENT_MODULES))
    except Exception:
        return DEFAULT_MAX_CONCURRENT_MODULES
    save_max_concurrent(value)
    try:
        import os
        os.remove(_LEGACY_ENERGY_CONFIG_FILE)
    except Exception:
        pass
    return value

def save_max_concurrent(value):
    global max_concurrent_modules
    try:
        with open(MAX_CONCURRENT_MODULES_CONFIG_FILE, "w") as f:
            ujson.dump({"max_concurrent": value}, f)
        max_concurrent_modules = value
        return True
    except Exception as e:
        print("Failed to save max-concurrent-modules config:", e)
        return False

def _load_layout_config():
    try:
        with open(LAYOUT_CONFIG_FILE, "r") as f:
            return ujson.load(f)
    except:
        return {}

def _save_layout_config(data):
    with open(LAYOUT_CONFIG_FILE, "w") as f:
        ujson.dump(data, f)

def load_char_per_row():
    try:
        return int(_load_layout_config().get("char_per_row", DEFAULT_CHAR_PER_ROW))
    except (TypeError, ValueError):
        return DEFAULT_CHAR_PER_ROW

def load_row_align():
    align = _load_layout_config().get("row_align")
    return align if align in rows.ALIGNS else DEFAULT_ROW_ALIGN

def load_reminder_line():
    line = _load_layout_config().get("reminder_line")
    if isinstance(line, int) and not isinstance(line, bool) and line >= 0:
        return line
    return DEFAULT_REMINDER_LINE

def save_display_config(changes):
    """Persist and apply row settings: any of char_per_row, row_align,
    reminder_line.
    Caller must hold mutation_lock."""
    global char_per_row, row_align, reminder_line
    try:
        data = _load_layout_config()
        data.update(changes)
        _save_layout_config(data)
    except Exception as e:
        print("Failed to save layout config:", e)
        return False
    char_per_row = changes.get("char_per_row", char_per_row)
    row_align = changes.get("row_align", row_align)
    reminder_line = changes.get("reminder_line", reminder_line)
    return True

def load_layouts():
    data = _load_layout_config()
    raw_layouts = data.get("layouts") or DEFAULT_LAYOUTS
    layouts = [
        entry for entry in raw_layouts
        if isinstance(entry, dict)
        and isinstance(entry.get("name"), str) and entry["name"]
        and isinstance(entry.get("template"), str)
    ]
    if not layouts:
        layouts = DEFAULT_LAYOUTS
    names = [entry["name"] for entry in layouts]
    active = data.get("active_layout")
    if active not in names:
        active = names[0]
    # Layouts saved before a field's min_width was raised (e.g. {humidity:2})
    # would now fail to parse and be skipped -- widen them and persist that,
    # once, instead. Runs at boot, before the server starts, so no lock.
    widened = False
    for entry in layouts:
        template = layout.widen_template(entry["template"])
        if template != entry["template"]:
            print("Layout '{}': widened {} -> {}".format(entry["name"], entry["template"], template))
            entry["template"] = template
            widened = True
    if widened and layouts is not DEFAULT_LAYOUTS:
        data["layouts"] = layouts
        data["active_layout"] = active
        try:
            _save_layout_config(data)
        except Exception as e:
            print("Failed to save widened layouts:", e)
    return layouts, active

def save_layouts(layouts, active):
    global current_layouts, active_layout_name
    try:
        data = _load_layout_config()
        data["layouts"] = layouts
        data["active_layout"] = active
        _save_layout_config(data)
        current_layouts = layouts
        active_layout_name = active
        _rebuild_layout_cache()
        return True
    except Exception as e:
        print("Failed to save layout config:", e)
        return False

def save_active_layout(name):
    global active_layout_name
    try:
        data = _load_layout_config()
        data["active_layout"] = name
        _save_layout_config(data)
        active_layout_name = name
        return True
    except Exception as e:
        print("Failed to save layout config:", e)
        return False

def load_reminders():
    """(reminders, next_id). An entry that doesn't parse is dropped (and
    logged) rather than crashing every tick's evaluation -- reminders.sanitize()
    accepts any shape (including a valid-JSON-but-wrong-shape file) and never
    raises, so a malformed reminders_config.json can't block boot / OTA recovery."""
    try:
        with open(REMINDERS_CONFIG_FILE, "r") as f:
            data = ujson.load(f)
    except:
        data = None
    kept, next_id = reminders.sanitize(data)
    raw = data.get("reminders") if isinstance(data, dict) else None
    if isinstance(raw, list) and len(raw) != len(kept):
        print("Dropped {} malformed reminder(s)".format(len(raw) - len(kept)))
    return kept, next_id

def save_reminders():
    """Persist current_reminders. Caller must hold mutation_lock."""
    try:
        with open(REMINDERS_CONFIG_FILE, "w") as f:
            ujson.dump({"reminders": current_reminders, "next_id": reminder_next_id}, f)
        return True
    except Exception as e:
        print("Failed to save reminders:", e)
        return False

def _entry_align(entry):
    # Layouts saved before alignment existed have no "align" key; a
    # hand-edited config could hold anything. Both fall back to left.
    align = entry.get("align")
    return align if align in layout.ALIGNMENTS else "left"

def _rebuild_layout_cache():
    global layout_tokens_cache, layout_required_width_cache, layout_align_cache
    layout_tokens_cache = {}
    layout_required_width_cache = {}
    layout_align_cache = {}
    for entry in current_layouts:
        try:
            tokens = layout.parse_template(entry["template"])
        except ValueError as e:
            print("Skipping invalid layout '{}': {}".format(entry.get("name"), e))
            continue
        layout_tokens_cache[entry["name"]] = tokens
        layout_required_width_cache[entry["name"]] = layout.required_width(tokens)
        layout_align_cache[entry["name"]] = _entry_align(entry)
    if not layout_tokens_cache:
        # Every persisted layout failed to parse -- fall back to the
        # always-valid default so the device still boots with something
        # rather than an empty cache.
        fallback = DEFAULT_LAYOUTS[0]
        tokens = layout.parse_template(fallback["template"])
        layout_tokens_cache[fallback["name"]] = tokens
        layout_required_width_cache[fallback["name"]] = layout.required_width(tokens)
        layout_align_cache[fallback["name"]] = _entry_align(fallback)

# ----------------------------
# HTTP helpers (needed by both provisioning and main server)
# ----------------------------
def url_decode(s):
    out = []
    i = 0
    while i < len(s):
        c = s[i]
        if c == '+':
            out.append(' ')
        elif c == '%' and i + 2 < len(s):
            try:
                out.append(chr(int(s[i+1:i+3], 16)))
                i += 2
            except:
                out.append(c)
        else:
            out.append(c)
        i += 1
    return "".join(out)

def parse_query(path):
    if '?' not in path:
        return path, {}
    route, qs = path.split('?', 1)
    return route, parse_form(qs)

def http_send(conn, body, code="200 OK", content_type="text/html"):
    conn.send("HTTP/1.1 {}\r\n".format(code))
    conn.send("Content-Type: {}\r\n".format(content_type))
    conn.send("Connection: close\r\n\r\n")
    conn.sendall(body)

def read_http_headers(conn, max_bytes=4096):
    # Raw bytes, no decoding -- binary-body endpoints must use this instead of
    # read_http_request(), whose UTF-8 decode would corrupt binary data.
    conn.settimeout(0.25)
    data = b""
    try:
        while len(data) < max_bytes:
            chunk = conn.recv(512)
            if not chunk:
                break
            data += chunk
            if b"\r\n\r\n" in data:
                break
    except OSError:
        pass
    header_bytes, sep, body_bytes = data.partition(b"\r\n\r\n")
    return header_bytes, (body_bytes if sep else b"")

class AsyncConn:
    """Async-stream wrapper exposing the same conn.recv/send/sendall/
    settimeout/close interface the existing HTTP route-dispatch code
    already calls -- so converting handle_request/handle_firmware_update
    to async only needs `await` added at each I/O call site, with zero
    changes to route-matching or response-building logic.
    """
    def __init__(self, reader, writer):
        self.reader = reader
        self.writer = writer
        self._timeout = None

    def settimeout(self, seconds):
        self._timeout = seconds

    async def recv(self, n):
        coro = self.reader.read(n)
        if self._timeout is not None:
            try:
                return await asyncio.wait_for(coro, self._timeout)
            except asyncio.TimeoutError:
                return b""
        return await coro

    async def send(self, data):
        if isinstance(data, str):
            data = data.encode("utf-8")
        self.writer.write(data)
        await self.writer.drain()

    async def sendall(self, data):
        await self.send(data)

    async def close(self):
        self.writer.close()
        try:
            await self.writer.wait_closed()
        except AttributeError:
            pass


async def async_http_send(conn, body, code="200 OK", content_type="text/html"):
    await conn.send("HTTP/1.1 {}\r\n".format(code))
    await conn.send("Content-Type: {}\r\n".format(content_type))
    await conn.send("Connection: close\r\n\r\n")
    await conn.sendall(body)

async def async_http_send_json(conn, data, code="200 OK"):
    body = ujson.dumps(data)
    await conn.send("HTTP/1.1 {}\r\n".format(code))
    await conn.send("Content-Type: application/json\r\n")
    await conn.send("Connection: close\r\n\r\n")
    await conn.sendall(body)

async def async_read_http_headers(conn, max_bytes=4096):
    conn.settimeout(0.25)
    data = b""
    try:
        while len(data) < max_bytes:
            chunk = await conn.recv(512)
            if not chunk:
                break
            data += chunk
            if b"\r\n\r\n" in data:
                break
    except OSError:
        pass
    header_bytes, sep, body_bytes = data.partition(b"\r\n\r\n")
    return header_bytes, (body_bytes if sep else b"")

# Streamed in fixed-size chunks rather than one f.read(), for the same
# reason the OTA unpack path is (see _ZIP_CHUNK_SIZE): a whole-file read
# plus the send-side copy is a large contiguous allocation, and the async
# server can now have several asset fetches (index.html + index.js +
# index.css on a single page load) plus the 1s /api/state poll in flight
# at once, multiplying that peak on a heap that has historically failed
# such allocations unpredictably depending on fragmentation.
_SEND_FILE_CHUNK_SIZE = 512

async def async_http_send_file(conn, filepath):
    ext = filepath.rsplit(".", 1)[-1] if "." in filepath else "txt"
    content_type = MIME_TYPES.get(ext, "text/plain")
    # Only a missing/unopenable file gets the 404 path. Once headers are
    # sent below, a later read failure must NOT try to send a second
    # response -- that would inject a "404 Not Found" string into the
    # middle of an already-committed 200 body (e.g. if a concurrent OTA
    # update replaces/deletes this exact file mid-stream).
    try:
        # "rb" (not "r"): chunked reads need exact byte counts, and
        # conn.send/sendall already accept raw bytes.
        f = open(filepath, "rb")
    except OSError:
        await async_http_send(conn, "Not found", code="404 Not Found", content_type="text/plain")
        return
    with f:
        await conn.send("HTTP/1.1 200 OK\r\n")
        await conn.send("Content-Type: {}\r\n".format(content_type))
        await conn.send("Connection: close\r\n\r\n")
        while True:
            chunk = f.read(_SEND_FILE_CHUNK_SIZE)
            if not chunk:
                break
            await conn.sendall(chunk)

def parse_content_length(header_bytes):
    for line in header_bytes.split(b"\r\n"):
        if line.lower().startswith(b"content-length:"):
            try:
                return int(line.split(b":", 1)[1].strip())
            except:
                pass
    return 0

def read_http_request(conn, max_bytes=4096):
    header_bytes, body_bytes = read_http_headers(conn, max_bytes)
    content_length = parse_content_length(header_bytes)

    while len(body_bytes) < content_length:
        try:
            chunk = conn.recv(512)
            if not chunk:
                break
            body_bytes += chunk
        except OSError:
            break

    return (header_bytes + b"\r\n\r\n" + body_bytes).decode("utf-8", "ignore")

def parse_form(data):
    """Parse URL-encoded form data (from query string or POST body)."""
    params = {}
    for part in data.split('&'):
        if '=' in part:
            k, v = part.split('=', 1)
            params[k] = url_decode(v)
        else:
            if part:
                params[part] = ""
    return params

MIME_TYPES = {
    "html": "text/html",
    "js":   "application/javascript",
    "css":  "text/css",
    "json": "application/json",
    "ico":  "image/x-icon",
    "svg":  "image/svg+xml",
}

def parse_json_body(req):
    if "\r\n\r\n" not in req:
        return {}
    body = req.split("\r\n\r\n", 1)[1].strip()
    if not body:
        return {}
    try:
        return ujson.loads(body)
    except:
        return {}

# ----------------------------
# AP provisioning (runs when no saved credentials or connection fails)
# ----------------------------
AP_SSID = "OpenFlap-Setup"
AP_PASSWORD = "openflap1"

MDNS_HOSTNAME = "openflaps"  # reachable at http://openflaps.local/ once on WiFi

def render_template(filename, **kwargs):
    with open(filename, "r") as f:
        html = f.read()
    for key, value in kwargs.items():
        html = html.replace("{{" + key + "}}", str(value))
    return html

def provisioning_html(message=""):
    return render_template("setup.html", message=message)

def start_ap_provisioning():
    """
    Start an access point + web server to collect WiFi credentials.
    Connect to '{AP_SSID}' (pw: '{AP_PASSWORD}'), then open http://192.168.4.1/
    Saves credentials to flash and resets the device when submitted.
    """
    import machine  # inline: only needed on the AP provisioning path, not at normal boot

    # Ensure STA interface is down to avoid conflicts
    sta = network.WLAN(network.STA_IF)
    sta.active(False)
    sleep(0.5)

    ap = network.WLAN(network.AP_IF)
    ap.active(False)
    sleep(0.5)
    ap.config(essid=AP_SSID, password=AP_PASSWORD)
    ap.active(True)
    sleep(1)

    # Explicitly set IP so we always know the address
    ap.ifconfig(('192.168.4.1', '255.255.255.0', '192.168.4.1', '8.8.8.8'))
    sleep(0.5)

    print("AP mode started.")
    print("  SSID:     {}".format(AP_SSID))
    print("  Password: {}".format(AP_PASSWORD))
    print("  IP:       {}".format(ap.ifconfig()[0]))
    print("  Open:     http://192.168.4.1/")

    # If flap modules are already wired up, show a status code on the
    # display itself — there's no WiFi/web UI reachable at this point to
    # check status any other way. It no-ops harmlessly if no
    # modules answer on I2C. Left de-energized (default) since this may
    # sit for a while until someone notices and reconfigures.
    async def show_ap_status():
        async with mutation_lock:
            addresses = get_module_addresses()
            count = len(addresses)
            text = ("AP" + " " * count)[:count]
            await dispatcher.settle(addresses, lambda: (text, [False] * count), max_concurrent_modules)

    try:
        asyncio.run(show_ap_status())
    except Exception as e:
        print("Could not display AP status:", e)

    try:
        addr = socket.getaddrinfo("192.168.4.1", 80)[0][-1]
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(addr)
        srv.listen(3)
        srv.settimeout(1)
        print("Provisioning server listening on port 80")
    except Exception as e:
        print("Failed to start provisioning server:", e)
        return

    while True:
        try:
            conn, _ = srv.accept()
            req = read_http_request(conn)
            if not req:
                conn.close()
                continue

            line = req.split("\r\n", 1)[0]
            parts = line.split()
            path = parts[1] if len(parts) >= 2 else "/"
            route, params = parse_query(path)

            if route == "/save":
                ssid = params.get("ssid", "").strip()
                password = params.get("password", "")
                if ssid:
                    save_wifi_config(ssid, password)
                    body = "<h2>Saved! Rebooting in 2 seconds...</h2><p>Reconnect to your normal WiFi.</p>"
                    http_send(conn, body)
                    conn.close()
                    srv.close()
                    ap.active(False)
                    sleep(2)
                    machine.reset()
                else:
                    http_send(conn, provisioning_html("SSID cannot be empty."))
            else:
                http_send(conn, provisioning_html())

            conn.close()
        except OSError:
            pass  # accept() timed out, loop and wait for next connection
        except Exception as e:
            print("Provisioning error:", e)

def dechunk_http_body(body: bytes) -> bytes:
    out = []
    i = 0
    ln = len(body)

    while True:
        j = body.find(b"\r\n", i)
        if j < 0:
            break
        size_line = body[i:j]
        if b";" in size_line:
            size_line = size_line.split(b";", 1)[0]

        try:
            size = int(size_line, 16)
        except ValueError:
            return body

        i = j + 2

        if size == 0:
            break

        if i + size > ln:
            break

        out.append(body[i:i+size])
        i += size + 2

    return b"".join(out)

async def http_get_json(host, path):
    reader, writer = await asyncio.wait_for(asyncio.open_connection(host, 80), 4)

    request = (
        "GET {} HTTP/1.1\r\n"
        "Host: {}\r\n"
        "Connection: close\r\n\r\n"
    ).format(path, host)

    writer.write(request.encode())
    await writer.drain()

    response = b""
    while True:
        chunk = await asyncio.wait_for(reader.read(1024), 4)
        if not chunk:
            break
        response += chunk

    writer.close()
    try:
        await writer.wait_closed()
    except AttributeError:
        pass

    headers, body = response.split(b"\r\n\r\n", 1)
    if b"transfer-encoding: chunked" in headers.lower():
        body = dechunk_http_body(body)
    return ujson.loads(body)

async def detect_location():
    # Approximate (city-level) location from the public IP address, via
    # ip-api.com's free plain-HTTP endpoint. Returns (lat, lon) or None.
    try:
        data = await http_get_json("ip-api.com", "/json/?fields=status,lat,lon")
        lat, lon = data.get("lat"), data.get("lon")
        if data.get("status") == "success" and valid_location(lat, lon):
            return (lat, lon)
        print("Location detect failed:", data)
    except Exception as e:
        print("Location detect error:", e)
    return None

async def get_weather():
    global detected_location
    # A saved location wins; otherwise fall back to one detected from the
    # public IP (looked up once per boot, retried on the next weather
    # refresh if it fails).
    loc = current_location or detected_location
    if loc is None:
        loc = await detect_location()
        if loc is None:
            return None
        detected_location = loc
    lat, lon = loc
    path = f"/v1/forecast?latitude={lat}&longitude={lon}&current=temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m,wind_direction_10m"

    try:
        data = await http_get_json("api.open-meteo.com", path)
        cur = data["current"]
        return {
            "temp_c": cur.get("temperature_2m"),
            "humidity": cur.get("relative_humidity_2m"),
            "code": cur.get("weather_code"),
            "wind_kmh": cur.get("wind_speed_10m"),
            "wind_deg": cur.get("wind_direction_10m"),
        }

    except Exception as e:
        print("Weather error:", e)
        return None

# ----------------------------
# I2C helpers
# ----------------------------
def print_char(address: int, c: str, keep_energized: bool = False):
    try:
        if c == "°":
            b = 0xb0
        else:
            b = ord(c[0].upper())
        i2c.writeto(address, bytes([ord('D'), b, 1 if keep_energized else 0]))
    except:
        print(f"Unable to send char to {hex(address)}")

# Byte 3 of a module's status response. Older module firmware only sends
# 0/1; anything >= 2 is a fault (see status_name()).
MODULE_STATUS_READY = 0
MODULE_STATUS_BUSY = 1
MODULE_STATUS_HOME_NOT_FOUND = 2

def status_name(code):
    if code == MODULE_STATUS_READY:
        return "ready"
    if code == MODULE_STATUS_BUSY:
        return "busy"
    if code == MODULE_STATUS_HOME_NOT_FOUND:
        return "home_not_found"
    return "fault_{}".format(code)

# Modules whose last status read reported a fault (code >= 2), address ->
# code. Kept in memory so GET /api/state can warn about them without touching
# the bus. Updated by every status read (dispatch polls, GET /api/modules) and
# rechecked by update_led(), so a module fixed by hand (e.g. a button press
# that homes it successfully) drops out within LED_I2C_RECHECK_INTERVAL.
module_faults = {}

def note_module_status(address, code):
    if code >= MODULE_STATUS_HOME_NOT_FOUND:
        module_faults[address] = code
    else:
        module_faults.pop(address, None)

def module_faults_list():
    return [{"address": a, "status": status_name(module_faults[a])}
            for a in sorted(module_faults)]

def is_module_busy(address):
    # Busy only for status 1. Any fault code (>= 2, including ones a future
    # module firmware may add) is not busy, so it frees its dispatch slot
    # instead of hanging dispatcher.settle() (and mutation_lock) forever.
    try:
        data = i2c.readfrom(address, 4)
    except Exception:
        return False
    note_module_status(address, data[3])
    if data[3] >= MODULE_STATUS_HOME_NOT_FOUND:
        print("Module {} reported {}".format(hex(address), status_name(data[3])))
    return data[3] == MODULE_STATUS_BUSY

def get_module_addresses():
    addresses = i2c.scan()
    module_addresses = []
    address = BASE_ADDR
    while address in addresses:
        module_addresses.append(address)
        address += 1
    return module_addresses

def current_lengths():
    """Row lengths, top first, from the last known module count (no I2C)."""
    return rows.geometry(cached_module_count, char_per_row)

# Every command that starts a move or a homing run (D, I) must go through this,
# under mutation_lock: it caps how many motors draw current at once.
dispatcher = dispatch.Dispatcher(last_displayed_chars, print_char, is_module_busy,
                                 lambda: asyncio.sleep_ms(20))

def read_module_params(address):
    try:
        data = i2c.readfrom(address, 5)
        note_module_status(address, data[3])
        return {
            "address": address,
            "speed": data[0],
            "offset": data[1],
            "missed_steps": data[2],
            "busy": data[3] == MODULE_STATUS_BUSY,
            "status": status_name(data[3]),
            "energized": bool(data[4]),
        }
    except Exception as e:
        print("Failed to read module {}: {}".format(hex(address), e))
        return {
            "address": address,
            "speed": None,
            "offset": None,
            "missed_steps": None,
            "busy": None,
            "status": None,
            "energized": None,
        }

def update_module_params(address, speed, offset, new_address):
    # Read current params first — only send commands for values that changed
    # to avoid unnecessary EEPROM writes (ATtiny EEPROM rated for ~100k cycles).
    # 20ms delay between commands: ATtiny has a single-slot message buffer and
    # EEPROM.write() blocks for ~3.3ms, so rapid writes lose intermediate commands.
    try:
        current = read_module_params(address)
        if current["offset"] is None or current["offset"] != (offset & 0xFF):
            i2c.writeto(address, bytes([ord('O'), offset & 0xFF]))
            time.sleep_ms(20)
        if current["speed"] is None or current["speed"] != (speed & 0xFF):
            i2c.writeto(address, bytes([ord('S'), speed & 0xFF]))
            time.sleep_ms(20)
        if new_address != address:
            i2c.writeto(address, bytes([ord('C'), new_address & 0xFF]))
            time.sleep_ms(20)
        return True
    except Exception as e:
        print("Failed to update module {}: {}".format(hex(address), e))
        return False

# ----------------------------
# Claude API
# ----------------------------
CLAUDE_EXAMPLES = ("YES", "NO", "IDK", "RAIN", "COOL!", "NOT TODAY", "READ A BOOK",
                   "GO FOR A WALK", "CALL A FRIEND", "BAKE SOMETHING!")

def claude_system_prompt(lengths):
    # One row: the longest message is the row. Several: words wrap between
    # rows, so describe the rows instead of just the total.
    count = sum(lengths)
    longest = max(lengths)
    examples = [e for e in CLAUDE_EXAMPLES if len(e) <= longest][-4:]
    shape = ""
    if len(lengths) > 1:
        shape = (
            "The slots are split into rows of {} characters, top to bottom. "
            "The message fills them from the top and a word is never split "
            "between rows. "
        ).format(" and ".join(str(n) for n in lengths))
    return (
        "You write messages for a split-flap display with {0} character slots. "
        "{2}"
        "Reply with one short message of AT MOST {0} characters, counting spaces. "
        "If it would be longer, use fewer or shorter words rather than cutting "
        "a word off. "
        "Use only A-Z, 0-9, space and . , : - ! ? / and the degree sign. "
        "No quotes, no explanation, no line breaks. "
        "Examples that fit: {1}"
    ).format(count, ", ".join(examples), shape)

def fit_to_display(text, lengths):
    """Upper-cases text, keeps only display characters, and drops words from
    the end until it fits the rows (see rows.fit_words)."""
    text = "".join(c for c in text.upper() if c in DISPLAY_CHARSET or c in "\r\n\t")
    return rows.fit_words(text, lengths)

CLAUDE_NO_KEY_ERROR = "No Claude API key set. Add one on the Setup page."

async def call_claude(prompt, lengths):
    """Asks for a message that fits rows of the given lengths.
    Returns (text, None) on success, or (None, error message) on failure.
    A failure never touches the display: the caller reports the error."""
    if not api_key:
        return None, CLAUDE_NO_KEY_ERROR
    if not lengths:
        return None, rows.fit_error(lengths)

    host = "api.anthropic.com"
    payload = ujson.dumps({
        "model": "claude-haiku-4-5",
        "max_tokens": max(20, sum(lengths) + 5),
        "system": claude_system_prompt(lengths),
        "messages": [{"role": "user", "content": prompt}]
    }).encode("utf-8")  # encode to bytes so Content-Length is correct
    headers = (
        "POST /v1/messages HTTP/1.1\r\n"
        "Host: {}\r\n"
        "x-api-key: {}\r\n"
        "anthropic-version: 2023-06-01\r\n"
        "content-type: application/json\r\n"
        "content-length: {}\r\n"
        "Connection: close\r\n"
        "\r\n"
    ).format(host, api_key, len(payload))

    request = headers.encode("utf-8") + payload
    headers = payload = None
    writer = None
    try:
        # The TLS handshake needs a few tens of KB of heap in large blocks
        # (see gc.threshold() at the top).
        gc.collect()
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, 443, ssl=True), 15
        )
        writer.write(request)
        request = None
        await writer.drain()

        chunks = []  # joined once at the end: repeated += fragments the heap
        while True:
            chunk = await asyncio.wait_for(reader.read(1024), 15)
            if not chunk:
                break
            chunks.append(chunk)
        response = b"".join(chunks)
        chunks = None

        _, _, body = response.partition(b"\r\n\r\n")
        response = None
        body = dechunk_http_body(body)
        data = ujson.loads(body)

        if "content" in data and data["content"]:
            return fit_to_display(data["content"][0]["text"], lengths), None
        print("Claude error:", data)
        err = data.get("error") if isinstance(data, dict) else None
        msg = err.get("message") if isinstance(err, dict) else None
        return None, "Claude API error: {}".format(msg or "unexpected response")
    except Exception as e:
        print("Claude API error:", e)
        return None, "Couldn't reach Claude ({})".format(
            "out of memory" if getattr(e, "errno", None) == 12 else repr(e))
    finally:
        if writer is not None:
            # Always release the socket and its TLS buffers, even on error.
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
        gc.collect()

# ----------------------------
# WiFi + NTP
# ----------------------------
def connect_wifi():
    ssid, password = load_wifi_config()

    if not ssid:
        print("No WiFi credentials found. Starting provisioning mode...")
        start_ap_provisioning()  # blocks until saved + resets
        return None, None

    try:
        network.hostname(MDNS_HOSTNAME)  # advertised to the router via DHCP; best-effort
    except Exception:
        pass

    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    wlan.connect(ssid, password)

    for _ in range(WIFI_CONNECT_TIMEOUT_S * 10):
        if wlan.isconnected():
            break
        sleep(0.1)

    if not wlan.isconnected():
        # Saved credentials no longer work (network changed, password
        # rotated, device moved to a new location, etc). There's no way to
        # reach the normal web UI to fix this remotely, so fall back to the
        # same AP provisioning flow used on a never-configured device.
        print("Could not connect to '{}' after {}s. Starting provisioning mode...".format(ssid, WIFI_CONNECT_TIMEOUT_S))
        wlan.active(False)
        start_ap_provisioning()  # blocks until saved + resets
        return None, None

    ip = wlan.ifconfig()[0]
    print("WiFi connected:", ip)
    return wlan, ip

def sync_time():
    try:
        ntptime.settime()
        print("Time set via NTP")
        return True
    except Exception as e:
        print("Error syncing time", e)
        return False

# start_server() removed -- replaced by asyncio.start_server() in main()

# ----------------------------
def load_refresh_interval():
    # Minutes between weather/sensor reads, aligned to the clock (refresh.py).
    try:
        with open(REFRESH_CONFIG_FILE, "r") as f:
            value = ujson.load(f).get("interval_min")
        if refresh.valid_interval(value):
            return value
    except Exception:
        pass
    return refresh.DEFAULT_INTERVAL

def save_refresh_interval(value):
    global refresh_interval
    try:
        with open(REFRESH_CONFIG_FILE, "w") as f:
            ujson.dump({"interval_min": value}, f)
        refresh_interval = value
        return True
    except Exception as e:
        print("Failed to save refresh interval:", e)
        return False

# App state
# ----------------------------
MODE_LAYOUT = "layout"
MODE_TEXT = "text"
MODE_REMINDER = "reminder"  # only reported by GET /api/state; never stored in `mode`

# What the display shows is rebuilt from this state by refresh_display().
mode = MODE_LAYOUT            # the base: MODE_LAYOUT or MODE_TEXT
base_text = ""                # full-screen text while mode == MODE_TEXT ("\n" starts a row)
line_texts = {}               # {line: text} shown over the base until cleared; not saved
last_text = ""                # everything on the flaps, in reading order
status_line = "Ready."
minutes = None
# Outdoor weather and indoor sensor readings, each read once per
# refresh_interval slot and expired after refresh.MAX_AGE_MS (see refresh.py).
weather_src = refresh.Source()
sensor_src = refresh.Source()
refresh_interval = load_refresh_interval()
sensor = None              # bme280.BME280 once detected at boot, else None
sensor_error_logged = False

# Out-of-range values mean a glitched read (loose wire, bus noise), not a
# real reading -- the BME280's rated range is -40..85 C and 300..1100 hPa.
def _sensor_plausible(r):
    return (
        -40 <= r["temp_c"] <= 85
        and 0 <= r["humidity"] <= 100
        and r["pressure_hpa"] is not None
        and 300 <= r["pressure_hpa"] <= 1100
    )

def layout_sources():
    # Field sources usable on this device right now (see layout.field_catalog):
    # time and weather always, the indoor sensor only if it was found at boot.
    if sensor is None:
        return ("time", "weather")
    return ("time", "weather", "sensor")

def read_sensor():
    # Returns a fresh reading dict, or None if there's no sensor or this
    # read failed. Logs once per failure streak rather than every minute.
    global sensor_error_logged
    if sensor is None:
        return None
    try:
        # Forced-mode measurement blocks the event loop synchronously for
        # ~10 ms (bounded at 50 ms by the driver's timeout) -- acceptable
        # since this runs at most once a minute (refresh.py).
        r = sensor.read()
        if not _sensor_plausible(r):
            raise OSError("implausible reading {}".format(r))
    except OSError as e:
        if not sensor_error_logged:
            print("BME280 read error:", e)
            sensor_error_logged = True
        return None
    sensor_error_logged = False
    return r

current_layouts = DEFAULT_LAYOUTS
active_layout_name = DEFAULT_ACTIVE_LAYOUT
layout_tokens_cache = {}
layout_required_width_cache = {}
layout_align_cache = {}

# Reminders -- see reminders.py. Evaluated
# statelessly by evaluate_reminders() from tick() whenever the minute changes:
# reminder times, durations and expiries are all whole minutes, so every
# start/end falls on a minute boundary and finer checks would find nothing new.
current_reminders = []
reminder_next_id = 1
shown_reminder = None         # {"id", "text"} of the reminder on top of everything else, or None
reminders_dirty = False       # a reminder changed: evaluate on the next tick, not next second
reminders_need_save = False   # in-memory dismissals not yet written to flash
last_reminder_eval_minute = None  # time.time() // 60 of the last evaluation
time_synced = False           # reminders wait for the first successful NTP sync

def refresh_slot():
    """(slot, minute) of the current local time, for weather_src/sensor_src."""
    local_ts = time.time() + tz.get_offset(current_timezone)
    return refresh.slot(local_ts, refresh_interval), local_ts // 60

def one_line(text):
    return text.replace("\n", " ")

def base_status():
    if mode == MODE_TEXT:
        return "Displayed: {}".format(one_line(base_text)) if base_text else "Erased"
    return "Switched to {}".format(active_layout_name)

def shown_reminder_line():
    """The line the showing reminder is on: 0 for full screen, None if no
    reminder is showing."""
    if shown_reminder is None:
        return None
    return rows.reminder_target(shown_reminder["text"], reminder_line, current_lengths())

def layout_visible():
    return mode == MODE_LAYOUT and shown_reminder_line() != 0

def show_text(text, line):
    """Make text the full-screen base (line 0), or put it on one line over the
    base. The caller then calls refresh_display()."""
    global mode, base_text, line_texts
    dismiss_showing_reminders(line)
    if line:
        line_texts[line] = text
    else:
        base_text = text
        line_texts = {}
        mode = MODE_TEXT

async def refresh_sources():
    """Read weather / the indoor sensor if the active layout uses them and a
    read is due. Network access: never call it while holding mutation_lock."""
    tokens = layout_tokens_cache[active_layout_name]
    cur_slot, minute = refresh_slot()
    if layout.uses_weather(tokens) and weather_src.due(cur_slot, minute):
        weather_src.attempt(minute)
        fetched = await get_weather()
        if fetched is not None:
            weather_src.record(fetched, cur_slot, time.ticks_ms())
    if sensor is not None and layout.uses_sensor(tokens) and sensor_src.due(cur_slot, minute):
        sensor_src.attempt(minute)
        fresh = read_sensor()
        if fresh is not None:
            sensor_src.record(fresh, cur_slot, time.ticks_ms())

def layout_rows(lengths):
    """The active layout as one (text, keep_energized flags) pair per row."""
    global minutes
    lt = time.localtime(time.time() + tz.get_offset(current_timezone))
    minutes = lt[4]
    parts, _ = layout.split_rows(layout_tokens_cache[active_layout_name], lengths)
    align = layout_align_cache[active_layout_name]
    out = []
    for part, n in zip(parts, lengths):
        text, flags = layout.render(part, lt, weather_src.value, sensor_src.value)
        out.append(layout.align_row(text, flags, n, align))
    return out

async def refresh_display():
    """Redraw the display from the current state: the only way content gets
    onto the flaps after boot. Must not be called with mutation_lock held."""
    global cached_module_count
    if layout_visible():
        await refresh_sources()
    dispatcher.changed = True  # flaps still moving for older content change course now
    async with mutation_lock:
        # The state is read here, not before the await above: a reminder or a
        # new text may have arrived during a slow weather fetch, and this
        # draws whatever is current now.
        addresses = get_module_addresses()
        cached_module_count = len(addresses)
        await dispatcher.settle(addresses, compose_display, max_concurrent_modules)

def compose_display():
    """The whole display from the current state, as (text, flags) in reading
    order. Also sets last_text, what GET /api/state reports."""
    global last_text
    lengths = current_lengths()
    base = rows.place(base_text, lengths) if mode == MODE_TEXT else layout_rows(lengths)
    reminder = shown_reminder["text"] if shown_reminder else None
    last_text, flags = rows.compose(lengths, base, line_texts, reminder, reminder_line)
    return last_text, flags

def reminder_now():
    """Local epoch seconds (reminders.py's time base) for the configured timezone."""
    lt = time.localtime(time.time() + tz.get_offset(current_timezone))
    return reminders.to_ts(lt[0], lt[1], lt[2], lt[3], lt[4], lt[5])

def _reminder_index(rid):
    for i, r in enumerate(current_reminders):
        if r["id"] == rid:
            return i
    return None

def dismiss_showing_reminders(line):
    """New content on `line` (0 = full screen) replaces a reminder showing
    there: dismiss every active occurrence, so a fallback reminder doesn't
    immediately cover what the user just set. A reminder on another line stays.
    In-memory and synchronous, so the caller updates the state before its next
    await; evaluate_reminders() persists it."""
    global shown_reminder, reminders_need_save
    shown_line = shown_reminder_line()
    if shown_line is None or not rows.replaces(line, shown_line):
        return
    now = reminder_now()
    for r in current_reminders:
        if reminders.is_active(r, now):
            r["dismissed"] = reminders.latest_occurrence(r, now)
            reminders_need_save = True
    shown_reminder = None

async def evaluate_reminders():
    global current_reminders, reminders_need_save, shown_reminder, status_line
    now = reminder_now()
    if reminders_need_save or any(reminders.finished(r, now) for r in current_reminders):
        async with mutation_lock:
            current_reminders = [r for r in current_reminders if not reminders.finished(r, now)]
            reminders_need_save = False
            save_reminders()

    r = reminders.active(current_reminders, now)
    target = None if r is None else {"id": r["id"], "text": r["text"]}
    if target == shown_reminder:
        return
    shown_reminder = target
    if target is None:
        status_line = base_status()
    else:
        status_line = "Reminder: {}".format(one_line(target["text"]))
    await refresh_display()

# Onboard LED status tracking (see update_led()): i2c_ok is re-checked
# periodically in the background since modules can be plugged in/out or
# drop off after boot; wifi_ok is cheap enough (wlan.isconnected()) to
# just check every call.
#
# cached_module_count rides along on that same periodic recheck so status
# polls (GET /api/state, GET /api/layout) can report the module count from
# memory without touching the I2C bus -- i.e. without having to take
# mutation_lock and stall behind an in-flight multi-second display
# dispatch. It can therefore be up to LED_I2C_RECHECK_INTERVAL stale,
# exactly the staleness i2c_ok (and the onboard LED) has always tolerated
# for the same reason. Code that needs a real-time count for correctness
# (refresh_display()'s dispatch, call_claude()'s target length) still calls
# get_module_addresses() live, under the lock.
i2c_ok = False
last_i2c_check = 0
led_on = False
last_led_toggle_ms = 0
cached_module_count = 0

# Module addresses seen by the last bus recheck. A module that shows up later
# (powered after the Pico, or plugged in) has never been sent anything, and
# since modules no longer home themselves at boot it would sit unhomed and
# blank until the next render -- up to a minute in layout mode, forever in
# text mode. update_led() flags it here and tick() re-dispatches the current
# display; last_displayed_chars keeps that cheap (only new modules get a D).
known_module_addresses = set()
redisplay_pending = False

# ----------------------------
# Boot
# ----------------------------
# Wait for at least one I2C module to come up, but don't hang forever if
# the bus is empty (e.g. nothing wired up yet) — give up after 10s and
# continue booting with no modules rather than freezing here.
I2C_SCAN_TIMEOUT_MS = 10000
s = i2c.scan()
deadline = time.ticks_add(time.ticks_ms(), I2C_SCAN_TIMEOUT_MS)
while s == [] and time.ticks_diff(deadline, time.ticks_ms()) > 0:
    time.sleep_ms(100)
    s = i2c.scan()
if s == []:
    print("No I2C devices found after {}s, continuing without modules".format(I2C_SCAN_TIMEOUT_MS // 1000))
else:
    print("I2C devices:", [hex(a) for a in s])
i2c_ok = bool(s)
last_i2c_check = time.time()
known_module_addresses = set(get_module_addresses())
cached_module_count = len(known_module_addresses)

# Loaded before connect_wifi(): AP provisioning mode shows "AP" through
# the dispatcher, which needs max_concurrent_modules, and never returns to this
# point (it resets).
max_concurrent_modules = load_max_concurrent()
char_per_row = load_char_per_row()
row_align = load_row_align()
reminder_line = load_reminder_line()

try:
    sensor = bme280.BME280(sensor_i2c)
    print("BME280 found at", hex(sensor.addr))
except Exception as e:
    print("BME280 not found, indoor sensor fields will show dashes:", e)

wlan, ip = connect_wifi()
_synced = sync_time()
time_synced = _synced
next_ntp_sync = time.time() + (NTP_SYNC_INTERVAL if _synced else NTP_RETRY_INTERVAL)
current_timezone = load_timezone()
current_location = load_location()
detected_location = None  # set by get_weather() / POST /api/location/detect; never saved
api_key = load_api_key()
current_layouts, active_layout_name = load_layouts()
_rebuild_layout_cache()
current_reminders, reminder_next_id = load_reminders()

# server = start_server() removed -- asyncio.start_server() replaces this, called from main()

# ----------------------------
# Firmware update (zip upload)
# ----------------------------
# POST /api/firmware/update -- see CLAUDE.md for the zip build recipe and format notes.
FIRMWARE_UPDATE_TMP = "firmware_update.zip"
FIRMWARE_UPDATE_MAX_BYTES = 256 * 1024  # margin over current firmware size (~165 KB stored)

FIRMWARE_MANIFEST_ENTRY = "manifest.json"          # required entry inside the uploaded zip
FIRMWARE_MANIFEST_FILE = "firmware_manifest.json"  # on-device record of what's currently installed

ZIP_LOCAL_FILE_SIG = b"PK\x03\x04"

def _zip_u16(b, o):
    return b[o] | (b[o + 1] << 8)

def _zip_u32(b, o):
    return b[o] | (b[o + 1] << 8) | (b[o + 2] << 16) | (b[o + 3] << 24)

_ZIP_CHUNK_SIZE = 512  # size of each streamed read/write -- never buffer a whole entry

class _BoundedReader:
    # Streams up to `n` bytes of `f` for one zip entry, without ever
    # buffering the whole entry in RAM -- the Pico W's heap is too tight for
    # that once files get past a few KB (see CLAUDE.md's OTA section).
    # skip_rest() discards whatever the caller didn't read, so
    # _scan_zip_entries can resume at the next entry's header regardless of
    # how much (if any) of this one was actually consumed.
    def __init__(self, f, n, name):
        self.f = f
        self.remaining = n
        self.name = name

    def read(self, n=-1):
        if self.remaining <= 0:
            return b""
        # A caller asking for "everything" (n<0, e.g. deflate.DeflateIO
        # pulling compressed input internally) must still only get a bounded
        # chunk -- otherwise it silently reintroduces a single large
        # allocation sized to the whole entry, exactly what this class
        # exists to avoid. A capped read is a valid response to an
        # unbounded read() request; the caller just asks again for more.
        if n < 0 or n > _ZIP_CHUNK_SIZE:
            n = _ZIP_CHUNK_SIZE
        if n > self.remaining:
            n = self.remaining
        data = self.f.read(n)
        if not data:
            raise ValueError("Truncated zip data for {}".format(self.name))
        self.remaining -= len(data)
        return data

    def skip_rest(self):
        while self.remaining > 0:
            self.read(min(self.remaining, _ZIP_CHUNK_SIZE))

def _scan_zip_entries(zf):
    # Yields (name, method, uncomp_size, reader) per non-directory entry.
    # `reader` streams this entry's raw (still compressed) bytes directly
    # from `zf` on demand -- nothing is read into RAM upfront.
    while True:
        sig = zf.read(4)
        if sig != ZIP_LOCAL_FILE_SIG:
            return  # ran into the central directory / EOCD -- no more entries

        hdr = zf.read(26)
        if len(hdr) < 26:
            raise ValueError("Truncated zip header")

        flags = _zip_u16(hdr, 2)
        method = _zip_u16(hdr, 4)
        comp_size = _zip_u32(hdr, 14)
        uncomp_size = _zip_u32(hdr, 18)
        name_len = _zip_u16(hdr, 22)
        extra_len = _zip_u16(hdr, 24)

        # Bit 3 = sizes live in a trailing data descriptor, not the local
        # header -- can't locate this entry's data without them.
        if flags & 0x08:
            raise ValueError("Streamed zip entries (data descriptor) are not supported")

        name = zf.read(name_len).decode("utf-8", "ignore").replace("\\", "/").lstrip("/")
        if extra_len:
            zf.read(extra_len)

        reader = _BoundedReader(zf, comp_size, name)
        if name.endswith("/"):
            reader.skip_rest()
            continue

        yield name, method, uncomp_size, reader
        reader.skip_rest()  # in case the caller didn't consume all of it

def _iter_inflate(method, reader, uncomp_size, name):
    # Yields decompressed chunks for one zip entry, streaming from `reader`
    # instead of materializing the whole entry (compressed or decompressed)
    # in RAM at once -- important on a device this memory-constrained.
    total = 0
    if method == 0:
        while True:
            chunk = reader.read(_ZIP_CHUNK_SIZE)
            if not chunk:
                break
            total += len(chunk)
            yield chunk
    elif method == 8:
        import deflate
        import io
        # deflate.DeflateIO requires its source to implement MicroPython's
        # native C-level stream protocol (checked via mp_get_stream_raise on
        # first read, which calls the source's C read function pointer
        # directly) -- a pure-Python object, however it implements
        # .read(n), doesn't qualify and fails with
        # OSError("stream operation not supported"). io.BytesIO does
        # qualify, so the entry's *compressed* bytes (comp_size -- smaller
        # than uncomp_size, often much smaller for compressible files) are
        # buffered there via `reader`; only the larger decompressed output
        # is streamed out in chunks below.
        compressed = bytearray()
        while True:
            chunk = reader.read(_ZIP_CHUNK_SIZE)
            if not chunk:
                break
            compressed.extend(chunk)
        # wbits=15 (32K window) matches what `zip` actually uses; RAW's
        # header-less format otherwise defaults to an 8 (256-byte) window,
        # which fails with OSError EINVAL on any back-reference further
        # back than that -- i.e. on any file past a couple hundred bytes.
        d = deflate.DeflateIO(io.BytesIO(compressed), deflate.RAW, 15)
        while True:
            chunk = d.read(_ZIP_CHUNK_SIZE)
            if not chunk:
                break
            total += len(chunk)
            yield chunk
    else:
        raise ValueError("Unsupported compression method for {}".format(name))
    if total != uncomp_size:
        raise ValueError("Size mismatch extracting {}".format(name))

def _sanitize_zip_name(name):
    # Guards against a manifest/zip trying to write outside the intended
    # files via "../" or an absolute path.
    parts = name.split("/")
    if not name or name.startswith("/") or any(p in ("", ".", "..") for p in parts):
        raise ValueError("Unsafe path in firmware package: {}".format(name))
    return name

def _firmware_write_file(path, chunks):
    if "/" in path:
        directory = path.rsplit("/", 1)[0]
        try:
            import os
            os.mkdir(directory)
        except OSError:
            pass  # already exists
    with open(path, "wb") as f:
        for chunk in chunks:
            f.write(chunk)

def _remove_quietly(path):
    try:
        import os
        os.remove(path)
    except OSError:
        pass

def load_firmware_manifest():
    try:
        with open(FIRMWARE_MANIFEST_FILE, "r") as f:
            return ujson.load(f)
    except Exception:
        return []

def save_firmware_manifest(files):
    with open(FIRMWARE_MANIFEST_FILE, "w") as f:
        ujson.dump(files, f)

def unpack_firmware_zip(zip_path):
    # Pass 1: find and parse manifest.json, and note every entry name present
    # in the zip. Non-manifest entries are never read into RAM here --
    # _scan_zip_entries streams each entry on demand and skips whatever this
    # pass doesn't consume once the next entry is requested.
    manifest_files = None
    zip_entries = set()
    with open(zip_path, "rb") as zf:
        for name, method, uncomp_size, reader in _scan_zip_entries(zf):
            zip_entries.add(name)
            if name == FIRMWARE_MANIFEST_ENTRY:
                manifest_json = b"".join(_iter_inflate(method, reader, uncomp_size, name))
                manifest_files = ujson.loads(manifest_json)

    if not isinstance(manifest_files, list):
        raise ValueError("Zip is missing a valid {}".format(FIRMWARE_MANIFEST_ENTRY))
    # main.py is only a stub that imports app.mpy (see main.py); without
    # either one the device doesn't boot until re-flashed over USB.
    for required in ("main.py", "app.mpy"):
        if required not in manifest_files:
            raise ValueError("manifest is missing mandatory {}".format(required))

    manifest_files = [_sanitize_zip_name(n) for n in manifest_files]
    missing = [n for n in manifest_files if n not in zip_entries]
    if missing:
        raise ValueError("Zip is missing file(s) listed in manifest: {}".format(", ".join(missing)))

    # Pass 2: only now write anything, one file at a time straight to flash,
    # streaming each entry's decompressed bytes directly to its destination
    # file rather than holding the whole thing in RAM (not atomic across
    # files -- if a later entry fails, files already written from earlier
    # entries stay updated).
    wanted = set(manifest_files)
    extracted = []
    with open(zip_path, "rb") as zf:
        for name, method, uncomp_size, reader in _scan_zip_entries(zf):
            if name not in wanted:
                continue
            _firmware_write_file(name, _iter_inflate(method, reader, uncomp_size, name))
            extracted.append(name)
            gc.collect()  # reclaim this file's chunk/window buffers before the next one

    # Remove files that were part of the previous manifest but aren't in this
    # one -- only after every new file has landed successfully.
    for old_name in load_firmware_manifest():
        if old_name not in wanted:
            _remove_quietly(old_name)
    save_firmware_manifest(manifest_files)

    return extracted

async def handle_firmware_update(conn, header_bytes, body_prefix):
    content_length = parse_content_length(header_bytes)

    if content_length <= 0:
        await async_http_send_json(conn, {"ok": False, "error": "Missing Content-Length."}, code="400 Bad Request")
        await conn.close()
        return
    if content_length > FIRMWARE_UPDATE_MAX_BYTES:
        await async_http_send_json(conn, {"ok": False, "error": "Firmware package too large."}, code="400 Bad Request")
        await conn.close()
        return

    async with mutation_lock:
        # Stream straight to flash -- never through read_http_request()'s UTF-8 decode.
        written = len(body_prefix)
        try:
            with open(FIRMWARE_UPDATE_TMP, "wb") as f:
                f.write(body_prefix)
                conn.settimeout(10)
                while written < content_length:
                    chunk = await conn.recv(1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    written += len(chunk)
        except OSError as e:
            await async_http_send_json(conn, {"ok": False, "error": "Upload failed: {}".format(e)}, code="500 Internal Server Error")
            await conn.close()
            return

        if written < content_length:
            _remove_quietly(FIRMWARE_UPDATE_TMP)
            await async_http_send_json(conn, {"ok": False, "error": "Upload incomplete."}, code="400 Bad Request")
            await conn.close()
            return

        try:
            extracted = unpack_firmware_zip(FIRMWARE_UPDATE_TMP)
        except Exception as e:
            _remove_quietly(FIRMWARE_UPDATE_TMP)
            await async_http_send_json(conn, {"ok": False, "error": "Invalid firmware package: {}".format(e)}, code="400 Bad Request")
            await conn.close()
            return

        _remove_quietly(FIRMWARE_UPDATE_TMP)

    await async_http_send_json(conn, {"ok": True, "files": extracted, "status": "Firmware updated, rebooting..."})
    await conn.close()

    import machine  # inline: only needed on this reboot path
    sleep(1)
    machine.reset()

# ----------------------------
# Request handler
# ----------------------------
async def handle_request(conn):
    global mode, status_line, current_timezone, minutes, detected_location, redisplay_pending
    global current_reminders, reminder_next_id, reminders_dirty, reminders_need_save
    try:
        header_bytes, body_prefix = await async_read_http_headers(conn)
        if not header_bytes:
            await conn.close()
            conn = None
            return
        line = header_bytes.split(b"\r\n", 1)[0].decode("utf-8", "ignore")
        parts = line.split()
        path = parts[1] if len(parts) >= 2 else "/"

        method = parts[0] if parts else "GET"
        route, _ = parse_query(path)

        if route == "/api/firmware/update" and method == "POST":
            await handle_firmware_update(conn, header_bytes, body_prefix)
            conn = None
            return

        content_length = parse_content_length(header_bytes)
        body_bytes = body_prefix
        if len(body_bytes) < content_length:
            # async_read_http_headers() left the socket at its 0.25s
            # per-chunk timeout, tuned for waiting on header bytes -- too
            # tight for a body that arrives in a separate read from the
            # headers (routine on a real network), which silently produced
            # a truncated body and a spurious "No <field> provided." 400.
            # Match handle_firmware_update()'s own body-read timeout here.
            conn.settimeout(10)
        while len(body_bytes) < content_length:
            try:
                chunk = await conn.recv(512)
                if not chunk:
                    break
                body_bytes += chunk
            except OSError:
                break
        if len(body_bytes) < content_length:
            # The connection was lost. Without this, a route would see an empty
            # body, which can mean something: "no text" for /api/type.
            await async_http_send_json(conn, {"ok": False, "error": "Incomplete request."}, code="400 Bad Request")
            return
        req = (header_bytes + b"\r\n\r\n" + body_bytes).decode("utf-8", "ignore")

        if route == "/api/state":
            # Reads only in-memory state (module_count comes from the cache
            # update_led() refreshes) -- deliberately takes no lock so a
            # status poll never stalls behind an in-flight display update.
            await async_http_send_json(conn, {
                "mode": MODE_REMINDER if shown_reminder_line() == 0 else mode,
                "text": last_text,
                "status": status_line,
                "module_count": cached_module_count,
                "char_per_row": char_per_row,
                "row_align": row_align,
                "reminder_line": reminder_line,
                "rows": rows.describe(current_lengths(), row_align),
                "active_layout": active_layout_name,
                "temp_sensor_present": sensor is not None,
                "claude_configured": bool(api_key),
                "module_faults": module_faults_list(),
                "reminder": None if shown_reminder is None else {
                    "id": shown_reminder["id"],
                    "text": shown_reminder["text"],
                    "line": shown_reminder_line(),
                },
                # The full-screen text as it was typed; null under a layout.
                "base_text": base_text if mode == MODE_TEXT else None,
                "line_texts": [{"line": n, "text": line_texts[n]} for n in sorted(line_texts)],
            })

        elif route == "/api/text" and method == "POST":
            data = parse_json_body(req)
            t = rows.clean(data.get("text", "") or "")
            lengths = current_lengths()
            line, error = rows.parse_line(data.get("line"), lengths)
            if not error:
                room = lengths[line - 1:line] if line else lengths
                if not t:
                    error = "No text provided."
                elif not rows.wrap(t, room)[1]:
                    error = rows.fit_error(room)
            if error:
                await async_http_send_json(conn, {"ok": False, "error": error}, code="400 Bad Request")
                return
            show_text(t, line)
            status_line = "Displayed: {}".format(one_line(t))
            await refresh_display()
            await async_http_send_json(conn, {"ok": True, "status": status_line})

        elif route == "/api/type" and method == "POST":
            # Live typing: the whole text so far, for one line or the full
            # screen. Answers at once, tick() moves the flaps. Without text,
            # whatever is underneath shows again.
            data = parse_json_body(req)
            if not isinstance(data.get("text"), str):
                await async_http_send_json(conn, {"ok": False, "error": "No text provided."}, code="400 Bad Request")
                return
            t = rows.clean(data["text"])
            lengths = current_lengths()
            line, error = rows.parse_line(data.get("line"), lengths)
            room = lengths[line - 1:line] if line else lengths
            if not error and t and not rows.wrap(t, room)[1]:
                error = rows.fit_error(room)
            if error:
                await async_http_send_json(conn, {"ok": False, "error": error}, code="400 Bad Request")
                return
            if t:
                show_text(t, line)
            elif line:
                line_texts.pop(line, None)
            else:
                mode = MODE_LAYOUT
                line_texts.clear()
            status_line = "Ready."
            compose_display()  # so the next /api/state already has the new text
            dispatcher.changed = redisplay_pending = True
            await async_http_send_json(conn, {"ok": True})

        elif route == "/api/text/clear" and method == "POST":
            # Takes text off one line, or every line; whatever is underneath
            # shows again. Full-screen text isn't affected.
            line = parse_json_body(req).get("line")
            # A line that is gone from the display can still hold text.
            if line not in line_texts:
                line, error = rows.parse_line(line, current_lengths())
                if error:
                    await async_http_send_json(conn, {"ok": False, "error": error}, code="400 Bad Request")
                    return
            if line:
                line_texts.pop(line, None)
                status_line = "Line {} cleared".format(line)
            else:
                line_texts.clear()
                status_line = "Lines cleared"
            await refresh_display()
            await async_http_send_json(conn, {"ok": True, "status": status_line})

        elif route == "/api/mode" and method == "POST":
            data = parse_json_body(req)
            m = data.get("mode", "")
            if m == MODE_LAYOUT:
                requested = data.get("layout")
                if requested is not None:
                    async with mutation_lock:
                        if requested not in layout_tokens_cache:
                            await async_http_send_json(conn, {"ok": False, "error": "Unknown layout."}, code="400 Bad Request")
                            return
                        save_active_layout(requested)
                # Changes what's underneath: line texts and a reminder on one
                # line stay.
                if shown_reminder_line() == 0:
                    dismiss_showing_reminders(0)
                mode = MODE_LAYOUT
                status_line = base_status()
                await refresh_display()
                await async_http_send_json(conn, {"ok": True, "status": status_line})
            else:
                await async_http_send_json(conn, {"ok": False, "error": "Unknown mode."}, code="400 Bad Request")

        elif route == "/api/home" and method == "POST":
            # ERASE: everything goes, and the display stays blank until something
            # new is shown. With the cache empty every module gets a blank, and
            # since its coils are off it re-homes first (also a faulted one).
            show_text("", 0)
            status_line = "Erased"
            compose_display()   # the UI shows it at once...
            dispatcher.changed = True  # ...and flaps still moving go blank too
            async with mutation_lock:
                last_displayed_chars.clear()
            await refresh_display()
            await async_http_send_json(conn, {"ok": True, "status": status_line})

        elif route == "/api/claude" and method == "POST":
            data = parse_json_body(req)
            prompt = data.get("prompt", "").strip()
            lengths = current_lengths()
            line, err = rows.parse_line(data.get("line"), lengths)
            if err:
                await async_http_send_json(conn, {"ok": False, "error": err}, code="400 Bad Request")
                return
            if prompt:
                prev_status = status_line
                status_line = "Asking Claude..."
                result, err = await call_claude(prompt, lengths[line - 1:line] if line else lengths)
                if err:
                    # Leave the display (and any showing reminder) as it was.
                    status_line = prev_status
                    code = "400 Bad Request" if err in (CLAUDE_NO_KEY_ERROR, rows.fit_error([])) else "502 Bad Gateway"
                    await async_http_send_json(conn, {"ok": False, "error": err}, code=code)
                    return
                show_text(result, line)
                status_line = "Claude: {}".format(result)
                await refresh_display()
                await async_http_send_json(conn, {"ok": True, "status": status_line})
            else:
                await async_http_send_json(conn, {"ok": False, "error": "No prompt provided."}, code="400 Bad Request")

        elif route == "/api/reminders" and method == "GET":
            # Memory only, no lock -- like /api/state.
            now = reminder_now()
            out = []
            for r in current_reminders:
                entry = {k: v for k, v in r.items() if k != "dismissed"}
                nxt = reminders.next_occurrence(r, now)
                entry["next"] = reminders.format_local(nxt) if nxt is not None else None
                entry["active"] = reminders.is_active(r, now)
                out.append(entry)
            await async_http_send_json(conn, {
                "reminders": out,
                "max": reminders.MAX_REMINDERS,
                "timezone": current_timezone,
            })

        elif route == "/api/reminders" and method == "POST":
            r, err = reminders.validate(parse_json_body(req), reminder_now(), current_lengths(), DISPLAY_CHARSET)
            if r is not None:
                async with mutation_lock:
                    if len(current_reminders) >= reminders.MAX_REMINDERS:
                        err = "At most {} reminders.".format(reminders.MAX_REMINDERS)
                    else:
                        r["id"] = "r{}".format(reminder_next_id)
                        r["dismissed"] = None
                        reminder_next_id += 1
                        current_reminders.append(r)
                        save_reminders()
            if err:
                await async_http_send_json(conn, {"ok": False, "error": err}, code="400 Bad Request")
            else:
                reminders_dirty = True
                await async_http_send_json(conn, {"ok": True, "reminder": r})

        elif route == "/api/reminders/update" and method == "POST":
            data = parse_json_body(req)
            rid = data.get("id")
            if _reminder_index(rid) is None:
                await async_http_send_json(conn, {"ok": False, "error": "Unknown reminder."}, code="404 Not Found")
                return
            r, err = reminders.validate(data, reminder_now(), current_lengths(), DISPLAY_CHARSET)
            if err:
                await async_http_send_json(conn, {"ok": False, "error": err}, code="400 Bad Request")
                return
            r["id"] = rid
            r["dismissed"] = None  # an edited reminder is a fresh schedule
            async with mutation_lock:
                idx = _reminder_index(rid)
                if idx is not None:
                    current_reminders[idx] = r
                    save_reminders()
            if idx is None:
                await async_http_send_json(conn, {"ok": False, "error": "Unknown reminder."}, code="404 Not Found")
                return
            reminders_dirty = True
            await async_http_send_json(conn, {"ok": True, "reminder": r})

        elif route == "/api/reminders/delete" and method == "POST":
            rid = parse_json_body(req).get("id")
            async with mutation_lock:
                idx = _reminder_index(rid)
                if idx is not None:
                    current_reminders.pop(idx)
                    save_reminders()
            if idx is None:
                await async_http_send_json(conn, {"ok": False, "error": "Unknown reminder."}, code="404 Not Found")
                return
            reminders_dirty = True
            await async_http_send_json(conn, {"ok": True})

        elif route == "/api/reminders/dismiss" and method == "POST":
            rid = parse_json_body(req).get("id")
            if rid is None:
                rid = shown_reminder["id"] if shown_reminder else None
                if rid is None:
                    await async_http_send_json(conn, {"ok": False, "error": "No reminder is showing."}, code="400 Bad Request")
                    return
            idx = _reminder_index(rid)
            if idx is None:
                await async_http_send_json(conn, {"ok": False, "error": "Unknown reminder."}, code="404 Not Found")
                return
            now = reminder_now()
            r = current_reminders[idx]
            if not reminders.is_active(r, now):
                await async_http_send_json(conn, {"ok": False, "error": "That reminder isn't active."}, code="400 Bad Request")
                return
            r["dismissed"] = reminders.latest_occurrence(r, now)
            reminders_need_save = True
            reminders_dirty = True
            status_line = "Reminder dismissed"
            await async_http_send_json(conn, {"ok": True, "status": status_line})

        elif route == "/api/setup/wifi" and method == "POST":
            import machine  # inline: only needed on the reboot path, not at normal boot
            data = parse_json_body(req)
            new_ssid = data.get("ssid", "").strip()
            new_password = data.get("password", "")
            if new_ssid:
                async with mutation_lock:
                    save_wifi_config(new_ssid, new_password)
                await async_http_send_json(conn, {"ok": True})
                await conn.close()
                conn = None
                sleep(1)
                machine.reset()
            else:
                await async_http_send_json(conn, {"ok": False, "error": "SSID cannot be empty."}, code="400 Bad Request")

        elif route == "/api/setup/apikey" and method == "POST":
            data = parse_json_body(req)
            key = data.get("key", "").strip()
            if key:
                async with mutation_lock:
                    save_api_key(key)
                await async_http_send_json(conn, {"ok": True})
            else:
                await async_http_send_json(conn, {"ok": False, "error": "API key cannot be empty."}, code="400 Bad Request")

        elif route == "/api/setup/timezone" and method == "POST":
            data = parse_json_body(req)
            new_zone = data.get("zone", "")
            if not new_zone or new_zone not in tz.ZONES:
                await async_http_send_json(conn, {"ok": False, "error": "Unknown timezone"}, code="400 Bad Request")
            else:
                async with mutation_lock:
                    save_timezone(new_zone)
                await async_http_send_json(conn, {"ok": True})

        elif route == "/api/setup/location" and method == "POST":
            data = parse_json_body(req)
            lat, lon = data.get("lat"), data.get("lon")
            if not valid_location(lat, lon):
                await async_http_send_json(conn, {"ok": False, "error": "Latitude must be a number in [-90, 90] and longitude in [-180, 180]."}, code="400 Bad Request")
            else:
                async with mutation_lock:
                    ok = save_location(lat, lon)
                if ok:
                    weather_src.force()  # refetch for the new location on the next tick
                    await async_http_send_json(conn, {"ok": True})
                else:
                    await async_http_send_json(conn, {"ok": False, "error": "Failed to save location."}, code="500 Internal Server Error")

        elif route == "/api/modules/identify" and method == "POST":
            data = parse_json_body(req)
            address = data.get("address")
            if address is None:
                await async_http_send_json(conn, {"ok": False, "error": "Missing address."}, code="400 Bad Request")
            else:
                try:
                    async with mutation_lock:
                        i2c.writeto(int(address), bytes([ord('A'), 0x00]))
                    await async_http_send_json(conn, {"ok": True})
                except Exception as e:
                    await async_http_send_json(conn, {"ok": False, "error": str(e)}, code="500 Internal Server Error")

        elif route == "/api/modules/power_down" and method == "POST":
            data = parse_json_body(req)
            address = data.get("address")
            if address is None:
                await async_http_send_json(conn, {"ok": False, "error": "Missing address."}, code="400 Bad Request")
            else:
                try:
                    async with mutation_lock:
                        i2c.writeto(int(address), bytes([ord('P'), 0x00]))
                        # Evict inside the same lock as the write it tracks --
                        # not one line after it, which would only be safe
                        # because MicroPython's Lock.__aexit__ happens not to
                        # yield to the scheduler.
                        last_displayed_chars.pop(int(address), None)
                    await async_http_send_json(conn, {"ok": True})
                except Exception as e:
                    await async_http_send_json(conn, {"ok": False, "error": str(e)}, code="500 Internal Server Error")

        elif route == "/api/modules" and method == "POST":
            data = parse_json_body(req)
            address = data.get("address")
            new_address = data.get("new_address", address)
            speed = data.get("speed")
            offset = data.get("offset")
            if address is None or speed is None or offset is None or new_address is None:
                await async_http_send_json(conn, {"ok": False, "error": "Missing fields."}, code="400 Bad Request")
            else:
                try:
                    async with mutation_lock:
                        ok = update_module_params(int(address), int(speed), int(offset), int(new_address))
                except (ValueError, TypeError):
                    await async_http_send_json(conn, {"ok": False, "error": "Invalid field values."}, code="400 Bad Request")
                    ok = None
                if ok is True:
                    await async_http_send_json(conn, {"ok": True})
                elif ok is False:
                    await async_http_send_json(conn, {"ok": False, "error": "I2C write failed."}, code="500 Internal Server Error")

        elif route == "/api/modules" and method == "GET":
            async with mutation_lock:
                addresses = sorted(i2c.scan())
                modules = [read_module_params(a) for a in addresses]
            await async_http_send_json(conn, modules)

        elif route == "/api/timezone" and method == "GET":
            zones = tz.zone_list()
            await async_http_send_json(conn, {"zones": zones, "current": current_timezone})

        elif route == "/api/location" and method == "GET":
            if current_location is not None:
                lat, lon, source = current_location[0], current_location[1], "saved"
            elif detected_location is not None:
                lat, lon, source = detected_location[0], detected_location[1], "detected"
            else:
                lat, lon, source = None, None, None
            await async_http_send_json(conn, {"lat": lat, "lon": lon, "source": source})

        elif route == "/api/location/detect" and method == "POST":
            # Network call only, no I2C or config write -- no mutation_lock.
            # Doesn't save: the user reviews the result and saves it explicitly.
            loc = await detect_location()
            if loc is None:
                await async_http_send_json(conn, {"ok": False, "error": "Could not detect location."}, code="502 Bad Gateway")
            else:
                if current_location is None and detected_location != loc:
                    detected_location = loc
                    weather_src.force()  # refetch weather for it on the next tick
                await async_http_send_json(conn, {"ok": True, "lat": loc[0], "lon": loc[1]})

        elif route == "/api/max_concurrent_modules" and method == "GET":
            await async_http_send_json(conn, {"max_concurrent": max_concurrent_modules})

        elif route == "/api/setup/max_concurrent_modules" and method == "POST":
            data = parse_json_body(req)
            try:
                value = int(data.get("max_concurrent"))
                if value < 1:
                    raise ValueError()
            except (TypeError, ValueError):
                await async_http_send_json(conn, {"ok": False, "error": "max_concurrent must be a positive integer."}, code="400 Bad Request")
            else:
                async with mutation_lock:
                    save_max_concurrent(value)
                await async_http_send_json(conn, {"ok": True})

        elif route == "/api/refresh_interval" and method == "GET":
            await async_http_send_json(conn, {
                "interval_min": refresh_interval,
                "choices": list(refresh.INTERVALS),
            })

        elif route == "/api/setup/refresh_interval" and method == "POST":
            data = parse_json_body(req)
            value = data.get("interval_min")
            if not refresh.valid_interval(value):
                await async_http_send_json(conn, {"ok": False, "error": "interval_min must be one of {}.".format(list(refresh.INTERVALS))}, code="400 Bad Request")
            else:
                async with mutation_lock:
                    ok = save_refresh_interval(value)
                if ok:
                    # Slot numbers depend on the interval: read both again now,
                    # then follow the new schedule.
                    weather_src.force()
                    sensor_src.force()
                    await async_http_send_json(conn, {"ok": True})
                else:
                    await async_http_send_json(conn, {"ok": False, "error": "Failed to save refresh interval."}, code="500 Internal Server Error")

        elif route == "/api/layout" and method == "GET":
            # In-memory only, no lock -- see the /api/state branch above.
            await async_http_send_json(conn, {
                "char_per_row": char_per_row,
                "row_align": row_align,
                "reminder_line": reminder_line,
                "rows": rows.describe(current_lengths(), row_align),
                "module_count": cached_module_count,
                "temp_sensor_present": sensor is not None,
            })

        elif route == "/api/setup/layout" and method == "POST":
            # Every key is optional; an omitted one keeps its value.
            data = parse_json_body(req)
            changes = {}
            error = None
            if "char_per_row" in data:
                try:
                    value = int(data["char_per_row"])
                    if value != -1 and value < 1:
                        raise ValueError()
                    changes["char_per_row"] = value
                except (TypeError, ValueError):
                    error = "char_per_row must be -1 or a positive integer."
            if "row_align" in data:
                if data["row_align"] in rows.ALIGNS:
                    changes["row_align"] = data["row_align"]
                else:
                    error = "row_align must be one of {}".format(", ".join(rows.ALIGNS))
            if "reminder_line" in data and not error:
                lengths = rows.geometry(cached_module_count, changes.get("char_per_row", char_per_row))
                line, error = rows.parse_line(data["reminder_line"], lengths)
                if not error:
                    changes["reminder_line"] = line
            if not changes and not error:
                error = "Nothing to change."
            if error:
                await async_http_send_json(conn, {"ok": False, "error": error}, code="400 Bad Request")
                return
            async with mutation_lock:
                ok = save_display_config(changes)
            if not ok:
                await async_http_send_json(conn, {"ok": False, "error": "Failed to save the row settings."}, code="500 Internal Server Error")
                return
            redisplay_pending = True  # the next tick redraws
            await async_http_send_json(conn, {"ok": True})

        elif route == "/api/layouts" and method == "GET":
            sources = layout_sources()
            lengths = current_lengths()
            await async_http_send_json(conn, {
                "layouts": [
                    {
                        "name": entry["name"],
                        "template": entry["template"],
                        "align": layout_align_cache[entry["name"]],
                        "required_width": layout_required_width_cache[entry["name"]],
                        "fits": layout.split_rows(layout_tokens_cache[entry["name"]], lengths)[1],
                        "available": layout.available(layout_tokens_cache[entry["name"]], sources),
                    }
                    for entry in current_layouts
                ],
                "active_layout": active_layout_name,
            })

        elif route == "/api/layout_fields" and method == "GET":
            # Examples use current data. Weather and the sensor are normally
            # only read while a layout uses them, so fetch whichever has never
            # been read yet: one open-meteo request (no lock held -- it never
            # touches I2C) and a ~10 ms read on the sensor's own bus.
            if weather_src.value is None:
                cur_slot, _ = refresh_slot()
                fetched = await get_weather()
                if fetched is not None:
                    weather_src.record(fetched, cur_slot, time.ticks_ms())
            reading = sensor_src.value
            if reading is None and sensor is not None:
                reading = read_sensor()
            lt = time.localtime(time.time() + tz.get_offset(current_timezone))
            await async_http_send_json(conn, {
                "fields": layout.field_catalog(layout_sources(), lt, weather_src.value, reading),
            })

        elif route == "/api/layouts" and method == "POST":
            data = parse_json_body(req)
            new_layouts = data.get("layouts")
            new_active = data.get("active_layout")

            if not isinstance(new_layouts, list) or len(new_layouts) == 0:
                await async_http_send_json(conn, {"ok": False, "error": "layouts must be a non-empty list."}, code="400 Bad Request")
                return

            names = []
            clean_layouts = []
            for entry in new_layouts:
                name = entry.get("name") if isinstance(entry, dict) else None
                name = name.strip() if isinstance(name, str) else ""
                template = entry.get("template") if isinstance(entry, dict) else None
                if not isinstance(template, str):
                    template = ""
                align = entry.get("align", "left") if isinstance(entry, dict) else "left"
                if not name:
                    await async_http_send_json(conn, {"ok": False, "error": "Layout name cannot be empty."}, code="400 Bad Request")
                    return
                if align not in layout.ALIGNMENTS:
                    await async_http_send_json(conn, {"ok": False, "error": "Layout '{}': align must be one of {}".format(name, ", ".join(layout.ALIGNMENTS))}, code="400 Bad Request")
                    return
                if name in names:
                    await async_http_send_json(conn, {"ok": False, "error": "Duplicate layout name: {}".format(name)}, code="400 Bad Request")
                    return
                try:
                    layout.parse_template(template)
                except ValueError as e:
                    await async_http_send_json(conn, {"ok": False, "error": "Layout '{}': {}".format(name, e)}, code="400 Bad Request")
                    return
                names.append(name)
                clean_layouts.append({"name": name, "template": template, "align": align})

            if new_active is not None and new_active not in names:
                await async_http_send_json(conn, {"ok": False, "error": "active_layout must name one of the posted layouts."}, code="400 Bad Request")
                return

            if new_active is not None:
                active = new_active
            elif active_layout_name in names:
                active = active_layout_name
            else:
                active = names[0]

            async with mutation_lock:
                save_layouts(clean_layouts, active)
            if layout_visible():
                await refresh_display()

            await async_http_send_json(conn, {"ok": True})

        elif route.startswith("/assets/"):
            filename = route.lstrip("/")
            await async_http_send_file(conn, filename)

        elif route == "/favicon.svg":
            await async_http_send_file(conn, "favicon.svg")

        elif route == "/" or route == "/index.html":
            await async_http_send_file(conn, "index.html")

        else:
            await async_http_send_file(conn, "index.html")

    except Exception as e:
        print(f"Unable to process request:")
        sys.print_exception(e)
        if conn:
            try:
                await async_http_send(conn, "Error: {}".format(e), code="500 Internal Server Error", content_type="text/plain")
            except:
                pass
    finally:
        if conn:
            await conn.close()


# ----------------------------
# Background tasks
# ----------------------------
async def update_led():
    """Drive the onboard LED to reflect WiFi/I2C status:
       - solid on:   WiFi connected AND at least one I2C module present
       - slow blink: WiFi connected, no I2C modules
       - fast blink: I2C modules present, WiFi not connected
       - off:        neither
    """
    global i2c_ok, last_i2c_check, led_on, last_led_toggle_ms, cached_module_count
    global known_module_addresses, redisplay_pending

    now = time.time()
    if now - last_i2c_check >= LED_I2C_RECHECK_INTERVAL:
        last_i2c_check = now
        async with mutation_lock:
            # i2c_ok is deliberately the raw "is anything on the bus" check,
            # which is NOT the same as get_module_addresses()'s "contiguous
            # from BASE_ADDR" count: a module parked in pairing mode at 0x10
            # keeps the LED solid but must not count toward module_count.
            i2c_ok = bool(i2c.scan())
            addresses = get_module_addresses()
            cached_module_count = len(addresses)
            new_addresses = [a for a in addresses if a not in known_module_addresses]
            if new_addresses:
                # Forget what we last sent them: a module that came back (e.g.
                # rebooted) must not be skipped as "unchanged".
                for a in new_addresses:
                    last_displayed_chars.pop(a, None)
            if set(addresses) != known_module_addresses:
                # The rows changed shape, so everything may have to move.
                redisplay_pending = True
            known_module_addresses = set(addresses)
            # Re-read only the modules currently flagged as faulted (usually
            # none), and forget any that left the bus.
            for a in list(module_faults):
                if a not in known_module_addresses:
                    module_faults.pop(a, None)
                    continue
                try:
                    note_module_status(a, i2c.readfrom(a, 4)[3])
                except Exception:
                    pass

    wifi_ok = bool(wlan and wlan.isconnected())

    if wifi_ok and i2c_ok:
        led.value(1)
        return
    if not wifi_ok and not i2c_ok:
        led.value(0)
        return

    blink_ms = LED_BLINK_SLOW_MS if wifi_ok else LED_BLINK_FAST_MS
    now_ms = time.ticks_ms()
    if time.ticks_diff(now_ms, last_led_toggle_ms) >= blink_ms:
        last_led_toggle_ms = now_ms
        led_on = not led_on
        led.value(led_on)


async def tick():
    global next_ntp_sync, redisplay_pending, time_synced, reminders_dirty, last_reminder_eval_minute
    now = time.time()
    # Before the layout branch, so a reminder that just ended hands back to
    # the layout (minutes = None) and it re-renders on this same tick.
    if time_synced and (reminders_dirty or now // 60 != last_reminder_eval_minute):
        reminders_dirty = False
        last_reminder_eval_minute = now // 60
        try:
            await evaluate_reminders()
        except Exception as e:
            print("Reminder evaluation error:", e)
    redisplay = redisplay_pending
    redisplay_pending = False

    if layout_visible():
        tokens = layout_tokens_cache[active_layout_name]
        lt = time.localtime(now + tz.get_offset(current_timezone))
        current_minutes = lt[4]
        needs_render = redisplay or current_minutes != minutes
        cur_slot, minute = refresh_slot()
        if layout.uses_weather(tokens) and weather_src.due(cur_slot, minute):
            needs_render = True
        if sensor is not None and layout.uses_sensor(tokens) and sensor_src.due(cur_slot, minute):
            needs_render = True
        # A reading past refresh.MAX_AGE_MS shows as dashes now, not at the
        # next minute or slot boundary.
        now_ms = time.ticks_ms()
        if weather_src.expire(now_ms) and layout.uses_weather(tokens):
            needs_render = True
        if sensor_src.expire(now_ms) and layout.uses_sensor(tokens):
            needs_render = True
        if needs_render:
            await refresh_display()
    elif redisplay:
        await refresh_display()

    # Periodic NTP re-sync
    if now >= next_ntp_sync:
        _synced = sync_time()
        if _synced:
            time_synced = True
        next_ntp_sync = time.time() + (NTP_SYNC_INTERVAL if _synced else NTP_RETRY_INTERVAL)


# ----------------------------
# Main loop
# ----------------------------
async def tick_loop():
    while True:
        try:
            await tick()
            await update_led()
        except Exception as e:
            print("Tick error:", e)
        await asyncio.sleep_ms(50)


async def handle_client(reader, writer):
    conn = AsyncConn(reader, writer)
    try:
        await handle_request(conn)
    except Exception as e:
        print("handle_client error:", e)


async def main():
    asyncio.create_task(tick_loop())
    server = await asyncio.start_server(handle_client, "0.0.0.0", 80, backlog=4)
    print("HTTP server listening on :80")
    while True:
        await asyncio.sleep(3600)


asyncio.run(main())
