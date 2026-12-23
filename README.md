# OpenFlaps

An open-source, 3D-printed split-flap display. A Raspberry Pi Pico W runs a WiFi web
interface and drives any number of character modules over I²C; each module has its own
ATtiny84 board and a 28BYJ-48 stepper motor that flips a wheel of 45 printed flaps.

[![A 16-character OpenFlaps display on a shelf: watch the video](mechanical/images/catalog/03-three-quarter.jpg)](https://youtu.be/RAdpgOrNJik)

**▶ [Watch it in action](https://youtu.be/RAdpgOrNJik)** (70 s) · **[Download the hardware kit](https://github.com/ivan-marchand/openflaps/releases/latest)**: STLs, flaps, guides as PDFs and PCB files

**Featured on** [Hackaday](https://hackaday.com/2026/11/26/another-split-flap-display-you-can-print-yourself/) ·
[Hackster](https://www.hackster.io/news/taking-a-break-from-pixels-1e1581ed61d7) ·
[Adafruit](https://blog.adafruit.com/2026/11/30/an-open-source-3d-printed-split-flap-display/) ·
[Open Source For You](https://www.opensourceforu.com/2026/11/open-source-split-flap-display-uses-raspberry-pi-pico-w/)

| | | |
|:-:|:-:|:-:|
| ![The Pico W case at the end of the display](mechanical/images/catalog/01-endcap.jpg) | ![Close-up of the flaps](mechanical/images/catalog/05-flaps-closeup.jpg) | ![The back: daisy-chain boards and power leads](mechanical/images/catalog/06-back-wiring.jpg) |

---

## Features

- **Web UI**: control the display from any browser on your network, at `http://openflaps.local/`
- **Layouts**: build your own screens from templates: clock, date, outdoor weather (temperature,
  humidity, wind, conditions) and an optional BME280 indoor sensor, aligned left, centre or right,
  over one or several rows, with a live preview as you type
- **Live typing**: tap a line of the display on the web page and type; the flaps follow as you
  type, like a typewriter, while the layout keeps running on the other lines
- **Ask Claude** for a short answer that fits, on the full screen or on one line
- **Reminders**: schedule messages that show up at a given time, once or repeating, on the
  full screen or on the line you choose
- **Modules page**: pair new characters with a button press, set each one's I²C address, speed
  and offset, and see which ones are powered
- **Over-the-air updates** of the Pico firmware, from the web UI or `deploy.sh --ota`
- **Low power**: motors are switched off when idle, and only a few move at a time
- **MCP server**: let Claude (desktop, phone or Claude Code) drive the display from a chat,
  see [mcp-server/](mcp-server/)
- **Expandable**: characters come in blocks of four and chain together
- **[Live simulator](https://ivan-marchand.github.io/openflaps/firmware/attiny84/sim/web/)**:
  try one character module in your browser, running the real ATtiny84 firmware logic, no
  hardware needed

![The web UI: the control page and the layout editor](mechanical/images/catalog/07-web-ui.jpg)

![Reminders in the web UI](mechanical/images/catalog/09-reminders.jpg)

---

## What you'll need

The [assembly guide](mechanical/ASSEMBLY-GUIDE.md#parts) has the full list, with every screw and nut.

**Per character**
- 3D-printed parts: Frame, wheels, 45 flaps, gears, Lid (see the [print guide](mechanical/PRINT-GUIDE.md))
- Controller PCB, with the ATtiny84 and stepper driver ([Gerbers, BOM, pick-and-place, schematic](hardware/pcb/controller/))
- 28BYJ-48 stepper motor: the 5 V, 1/64 geared version (2048 or "4096" steps per turn); no driver board needed
- Subminiature micro limit switch with a long hinge lever (KW10 size), wired normally closed, with about
  20 cm of 2-wire cable
- M2 and M3 screws and nuts

**Per block of four characters**
- Daisy Chain backboard PCB ([Gerbers, BOM, pick-and-place, schematic](hardware/pcb/daisy-chain/))
- Character Attachment Clips (printed)
- 5 V power cable (JST XH)

**Per display**
- Raspberry Pi Pico W
- Pico Controller PCB ([Gerbers, BOM, pick-and-place, schematic](hardware/pcb/pico-controller/)) and a 4-channel
  3.3 V ↔ 5 V I²C level shifter module
- Printed Pico Case and Lid
- 5 V power supply with a 5.5 × 2.5 mm barrel plug, 3 A or more (each motor draws about 0.25 A
  while it moves, and by default at most four move at once; a 5 A supply leaves plenty of headroom)
- Optional: BME280 sensor for indoor temperature, humidity and pressure

**Software**
- [MicroPython](https://micropython.org/download/RPI_PICO_W/) v1.25 or later for the Pico W
- [Arduino IDE 2.x](https://www.arduino.cc/en/software) with ATTinyCore 1.5.2, and an ISP
  programmer, for the ATtiny84
- Node.js, only to rebuild the web UI from source

---

## How it works

```
Browser / Claude ─── WiFi ───► Pico W (MicroPython)
                                   │
                          I²C + 5 V, through the backboard
                                   │
             ┌─────────────┬───────┴─────┬─────────────┐
             ▼             ▼             ▼             ▼
         ATtiny84      ATtiny84      ATtiny84      ATtiny84   …
             │             │             │             │
          stepper       stepper       stepper       stepper
```

The Pico W serves a single-page web app and a JSON API (`/api/*`). Each ATtiny84 listens on
its own I²C address and turns one wheel of flaps through a gear train; a limit switch on the
wheel gives it a home position.

---

## Getting started

1. [Print the parts](mechanical/PRINT-GUIDE.md); the flaps come ready to print in
   [`mechanical/stl/flaps/`](mechanical/stl/flaps/). Each [release](https://github.com/ivan-marchand/openflaps/releases)
   also has them in one zip, with both guides as PDFs and the PCB files
2. [Order the PCBs](hardware/pcb/README.md#ordering): all three main boards can be fab-assembled
3. [Flash the ATtiny84 firmware](firmware/attiny84/INSTALL-attiny84.md) on each Controller PCB,
   before it goes into its character
4. [Assemble the display](mechanical/ASSEMBLY-GUIDE.md): build the characters, join them in blocks of
   four with the Pico case, make the cables and pair the characters (18 steps, as in the assembly video), plus optional
   steps for a second row and the indoor sensor
5. [Set up the Pico W](firmware/pico/INSTALL-pico.md)
6. Power on, open `http://openflaps.local/` (or `http://<pico-ip>/`), and pair each character
   from the Modules page

---

## Repository structure

```
firmware/pico/        MicroPython for the Pico W: web server, I²C master, layouts, reminders
firmware/attiny84/    Arduino C++ for the ATtiny84, plus host unit tests and a browser simulator
frontend/             Vite + Preact source of the web UI
mcp-server/           MCP server so Claude can control the display
mechanical/           Print and assembly guides, figures and build photos
mechanical/stl/       3D-printable parts (STL) and the 45 flaps (3MF)
hardware/pcb/         Gerbers, BOMs, pick-and-place files and schematics of the three PCBs
tools/                Flap generator, assembly guide generator, release script
```

---

## Support the project

OpenFlaps is free and open source. If you enjoy it, you can
[buy me a spool of filament on Ko-fi](https://ko-fi.com/ivanbuildsthings) or
[sponsor me on GitHub](https://github.com/sponsors/ivan-marchand?frequency=one-time).
Sharing a photo of your build helps too!

---

## License

- **3D models** (`mechanical/stl/`, including the flaps): [CC BY-SA 4.0](mechanical/stl/LICENSE.md).
  Print, share and modify them freely, with credit; modified models you share must use the same license.
- **Everything else** (firmware, web UI, tools, PCB files): [MIT](LICENSE).
