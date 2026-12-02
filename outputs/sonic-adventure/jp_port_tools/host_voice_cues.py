"""Preload local WAV speech and schedule it on the subtitle simulation clock."""

from array import array
import sys
import wave

from host_windows_audio import F, SAMPLE_RATE


FRAMES_PER_TICK = SAMPLE_RATE // 60
MAX_CLIP_FRAMES = SAMPLE_RATE * 5
MAX_PRELOAD_FRAMES = SAMPLE_RATE * 40
VOICE_QUEUE_FRAMES = MAX_CLIP_FRAMES * 2


def load_voices(track):
    clips = {}
    total_frames = 0
    for cue in track.cues:
        if cue.voice is None:
            continue
        if cue.voice not in clips:
            try:
                with wave.open(str(cue.voice), 'rb') as wav:
                    frames, channels = wav.getnframes(), wav.getnchannels()
                    if (wav.getframerate() != SAMPLE_RATE or wav.getsampwidth() != 2 or
                            channels not in (1, 2) or wav.getcomptype() != 'NONE'):
                        raise ValueError('Voice WAVs must be 48 kHz, PCM16 mono or stereo.')
                    if not 0 < frames <= MAX_CLIP_FRAMES:
                        raise ValueError('Each voice WAV must contain up to five seconds of audio.')
                    if total_frames + frames > MAX_PRELOAD_FRAMES:
                        raise ValueError('A voice track can preload up to 40 seconds of unique audio.')
                    data = wav.readframes(frames)
            except (wave.Error, EOFError) as error:
                raise ValueError(f'Could not decode voice WAV {cue.voice.name}.') from error
            if len(data) != frames * channels * 2:
                raise ValueError(f'The voice WAV {cue.voice.name} is truncated.')
            pcm = array('h')
            pcm.frombytes(data)
            if sys.byteorder != 'little':
                pcm.byteswap()
            clip = (F * (2 * frames))()
            for index in range(frames):
                clip[2 * index] = pcm[channels * index] / 32768
                clip[2 * index + 1] = pcm[channels * index + channels - 1] / 32768
            clips[cue.voice] = clip
            total_frames += frames
        if len(clips[cue.voice]) // 2 > (cue.end_tick - cue.start_tick) * FRAMES_PER_TICK:
            raise ValueError(f'The voice WAV {cue.voice.name} is longer than its subtitle cue.')
    return clips


class VoiceTimeline:
    def __init__(self, track, clips, stream):
        self.track, self.clips, self.stream = track, clips, stream
        self.current = None
        self.events = []
        self.dropped = 0

    def advance(self, tick):
        cue = self.track.cue_at(tick)
        if cue == self.current:
            return
        self.current = cue
        if cue is None or cue.voice is None:
            return
        pcm = self.clips[cue.voice]
        start_frame = (tick - cue.start_tick) * FRAMES_PER_TICK
        frames = len(pcm) // 2 - start_frame
        if frames <= 0:
            return
        if not self.stream.submit(pcm, start_frame=start_frame):
            self.dropped += 1
            return
        self.events.append(dict(cue_tick=cue.start_tick, submitted_tick=tick,
                                skipped_frames=start_frame, frames=frames))

    def finish(self):
        if self.events:
            self.stream.drain()
        return dict(voice_cues=self.events, dropped_voice_cues=self.dropped, **self.stream.summary())
