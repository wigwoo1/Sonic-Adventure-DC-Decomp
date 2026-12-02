"""Preload a newly selected local subtitle/voice track off the render thread."""

from concurrent.futures import ThreadPoolExecutor
import sys
import time

from host_subtitles import read_language_preference, select_subtitle_track
from host_voice_cues import load_voices


class LiveSubtitleSelection:
    def __init__(self, library, settings, *, audio, ffmpeg):
        self.library, self.settings = library, settings
        self.audio, self.ffmpeg = audio, ffmpeg
        self.requested = self.attempted = read_language_preference(settings)
        self.next_check = 0
        self.pending = None
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='subtitle-load')

    def close(self):
        self.worker.shutdown(wait=False, cancel_futures=True)

    def load(self, language):
        track = select_subtitle_track(self.library, language)
        return track, load_voices(track, self.ffmpeg) if self.audio else {}

    def poll(self):
        now = time.monotonic()
        if now >= self.next_check:
            self.requested = read_language_preference(self.settings)
            self.next_check = now + 0.1
        ready = None
        if self.pending is not None and self.pending.done():
            completed, self.pending = self.pending, None
            self.requested = read_language_preference(self.settings)
            if self.attempted == self.requested:
                try:
                    ready = self.requested, *completed.result()
                except (OSError, ValueError, RuntimeError) as error:
                    print(f'Preview language change deferred. {error}', file=sys.stderr, flush=True)
            else:
                self.attempted = None
        if self.pending is None and self.requested is not None and self.requested != self.attempted:
            self.attempted = self.requested
            self.pending = self.worker.submit(self.load, self.requested)
        return ready
