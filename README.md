<div align="center">

# LED Strip Controller

Control a Bluetooth LED strip from your Windows PC, no phone app needed.

<img src="docs/screenshot.png" alt="The LED Strip Controller window" width="380">

</div>

## Features

- **Colors and effects:** quick swatches, a custom color picker, brightness and 22 built-in effects
- **Screen sync:** the strip follows the colors on your main monitor
- **Music sync:** bass, mids and treble drive red, green and blue
- **Calibration:** adjust each channel until white looks white and yellow looks yellow
- **Presets:** save a color or effect with its brightness, speed and calibration
- **Auto-connect:** remembers your strip and reconnects at startup
- **Tray icon:** closing the window keeps the app running in the tray

## Compatibility

Made for strips that use the **Lotus Lantern** phone app (the ELK-BLEDOM family).
Developed with a strip sold as *RUYI LIGHT*; others in the family may work too.

You need Windows, Bluetooth and Python 3.12 or newer.

## Getting started

```powershell
git clone https://github.com/irakli-ka/LED-Strip-Controller-in-Python.git
cd LED-Strip-Controller-in-Python
python -m venv .venv
.venv\Scripts\python -m pip install bleak numpy soundcard pystray pillow
.venv\Scripts\python led_controller.py
```

1. Close the phone app. The strip usually accepts only one connection.
2. Press **Scan**, pick your strip, then press **Connect**.

To start it without a console window, create a shortcut to
`.venv\Scripts\pythonw.exe` with the full path to `led_controller.py` as its argument.

## Troubleshooting

| Problem | Try this |
|---|---|
| Nothing found | Check that the strip has power, the phone app is closed, and the strip isn't paired in Windows settings |
| Scan failed | Turn on Bluetooth on the PC |
| Colors look off | Lower the channel that looks too strong under **Calibration** |
| Strip is dark in music sync | Play something through your default speakers |
| Can't quit the app | Right-click the tray icon and choose **Quit** |

## How it works

The app sends 9-byte commands (`7E ... EF`) over Bluetooth Low Energy using
[bleak](https://github.com/hbldh/bleak).

| File | Purpose |
|---|---|
| `led_controller.py` | Window, Bluetooth, settings, presets and tray icon |
| `sync_modes.py` | Screen and music sync |
| `settings.json` | Your saved settings, created by the app and kept out of git |

---

<sub>Unofficial project, not affiliated with Lotus Lantern or RUYI LIGHT.</sub>
