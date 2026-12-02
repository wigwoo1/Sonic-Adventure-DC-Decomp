"""Local UTF-8 subtitle cues on the Windows host's 60 Hz simulation timeline."""

from bisect import bisect_right
from dataclasses import dataclass
from functools import lru_cache
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile


MAX_TRACK_BYTES = 512 * 1024
LANGUAGE_TAG = re.compile('[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*')
PANEL_WIDTH, PANEL_HEIGHT = 300, 52
PANEL_X, PANEL_Y = 10, 262
UNIT = 64 / 320


def read_packet(path, label):
    with path.open('rb') as stream:
        raw = stream.read(MAX_TRACK_BYTES + 1)
    if len(raw) > MAX_TRACK_BYTES:
        raise ValueError(f'The subtitle {label} exceeds 512 KiB.')
    return json.loads(raw.decode('utf-8-sig'))


def language_key(value):
    if not isinstance(value, str) or not LANGUAGE_TAG.fullmatch(value):
        raise ValueError('Choose a language tag such as en, en-US or ja.')
    return value.lower()


def read_subtitle_library(library):
    packet = read_packet(library, 'library')
    if (not isinstance(packet, dict) or set(packet) != {'version', 'default_language', 'tracks'} or
            type(packet['version']) is not int or packet['version'] != 1 or not isinstance(packet['tracks'], dict)):
        raise ValueError('Expected a version 1 subtitle library with a default language and a track map.')
    root = library.parent.resolve()
    tracks = {}
    for language, filename in packet['tracks'].items():
        key = language_key(language)
        if key in tracks or not isinstance(filename, str):
            raise ValueError(f'Invalid or repeated subtitle track for {language}.')
        relative = Path(filename)
        if relative.anchor or '..' in relative.parts or relative.suffix.lower() != '.json':
            raise ValueError(f'The subtitle track for {language} must be a JSON file inside the library folder.')
        track_path = (root / relative).resolve()
        if not track_path.is_relative_to(root):
            raise ValueError(f'The subtitle track for {language} must be a JSON file inside the library folder.')
        tracks[key] = track_path
    default = language_key(packet['default_language'])
    if default not in tracks:
        raise ValueError('The subtitle library default language needs a track.')
    return default, tracks


def resolve_language(default, tracks, requested=None):
    if requested is None:
        return default
    key = language_key(requested)
    return next((tag for tag in (key, key.split('-')[0]) if tag in tracks), default)


def language_preference_file(settings):
    return settings.with_name(settings.name + '.language.json')


def read_language_preference(settings):
    try:
        packet = read_packet(language_preference_file(settings), 'language preference')
        if isinstance(packet, dict) and packet.keys() == {'language'}:
            return language_key(packet['language'])
    except (OSError, ValueError):
        # A missing or malformed preference should not block the library default.
        pass
    return None


def save_language_preference(settings, language):
    path = language_preference_file(settings)
    data = json.dumps({'language': language_key(language)}) + '\n'
    stage = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix='.preview-language-', mode='w',
                                encoding='utf-8', delete=False) as stream:
            stage = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(stage, path)
    finally:
        if stage is not None:
            stage.unlink(missing_ok=True)


def select_subtitle_track(library, requested=None):
    default, tracks = read_subtitle_library(library)
    selected = resolve_language(default, tracks, requested)
    track = SubtitleTrack(tracks[selected])
    if track.language.lower() != selected:
        raise ValueError(f'The subtitle library entry {selected} points to a track for {track.language}.')
    return track


@dataclass(frozen=True)
class Cue:
    start_tick: int
    end_tick: int
    text: str
    voice: Path | None = None


