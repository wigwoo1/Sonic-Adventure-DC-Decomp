"""Combine preview sound effects and voices into one native PCM stream."""

from host_voice_cues import FRAMES_PER_TICK
from host_windows_audio import F


class MixLane:
    def __init__(self, stream):
        self.stream = stream
        self.clips = []

    def submit(self, samples, *, start_frame=0):
        self.clips.append((samples, start_frame * 2))
        return True

    def discard_queued(self):
        self.stream.discard_queued()
        self.clips.clear()

    def mix_into(self, block):
        remaining = []
        samples_mixed = 0
        for samples, start in self.clips:
            count = min(len(block), len(samples) - start)
            for index in range(count):
                block[index] += samples[start + index]
            samples_mixed = max(samples_mixed, count)
            end = start + count
            if end < len(samples):
                remaining.append((samples, end))
        self.clips = remaining
        return samples_mixed // 2


class PreviewAudioMixer:
    def __init__(self, stream):
        self.stream = stream
        self.voice = MixLane(stream)
        self.effects = MixLane(stream)
        self.overlap = self.dropped = 0
        self.submitted = False

    def render(self):
        if not (self.voice.clips or self.effects.clips):
            return
        block = (F * (2 * FRAMES_PER_TICK))()
        voice_frames = self.voice.mix_into(block)
        effect_frames = self.effects.mix_into(block)
        if self.stream.submit(block):
            self.overlap += min(voice_frames, effect_frames)
            self.submitted = True
        else:
            self.dropped += FRAMES_PER_TICK

    def finish(self):
        while self.voice.clips or self.effects.clips:
            self.render()
        if self.submitted:
            self.stream.drain()
