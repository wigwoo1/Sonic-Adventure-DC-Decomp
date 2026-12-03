"""Apply the qualified original fade calculations to host RGBA movie frames."""

import ctypes as C
import hashlib
import json


class MovieFades:
    def __init__(self, directory, fade, fade_frame):
        manifest = json.loads((directory / 'build_verification.json').read_text())
        dll = directory / 'movie_fades.dll'
        if (not manifest.get('original_fade_bodies_unchanged') or
                hashlib.sha256(dll.read_bytes()).hexdigest() != manifest['dll_sha256']):
            raise ValueError('The movie fade library differs from its build evidence.')
        self.lib = C.CDLL(str(dll))
        self.begin = self.lib.jp_movie_fade_begin
        self.begin.argtypes, self.begin.restype = [C.c_int] * 2, C.c_int
        self.tick = self.lib.jp_movie_fade_tick
        self.tick.argtypes, self.tick.restype = [C.c_int] * 4, C.c_int
        self.brightness = self.lib.jp_movie_fade_brightness
        self.brightness.argtypes, self.brightness.restype = [], C.c_int
        if self.begin(fade, fade_frame):
            raise ValueError('Invalid movie fade selection.')
        self.minimum, self.maximum = 255, 0
        self.finished = False
        self.start_presses = 0

    def apply(self, frame, width, height, index, hundredths, start_pressed=False):
        from PIL import Image

        self.start_presses += bool(start_pressed)
        result = self.tick(0, index, hundredths, bool(start_pressed))
        if result < 0:
            raise ValueError('Movie fade time is outside the supported range.')
        self.finished = result == 1
        level = self.brightness()
        self.minimum, self.maximum = min(self.minimum, level), max(self.maximum, level)
        image = Image.frombytes('RGBA', (width, height), frame)
        lut = [value * level // 255 for value in range(256)]
        return image.point(lut * 3 + list(range(256))).tobytes()

    def summary(self):
        return dict(original_fade_calculations=True, minimum_brightness=self.minimum,
                    maximum_brightness=self.maximum, start_skip_integrated=True,
                    start_presses=self.start_presses, skipped=self.finished,
                    skip_audio_volume_integrated=False)
