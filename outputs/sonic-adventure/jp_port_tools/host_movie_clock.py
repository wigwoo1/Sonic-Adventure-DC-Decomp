"""Track movie time using consumed PCM, continuing through a silent video tail."""

from contextlib import ExitStack
import time

from host_movie_audio import movie_audio
from host_windows_audio import WindowsAudio, SAMPLE_RATE


class MovieAudioClock:
    def __init__(self, library, decoder, movie, *, muted=False):
        self.resources = ExitStack()
        try:
            self.audio = self.resources.enter_context(WindowsAudio(library, muted=muted))
            self.blocks = self.resources.enter_context(movie_audio(decoder, movie))
        except BaseException:
            self.resources.close()
            raise
        self.pending = None
        self.ended = False
        self.tail_start = None
        self.tail_frames = 0
        self.maximum_queue = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.resources.close()

    def pump(self):
        info = self.audio.info()
        while not self.ended and info.queued_frames < 4096:
            if self.pending is None:
                self.pending = next(self.blocks, None)
                self.ended = self.pending is None
            if self.ended:
                break
            if not self.audio.submit(self.pending):
                break
            self.pending = None
            info = self.audio.info()
            self.maximum_queue = max(self.maximum_queue, info.queued_frames)
        info = self.audio.info()
        if self.ended and info.consumed == info.submitted and self.tail_start is None:
            self.tail_start = time.perf_counter()
            self.tail_frames = info.consumed
        return info

    def seconds(self):
        info = self.pump()
        if self.tail_start is not None:
            return self.tail_frames / SAMPLE_RATE + time.perf_counter() - self.tail_start
        return info.consumed / SAMPLE_RATE

    def summary(self):
        info = self.audio.info()
        return dict(self.audio.summary(), source_ended=self.ended,
                    silence_frames=info.silence, device_clock_position=info.clock_position,
                    device_clock_frequency=info.clock_frequency,
                    silent_tail_started=self.tail_start is not None,
                    maximum_queue_frames=self.maximum_queue)
