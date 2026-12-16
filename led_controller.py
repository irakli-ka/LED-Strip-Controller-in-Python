"""Desktop controller for Lotus Lantern (ELK-BLEDOM family) Bluetooth LED strips.

Run (project virtual environment):
    .venv\\Scripts\\python -m pip install bleak numpy soundcard pystray pillow
    .venv\\Scripts\\python led_controller.py
"""
import asyncio
import json
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, messagebox, simpledialog, ttk

from bleak import BleakClient, BleakScanner

from sync_modes import Sync

SETTINGS_FILE = Path(__file__).with_name("settings.json")

# fff3 is used by most strips, ffe1 by some variants.
WRITE_UUIDS = (
    "0000fff3-0000-1000-8000-00805f9b34fb",
    "0000ffe1-0000-1000-8000-00805f9b34fb",
)
LIKELY_NAMES = ("ELK", "LEDBLE", "MELK", "LED LIGHT", "XSL", "RUYI")

EFFECTS = {
    name: 0x87 + i
    for i, name in enumerate([
        "Jump RGB", "Jump 7 colors", "Fade RGB", "Fade 7 colors",
        "Fade red", "Fade green", "Fade blue", "Fade yellow", "Fade cyan",
        "Fade magenta", "Fade white", "Fade red/green", "Fade red/blue",
        "Fade green/blue", "Blink 7 colors", "Blink red", "Blink green",
        "Blink blue", "Blink yellow", "Blink cyan", "Blink magenta",
        "Blink white",
    ])
}

DEFAULT_SETTINGS = {
    "device": None,                       # {"name": ..., "address": ...}
    "calibration": [100, 100, 100],       # percent gain for red, green, blue
    "brightness": 100,
    "speed": 50,
    "last": {"kind": "color", "value": "#ffffff"},
    "presets": {},
}


# ---------- Protocol: every command is a 9-byte frame, 7E ... EF ----------
def frame(*body):
    return bytes([0x7E, *body, 0xEF])


def power(on, device_name=""):
    if not on:
        return frame(0x00, 0x04, 0x00, 0x00, 0x00, 0xFF, 0x00)
    if device_name.upper().startswith("ELK-BLE"):
        return frame(0x00, 0x04, 0xF0, 0x00, 0x01, 0xFF, 0x00)
    return frame(0x00, 0x04, 0x01, 0x00, 0x00, 0x00, 0x00)


def color(r, g, b):
    return frame(0x00, 0x05, 0x03, r, g, b, 0x00)


def brightness(percent):
    return frame(0x00, 0x01, max(0, min(100, percent)), 0x00, 0x00, 0x00, 0x00)


def speed(percent):
    return frame(0x00, 0x02, max(0, min(100, percent)), 0x00, 0x00, 0x00, 0x00)


def effect(code):
    return frame(0x00, 0x03, code, 0x03, 0x00, 0x00, 0x00)


def hex_to_rgb(hex_color):
    return tuple(int(hex_color[i:i + 2], 16) for i in (1, 3, 5))


def calibrate(rgb, gains):
    """Scale each channel by its gain, so e.g. yellow stops looking green."""
    return tuple(max(0, min(255, round(c * g / 100))) for c, g in zip(rgb, gains))


# ---------- Settings ----------
def load_settings():
    settings = json.loads(json.dumps(DEFAULT_SETTINGS))
    try:
        settings.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"Ignoring unreadable {SETTINGS_FILE.name}: {e}")
    return settings


def save_settings(settings):
    tmp = SETTINGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    tmp.replace(SETTINGS_FILE)


