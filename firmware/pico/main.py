# Boot entry point. The application lives in app.py, which deploy.sh
# precompiles to app.mpy: compiling ~90 KB of source on the Pico at boot
# exhausts its heap (MemoryError), while loading bytecode does not.
import os

# MicroPython prefers name.py over name.mpy, so a source file left by an older
# install would hide the new code. A WiFi update only removes the files that the
# previous WiFi update installed, not those copied over USB.
_files = os.listdir()
for _name in _files:
    if _name.endswith(".mpy") and _name[:-3] + "py" in _files:
        try:
            os.remove(_name[:-3] + "py")
        except OSError:
            pass

import app
