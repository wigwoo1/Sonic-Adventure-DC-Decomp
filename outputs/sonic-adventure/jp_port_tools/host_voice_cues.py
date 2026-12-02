"""Preload local speech and schedule it on the subtitle simulation clock."""

from array import array
import subprocess
import sys
import wave

from host_windows_audio import F, SAMPLE_RATE


FRAMES_PER_TICK = SAMPLE_RATE // 60
MAX_CLIP_FRAMES = SAMPLE_RATE * 5
MAX_PRELOAD_FRAMES = SAMPLE_RATE * 40
VOICE_QUEUE_FRAMES = MAX_CLIP_FRAMES * 2
MAX_ADX_BYTES = 1024 * 1024


def load_adx(path, ffmpeg, remaining_frames):
    if ffmpeg is None:
        raise ValueError('ADX voices require --voice-ffmpeg with the path to FFmpeg.')
    if not ffmpeg.is_file():
        raise ValueError('The specified FFmpeg executable could not be found.')
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_ADX_BYTES:
        raise ValueError(f'Voice ADX {path.name} must be a local file of up to 1 MiB.')
    # Request slightly beyond the clip limit so long inputs can be rejected.
    command = [str(ffmpeg.resolve()), '-nostdin', '-hide_banner', '-loglevel', 'error',
               '-err_detect', 'explode', '-protocol_whitelist', 'file', '-f', 'adx', '-i', str(path),
               '-map', '0:a:0', '-t', '5.05', '-ac', '2', '-ar', str(SAMPLE_RATE),
               '-c:a', 'pcm_f32le', '-f', 'f32le', 'pipe:1']
    try:
        decoded = subprocess.run(command, capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError(f'Could not run FFmpeg for voice ADX {path.name}.') from error
    frames, remainder = divmod(len(decoded.stdout), 8)
    if decoded.returncode or decoded.stderr or remainder or not frames:
        raise ValueError(f'Could not decode voice ADX {path.name}.')
    if frames > MAX_CLIP_FRAMES:
        raise ValueError('Each voice ADX must contain up to five seconds of audio.')
    if frames > remaining_frames:
        raise ValueError('A voice track can preload up to 40 seconds of unique audio.')
    return (F * (2 * frames)).from_buffer_copy(decoded.stdout)


def load_wav(path, remaining_frames):
    try:
        with wave.open(str(path), 'rb') as wav:
            frames, channels = wav.getnframes(), wav.getnchannels()
            if (wav.getframerate() != SAMPLE_RATE or wav.getsampwidth() != 2 or
                    channels not in (1, 2) or wav.getcomptype() != 'NONE'):
                raise ValueError('Voice WAVs must be 48 kHz, PCM16 mono or stereo.')
            if not 0 < frames <= MAX_CLIP_FRAMES:
                raise ValueError('Each voice WAV must contain up to five seconds of audio.')
            if frames > remaining_frames:
                raise ValueError('A voice track can preload up to 40 seconds of unique audio.')
            data = wav.readframes(frames)
    except (wave.Error, EOFError) as error:
        raise ValueError(f'Could not decode voice WAV {path.name}.') from error
    if len(data) != frames * channels * 2:
        raise ValueError(f'The voice WAV {path.name} is truncated.')
    pcm = array('h')
    pcm.frombytes(data)
    if sys.byteorder != 'little':
        pcm.byteswap()
    clip = (F * (2 * frames))()
    for index in range(frames):
        clip[2 * index] = pcm[channels * index] / 32768
        clip[2 * index + 1] = pcm[channels * index + channels - 1] / 32768
    return clip


def load_voices(track, ffmpeg=None):
    clips = {}
    total_frames = 0
    for cue in track.cues:
        if cue.voice is None:
            continue
        if cue.voice not in clips:
            remaining_frames = MAX_PRELOAD_FRAMES - total_frames
            if cue.voice.suffix.lower() == '.adx':
                clip = load_adx(cue.voice, ffmpeg, remaining_frames)
            else:
                clip = load_wav(cue.voice, remaining_frames)
            clips[cue.voice] = clip
            total_frames += len(clip) // 2
        if len(clips[cue.voice]) // 2 > (cue.end_tick - cue.start_tick) * FRAMES_PER_TICK:
            raise ValueError(f'The voice clip {cue.voice.name} is longer than its subtitle cue.')
    return clips


class VoiceTimeline:
    def __init__(self, track, clips, stream):
        self.track, self.clips, self.stream = track, clips, stream
        self.current = None
        self.events = []
        self.dropped = 0

    def switch_track(self, track, clips, tick):
        self.stream.discard_queued()
        self.track, self.clips = track, clips
        self.current = None
        self.advance(tick)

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
