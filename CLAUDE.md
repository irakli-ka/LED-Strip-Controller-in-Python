# LED strip desktop controller

Windows desktop app (Python, tkinter, bleak) for a Bluetooth LED strip sold as RUYI LIGHT,
normally controlled by the Lotus Lantern phone app (ELK-BLEDOM family protocol).

## Files
- `led_controller.py`: window, Bluetooth, settings, presets, tray icon
- `sync_modes.py`: screen sync and music sync
- `settings.json`: created by the app (saved strip, calibration, presets)

## Run (project virtual environment only, no global installs)
    .venv\Scripts\python -m pip install bleak numpy soundcard pystray pillow
    .venv\Scripts\python led_controller.py

## Launch without a console
- Desktop shortcut "LED Controller" runs `.venv\Scripts\pythonw.exe led_controller.py`.
- No exe build: the shortcut is the supported way to launch.

## Status
- First version works on the real strip. Yellow looked greenish and white not quite white,
  so calibration sliders were added.
- New, not yet tried on real hardware: calibration, auto-connect, presets, tray icon,
  screen sync, music sync. Tested only with simulated Bluetooth; the window, tray,
  screen capture and audio capture have not been run.

## Notes
- Commands are 9-byte frames (7E ... EF) written to characteristic fff3 (or ffe1).
- Close the phone app before connecting; the strip usually accepts one connection.