# ---------- Bluetooth: runs its own asyncio loop in a background thread ----------
class Strip:
    def __init__(self, report):
        self.report = report          # report(kind, value), safe from any thread
        self.client = None
        self.char = None
        self.device = None
        self.name = ""
        self.pending = {}             # newest frame per control, so sliders don't flood
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.wake = asyncio.Event()
        self.run(self._sender())

    def run(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def send(self, key, data):
        self.loop.call_soon_threadsafe(self._queue, key, data)

    def _queue(self, key, data):
        self.pending.pop(key, None)
        self.pending[key] = data
        self.wake.set()

    async def scan(self):
        try:
            found = await BleakScanner.discover(timeout=6)
        except Exception as e:
            self.report("status", f"Scan failed: {e}")
            return                    # keep the error visible, not "Nothing found"
        named = [d for d in found if d.name]
        named.sort(key=lambda d: (not d.name.upper().startswith(LIKELY_NAMES), d.name))
        self.report("devices", named)

    async def connect_saved(self, address, name):
        """Auto-connect: look for the remembered strip by address."""
        self.report("status", f"Looking for {name}...")
        try:
            device = await BleakScanner.find_device_by_address(address, timeout=8)
        except Exception as e:
            self.report("status", f"Auto-connect failed: {e}")
            return
        if device is None:
            self.report("status", f"{name} not found. Is it powered, and the phone app closed?")
            return
        await self.connect(device)

    async def connect(self, device):
        await self.disconnect()
        self.device = device
        self.name = device.name or ""
        try:
            await self._open()
            self.report("connected", {"name": self.name, "address": device.address})
        except Exception as e:
            await self.disconnect()
            self.report("status", f"Could not connect: {e}")

    async def _open(self):
        self.client = BleakClient(self.device)
        await self.client.connect()
        for uuid in WRITE_UUIDS:
            self.char = self.client.services.get_characteristic(uuid)
            if self.char:
                return
        raise RuntimeError("this device has no known LED control channel")

    async def disconnect(self):
        client, self.client, self.device = self.client, None, None
        self.pending.clear()
        if client:
            try:
                await client.disconnect()
            except Exception:
                pass

    async def _sender(self):
        while True:
            await self.wake.wait()
            self.wake.clear()
            while self.pending:
                data = self.pending.pop(next(iter(self.pending)))
                if not self.device:
                    self.report("status", "Not connected. Scan and connect first.")
                    self.pending.clear()
                    continue
                try:
                    if not (self.client and self.client.is_connected):
                        await self._open()
                    await self.client.write_gatt_char(self.char, data, response=False)
                except Exception as e:
                    self.report("status", f"Send failed: {e}")
                await asyncio.sleep(0.05)


# ---------- Tray icon (optional: needs pystray and pillow) ----------
class Tray:
    def __init__(self, app):
        import pystray
        from PIL import Image, ImageDraw

        image = Image.new("RGB", (64, 64), "black")
        draw = ImageDraw.Draw(image)
        for i, c in enumerate(("#ff3030", "#30ff30", "#3060ff")):
            draw.rectangle((6 + i * 18, 12, 20 + i * 18, 52), fill=c)

        do = app.call_soon          # tray callbacks run in the tray thread
        item = pystray.MenuItem
        self.icon = pystray.Icon("led", image, "LED Strip Controller", pystray.Menu(
            item("Show window", lambda: do(app.show), default=True),
            item("On", lambda: do(lambda: app.set_power(True))),
            item("Off", lambda: do(lambda: app.set_power(False))),
            item("Screen sync", lambda: do(lambda: app.start_sync("screen"))),
            item("Music sync", lambda: do(lambda: app.start_sync("music"))),
            item("Stop sync", lambda: do(app.stop_sync)),
            pystray.Menu.SEPARATOR,
            item("Quit", lambda: do(app.quit)),
        ))
        self.icon.run_detached()

    def stop(self):
        self.icon.stop()


# ---------- Window ----------
class App:
    def __init__(self, root):
        self.root = root
        self.events = queue.Queue()
        self.settings = load_settings()
        self.gains = list(self.settings["calibration"])   # read from sync threads too
        self.strip = Strip(lambda kind, value: self.events.put((kind, value)))
        self.sync = Sync(self.send_sync_color,
                         lambda msg: self.events.put(("sync_failed", msg)))
        self.devices = []
        root.title("LED Strip Controller")
        root.resizable(False, False)

        main = ttk.Frame(root, padding=16)
        main.grid()
        main.columnconfigure(1, weight=1)
        row = 0

        # Connection
        self.picker = ttk.Combobox(main, state="readonly", width=34)
        self.picker.grid(row=row, column=0, columnspan=2, sticky="ew")
        ttk.Button(main, text="Scan", command=self.scan).grid(row=row, column=2, padx=(8, 0))
        row += 1
        ttk.Button(main, text="On", command=lambda: self.set_power(True)).grid(row=row, column=0, sticky="w")
        ttk.Button(main, text="Off", command=lambda: self.set_power(False)).grid(row=row, column=1, sticky="w")
        ttk.Button(main, text="Connect", command=self.connect).grid(row=row, column=2, padx=(8, 0), pady=8)
        row += 1

        # Colors
        swatches = ttk.Frame(main)
        swatches.grid(row=row, column=0, columnspan=3, sticky="w", pady=8)
        for hex_color in ("#ff0000", "#ff7000", "#ffff00", "#00ff00",
                          "#00ffff", "#0000ff", "#8000ff", "#ffffff"):
            tk.Button(swatches, bg=hex_color, activebackground=hex_color, width=3,
                      command=lambda c=hex_color: self.set_color(c)).pack(side="left", padx=1)
        row += 1
        ttk.Button(main, text="Custom color...", command=self.choose_color).grid(
            row=row, column=0, columnspan=3, sticky="w")
        row += 1

        self.brightness = self.slider(main, row, "Brightness", self.settings["brightness"],
                                      self.set_brightness)
        row += 1

        # Effects
        ttk.Label(main, text="Effect").grid(row=row, column=0, sticky="w", pady=8)
        self.effect_box = ttk.Combobox(main, state="readonly", values=list(EFFECTS))
        self.effect_box.grid(row=row, column=1, columnspan=2, sticky="ew")
        self.effect_box.bind("<<ComboboxSelected>>", lambda _: self.set_effect(self.effect_box.get()))
        row += 1
        self.speed = self.slider(main, row, "Effect speed", self.settings["speed"], self.set_speed)
        row += 1

        # Sync
        sync = ttk.LabelFrame(main, text="Sync", padding=8)
        sync.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(8, 0))
        ttk.Button(sync, text="Screen", command=lambda: self.start_sync("screen")).pack(side="left")
        ttk.Button(sync, text="Music", command=lambda: self.start_sync("music")).pack(side="left", padx=4)
        ttk.Button(sync, text="Stop", command=self.stop_sync).pack(side="left")
        row += 1

        # Presets
        presets = ttk.LabelFrame(main, text="Presets", padding=8)
        presets.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(8, 0))
        self.preset_box = ttk.Combobox(presets, state="readonly", width=18)
        self.preset_box.pack(side="left")
        ttk.Button(presets, text="Apply", command=self.apply_preset).pack(side="left", padx=4)
        ttk.Button(presets, text="Save...", command=self.save_preset).pack(side="left")
        ttk.Button(presets, text="Delete", command=self.delete_preset).pack(side="left", padx=4)
        self.refresh_presets()
        row += 1

        # Calibration
        cal = ttk.LabelFrame(main, text="Calibration (lower a channel that looks too strong)", padding=8)
        cal.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(8, 0))
        cal.columnconfigure(1, weight=1)
        self.cal_sliders = [
            self.slider(cal, i, name, self.gains[i], lambda v, i=i: self.set_gain(i, v), low=0)
            for i, name in enumerate(("Red", "Green", "Blue"))
        ]
        ttk.Button(cal, text="Reset", command=self.reset_calibration).grid(row=3, column=0, sticky="w", pady=(4, 0))
        row += 1

        self.status = tk.StringVar(value="Close the phone app, then press Scan.")
        ttk.Label(main, textvariable=self.status, wraplength=340).grid(
            row=row, column=0, columnspan=3, sticky="w", pady=(12, 0))

        # Tray: closing the window hides it there; Quit from the tray exits.
        try:
            self.tray = Tray(self)
        except Exception as e:
            self.tray = None
            print(f"Tray icon unavailable: {e}")
        root.protocol("WM_DELETE_WINDOW", self.hide if self.tray else self.quit)

        self.poll()
        saved = self.settings.get("device")
        if saved:
            self.strip.run(self.strip.connect_saved(saved["address"], saved["name"]))

    # ----- helpers -----
    def slider(self, parent, row, label, start, on_change, low=1):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=4)
        scale = ttk.Scale(parent, from_=low, to=100)
        scale.set(start)
        scale.configure(command=lambda v: on_change(int(float(v))))
        scale.grid(row=row, column=1, columnspan=2, sticky="ew")
        return scale

    def call_soon(self, fn):
        """Run fn on the tkinter thread (used by the tray)."""
        self.events.put(("call", fn))

    def save(self):
        self.settings["calibration"] = list(self.gains)
        try:
            save_settings(self.settings)
        except Exception as e:
            self.status.set(f"Could not save settings: {e}")

    # ----- strip actions -----
    def scan(self):
        self.status.set("Scanning...")
        self.strip.run(self.strip.scan())

    def connect(self):
        index = self.picker.current()
        if index < 0:
            self.status.set("Pick a device first.")
            return
        self.status.set("Connecting...")
        self.strip.run(self.strip.connect(self.devices[index]))

    def set_power(self, on):
        if not on:
            self.stop_sync()
        self.strip.send("power", power(on, self.strip.name))

    def send_color(self, hex_color):
        self.strip.send("mode", color(*calibrate(hex_to_rgb(hex_color), self.gains)))

    def send_sync_color(self, rgb):
        self.strip.send("mode", color(*calibrate(rgb, self.gains)))

    def set_color(self, hex_color):
        self.stop_sync()
        self.effect_box.set("")
        self.send_color(hex_color)
        self.settings["last"] = {"kind": "color", "value": hex_color}
        self.save()

    def choose_color(self):
        picked = colorchooser.askcolor(parent=self.root)[1]
        if picked:
            self.set_color(picked)

    def set_effect(self, name):
        self.stop_sync()
        self.effect_box.set(name)
        self.strip.send("mode", effect(EFFECTS[name]))
        self.settings["last"] = {"kind": "effect", "value": name}
        self.save()

    def set_brightness(self, value):
        self.strip.send("brightness", brightness(value))
        self.settings["brightness"] = value
        self.save()

    def set_speed(self, value):
        self.strip.send("speed", speed(value))
        self.settings["speed"] = value
        self.save()

    # ----- calibration -----
    def set_gain(self, channel, value):
        self.gains[channel] = value
        self.save()
        last = self.settings["last"]
        if last["kind"] == "color" and not self.sync.mode:
            self.send_color(last["value"])      # show the change right away

    def reset_calibration(self):
        self.set_calibration((100, 100, 100))

    def set_calibration(self, gains):
        for slider, gain in zip(self.cal_sliders, gains):
            slider.set(gain)                     # triggers set_gain for each channel

    # ----- sync -----
    def start_sync(self, mode):
        self.effect_box.set("")
        self.sync.start(mode)
        self.status.set(f"{mode.title()} sync running.")

    def stop_sync(self):
        if self.sync.mode:
            self.sync.stop()
            self.status.set("Sync stopped.")

    # ----- presets -----
    def refresh_presets(self):
        names = sorted(self.settings["presets"])
        self.preset_box["values"] = names
        if self.preset_box.get() not in names:
            self.preset_box.set(names[0] if names else "")

    def save_preset(self):
        name = simpledialog.askstring("Save preset", "Preset name:", parent=self.root)
        if not name:
            return
        self.settings["presets"][name] = {
            **self.settings["last"],
            "brightness": self.settings["brightness"],
            "speed": self.settings["speed"],
            "calibration": list(self.gains),
        }
        self.save()
        self.refresh_presets()
        self.preset_box.set(name)
        self.status.set(f"Saved preset '{name}'.")

    def apply_preset(self):
        preset = self.settings["presets"].get(self.preset_box.get())
        if not preset:
            self.status.set("Pick a preset first.")
            return
        # Set first, so calibration changes don't briefly show the previous color.
        self.settings["last"] = {"kind": preset["kind"], "value": preset["value"]}
        if "calibration" in preset:                 # older presets don't have it
            self.set_calibration(preset["calibration"])
        self.brightness.set(preset["brightness"])   # sliders send their own commands
        self.speed.set(preset["speed"])
        if preset["kind"] == "effect":
            self.set_effect(preset["value"])
        else:
            self.set_color(preset["value"])

    def delete_preset(self):
        name = self.preset_box.get()
        if name and messagebox.askyesno("Delete preset", f"Delete '{name}'?", parent=self.root):
            del self.settings["presets"][name]
            self.save()
            self.refresh_presets()

    # ----- events from other threads -----
    def poll(self):
        while not self.events.empty():
            kind, value = self.events.get()
            if kind == "status":
                self.status.set(value)
            elif kind == "call":
                value()
            elif kind == "sync_failed":
                self.sync.stop()
                self.status.set(value)
            elif kind == "connected":
                self.status.set(f"Connected to {value['name']}")
                self.settings["device"] = value
                self.save()
            else:
                self.devices = value
                self.picker["values"] = [f"{d.name}  ({d.address})" for d in value]
                if value:
                    self.picker.current(0)
                    self.status.set(f"Found {len(value)} device(s). Pick your strip and Connect.")
                else:
                    self.picker.set("")
                    self.status.set("Nothing found. Check the strip is powered and the phone app is closed.")
        self.root.after(100, self.poll)

    # ----- window -----
    def hide(self):
        self.root.withdraw()

    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def quit(self):
        self.sync.stop()
        if self.tray:
            self.tray.stop()
        try:
            self.strip.run(self.strip.disconnect()).result(timeout=3)
        except Exception:
            pass
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
