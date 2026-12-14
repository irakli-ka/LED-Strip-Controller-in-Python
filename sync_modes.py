"""Screen sync and music sync. Each one produces (r, g, b) colors in its own thread."""
import colorsys
import ctypes
import sys
import threading

import numpy as np

RATE = 48000       # audio samples per second
BLOCK = 2400       # samples per update: 50 ms, so 20 colors per second


# ---------- Screen ----------
def screen_color(pixels):
    """pixels: array of shape (height, width, 3). Returns the dominant-looking color."""
    rgb = pixels.reshape(-1, 3).astype(float)
    high = rgb.max(axis=1)
    chroma = high - rgb.min(axis=1)        # how colorful each pixel is
    weight = (chroma / 255) ** 2 + 0.02    # colorful pixels count far more than grey
    return (rgb * weight[:, None]).sum(axis=0) / weight.sum()


def boost(rgb, amount=1.4):
    """LED strips look washed out with screen colors, so raise the saturation."""
    h, s, v = colorsys.rgb_to_hsv(*(c / 255 for c in rgb))
    return tuple(round(c * 255) for c in colorsys.hsv_to_rgb(h, min(1.0, s * amount), v))


def screen_loop(stop, emit):
    from PIL import ImageGrab

    current = np.zeros(3)
    while not stop.is_set():
        image = ImageGrab.grab().resize((64, 36))   # primary monitor, shrunk for speed
        target = screen_color(np.asarray(image.convert("RGB")))
        current += (target - current) * 0.35        # glide instead of flickering
        emit(boost(current))
        stop.wait(0.05)


# ---------- Music ----------
class MusicAnalyzer:
    """Bass drives red, mids drive green, treble drives blue."""
    BANDS = ((20, 250), (250, 2000), (2000, 8000))

    def __init__(self):
        self.peaks = np.full(3, 1e-6)
        self.levels = np.zeros(3)

    def color(self, samples):
        mono = samples.mean(axis=1) if samples.ndim > 1 else samples
        target = np.zeros(3)
        if np.sqrt(np.mean(mono ** 2)) > 1e-4:       # ignore silence
            spectrum = np.abs(np.fft.rfft(mono * np.hanning(len(mono))))
            freqs = np.fft.rfftfreq(len(mono), 1 / RATE)
            energy = np.array([
                np.sqrt(np.mean(spectrum[(freqs >= lo) & (freqs < hi)] ** 2))
                for lo, hi in self.BANDS
            ])
            # Compare each band with its own recent peak, so volume doesn't matter.
            self.peaks = np.maximum(energy, self.peaks * 0.995)
            floor = self.peaks.max() * 0.05          # don't amplify near-empty bands
            target = (energy / np.maximum(self.peaks, floor)) ** 2
        # Jump up quickly on a beat, fade down more slowly.
        speed = np.where(target > self.levels, 0.8, 0.25)
        self.levels += (target - self.levels) * speed
        return tuple(int(v) for v in np.clip(self.levels * 255, 0, 255).round())


def music_loop(stop, emit):
    # Import first: on its first import soundcard initializes COM in this thread
    # and fails with "Error 0x100000001" if COM was already initialized here.
    import soundcard as sc
    if sys.platform == "win32":
        ctypes.windll.ole32.CoInitializeEx(None, 0)  # later sync threads need this too

    speaker = sc.default_speaker()
    # "Loopback" records what the speakers are playing, not the microphone.
    source = sc.get_microphone(str(speaker.id), include_loopback=True)
    analyzer = MusicAnalyzer()
    with source.recorder(samplerate=RATE) as recorder:
        while not stop.is_set():
            emit(analyzer.color(recorder.record(numframes=BLOCK)))


# ---------- Start / stop ----------
class Sync:
    LOOPS = {"screen": screen_loop, "music": music_loop}

    def __init__(self, emit, fail):
        self.emit, self.fail = emit, fail
        self.stop_flag = None
        self.mode = None

    def start(self, mode):
        self.stop()
        flag = self.stop_flag = threading.Event()
        self.mode = mode

        def emit(rgb):
            if not flag.is_set():     # a stopped sync must not overwrite a new color
                self.emit(rgb)

        def work():
            try:
                self.LOOPS[mode](flag, emit)
            except Exception as e:
                if not flag.is_set():
                    self.fail(f"{mode.title()} sync stopped: {e}")

        threading.Thread(target=work, daemon=True).start()

    def stop(self):
        if self.stop_flag:
            self.stop_flag.set()
        self.stop_flag = self.mode = None