class SubtitleTrack:
    def __init__(self, path):
        packet = read_packet(path, 'track')
        if (not isinstance(packet, dict) or set(packet) != {'version', 'language', 'cues'} or
                type(packet['version']) is not int or packet['version'] != 1 or
                not isinstance(packet['language'], str) or
                not LANGUAGE_TAG.fullmatch(packet['language']) or
                not isinstance(packet['cues'], list)):
            raise ValueError('Expected a version 1 subtitle track with a language and a list of cues.')
        self.language = packet['language']
        self.cues = []
        prior_end = 0
        for index, row in enumerate(packet['cues'], 1):
            fields = {'start_tick', 'end_tick', 'text'}
            if not isinstance(row, dict) or set(row) not in (fields, fields | {'voice'}):
                raise ValueError(f'Subtitle cue {index} needs start_tick, end_tick and text.')
            start, end, text = row['start_tick'], row['end_tick'], row['text']
            if type(start) is not int or type(end) is not int or not prior_end <= start < end:
                raise ValueError(f'Subtitle cue {index} has invalid or overlapping tick bounds.')
            if (not isinstance(text, str) or not text.strip() or text.count('\n') > 1 or len(text) > 128 or
                    any(not char.isprintable() and char != '\n' for char in text)):
                raise ValueError(f'Subtitle cue {index} needs up to two lines of printable text.')
            voice = self.voice_path(path, row['voice'], index) if 'voice' in row else None
            self.cues.append(Cue(start, end, text, voice))
            prior_end = end
        self.starts = [cue.start_tick for cue in self.cues]

    @staticmethod
    def voice_path(track, value, index):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f'Subtitle cue {index} needs a relative voice file path.')
        path = Path(value)
        if path.is_absolute() or path.anchor or '..' in path.parts or path.suffix.lower() not in ('.wav', '.adx'):
            raise ValueError(f'Subtitle cue {index} needs a WAV or ADX inside the track folder.')
        root = track.parent.resolve()
        resolved = (root / path).resolve()
        if not resolved.is_relative_to(root):
            raise ValueError(f'Subtitle cue {index} needs a WAV or ADX inside the track folder.')
        return resolved

    def cue_at(self, tick):
        index = bisect_right(self.starts, tick) - 1
        if index >= 0 and tick < self.cues[index].end_tick:
            return self.cues[index]
        return None


class SubtitleGeometry:
    """Rasterize glyphs with a local font and emit untextured opaque rectangles."""

    def __init__(self, track, font_path):
        from PIL import Image, ImageDraw, ImageFont

        self.image, self.draw = Image, ImageDraw
        self.font = ImageFont.truetype(str(font_path), 16)
        self.track = track
        self.raster = lru_cache(maxsize=8)(self._raster)

    def rectangles_at(self, tick):
        cue = self.track.cue_at(tick)
        return self.raster(cue.text) if cue is not None else ()

    def _raster(self, text):
        mask = self.image.new('L', (PANEL_WIDTH, PANEL_HEIGHT))
        draw = self.draw.Draw(mask)
        layout = dict(font=self.font, spacing=3, align='center')
        left, top, right, bottom = draw.multiline_textbbox((0, 0), text, **layout)
        width, height = right - left, bottom - top
        if width > PANEL_WIDTH - 8 or height > PANEL_HEIGHT - 6:
            raise ValueError('A subtitle is too long for the preview caption area. Split it into shorter cues.')
        center = ((PANEL_WIDTH - width) // 2 - left, (PANEL_HEIGHT - height) // 2 - top)
        draw.multiline_text(center, text, fill=255, **layout)

        def rect(x0, y0, x1, y1, color):
            return ((PANEL_X + x0) * UNIT, (PANEL_Y + y0) * UNIT,
                    (PANEL_X + x1) * UNIT, (PANEL_Y + y1) * UNIT, color)

        rectangles = [rect(0, 0, PANEL_WIDTH, PANEL_HEIGHT, 0xff18212d)]
        pixels = mask.tobytes()
        for y in range(PANEL_HEIGHT):
            start = None
            row = pixels[y * PANEL_WIDTH:(y + 1) * PANEL_WIDTH]
            for x, value in enumerate(row + b'\0'):
                if value >= 128:
                    if start is None:
                        start = x
                elif start is not None:
                    rectangles.append(rect(start, y, x, y + 1, 0xffffffff))
                    start = None
        return tuple(rectangles)
