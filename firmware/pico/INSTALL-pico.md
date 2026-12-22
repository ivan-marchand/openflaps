# Pico W Firmware — Installation Guide

Setup instructions for the Raspberry Pi Pico W controller.

---

## Requirements

- Raspberry Pi Pico W
- USB-A to micro-USB cable
- [`mpremote`](https://pypi.org/project/mpremote/) — `pip install mpremote`
  (alternatively, [Thonny](https://thonny.org/) works for manual uploads)

---

## 1. Install MicroPython

1. Hold the **BOOTSEL** button on the Pico W and plug it into USB
2. It mounts as a USB drive called **RPI-RP2**
3. Download the latest [MicroPython UF2 for Pico W](https://micropython.org/download/RPI_PICO_W/)
4. Drag and drop the `.uf2` file onto the **RPI-RP2** drive
5. The Pico reboots automatically into MicroPython

---

## 2. Deploy the firmware

**Option A — deploy script (recommended)**

```bash
cd firmware/pico
./deploy.sh
```

The script detects the Pico's USB port, uploads all files, and reboots the Pico.
Requires `mpremote` (`pip install mpremote`).

**Option B — manual upload via Thonny**

1. Compile the modules on your computer with `./deploy.sh --build` (in `firmware/pico/`)
2. Open Thonny and connect to the Pico (bottom-right interpreter selector)
3. Upload the following files from `firmware/pico/` to the Pico's root (keep the `assets` folder):
   - `main.py`
   - `app.mpy`, `tz.mpy`, `rows.mpy`, `layout.mpy`, `reminders.mpy`, `bme280.mpy`, `refresh.mpy`, `dispatch.mpy`
   - `index.html`, `favicon.svg`, `setup.html`
   - `assets/index.js`, `assets/index.css`
4. Press the **Stop/Restart** button in Thonny

---

## 3. First boot & WiFi setup

On first boot the Pico has no WiFi credentials, so it starts as a **WiFi access point**.

1. On your phone or laptop, connect to the WiFi network **OpenFlap-Setup**
2. Open a browser and go to `http://192.168.4.1/`
3. Enter your home WiFi SSID and password and click **Save & Connect**
4. The Pico saves the credentials to flash and reboots, joining your home network

> Credentials are stored in `wifi_config.json` on the Pico's flash. This file
> is gitignored and never uploaded to the repo.

---

## 4. Find the Pico on your network

The Pico advertises itself over mDNS, so on most networks you can just open
**http://openflaps.local/** in your browser — no need to know the IP.

If `.local` resolution doesn't work on your network (some routers/OSes don't
support mDNS), fall back to the IP address. After rebooting the Pico prints
it to the serial console:

```
Connected to WiFi
IP: 192.168.1.xx
```

To read this with `mpremote`:

```bash
mpremote connect auto repl
```

Alternatively, check your router's DHCP client list for a device named **openflaps**.

---

## 5. Open the web UI

Navigate to `http://openflaps.local/` (or `http://<pico-ip>/`) in your browser. Three pages are available:

| URL | Page |
|---|---|
| `http://<pico-ip>/` | Control — set text, switch modes |
| `http://<pico-ip>/#/setup` | Setup — change WiFi, add Claude API key |
| `http://<pico-ip>/#/modules` | Modules — calibrate each I²C module |

---

## Optional: Claude API key

The **Ask Claude** feature on the control page requires an Anthropic API key.

1. Go to `http://<pico-ip>/#/setup`
2. Enter your API key in the **Claude API Key** field and click **Save**

---

## Troubleshooting

### Pico not detected on USB

- Try a different USB cable (some cables are charge-only)
- Try a different USB port
- Check that MicroPython is installed (Pico should not mount as RPI-RP2 after flashing)

### Can't connect to OpenFlap-Setup access point

- Wait 10–15 seconds after powering on for the AP to start
- If the Pico already has credentials saved from a previous session, it won't
  start the AP — delete `wifi_config.json` via Thonny to reset

### Web UI not loading

- Confirm you're on the same network as the Pico
- Check the Pico's IP hasn't changed (set a DHCP reservation on your router)
- Try a hard refresh (`Ctrl+Shift+R` / `Cmd+Shift+R`)

### `openflaps.local` doesn't resolve

- Requires MicroPython **v1.25.0 or later** — that's the first release where
  the rp2/Pico W port's built-in mDNS responder actually works (earlier
  versions initialized it but never attached it to the WiFi interface, so it
  silently did nothing). Re-flash with a current UF2 from the
  [download page](https://micropython.org/download/RPI_PICO_W/) if unsure.
- mDNS/Bonjour must also be supported and not blocked on your network — most
  home networks, macOS, and iOS support it out of the box; Windows needs
  [Bonjour](https://support.apple.com/kb/DL999) or iTunes installed, and
  some routers/guest networks block multicast traffic between clients
- **Firefox on Android**: known not to work, even though Android itself has
  supported `.local` resolution since 2021 — Firefox's **Secure DNS
  (DNS-over-HTTPS)** intercepts the lookup before it reaches Android's
  resolver. Fix in Firefox: Settings → General → **DNS over HTTPS** → turn it
  off, or add `openflaps.local` as an exception. Chrome on Android resolves
  `.local` fine without this.
- Fall back to `http://<pico-ip>/` (see step 4 above) if it still doesn't work
