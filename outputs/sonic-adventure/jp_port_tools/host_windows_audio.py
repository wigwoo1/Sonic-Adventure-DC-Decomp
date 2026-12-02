"""Own a native Windows PCM stream for the preview."""

import ctypes as C

from native_packet_test_support import bind


I, U, Q, P, F = C.c_int32, C.c_uint32, C.c_uint64, C.c_void_p, C.c_float
JP_AUDIO_STATE, JP_AUDIO_THREAD, JP_AUDIO_TIMEOUT, JP_AUDIO_QUEUE = 2, 3, 10, 11
WAIT_MS = 5000
SAMPLE_RATE = 48000


class Config(C.Structure):
    _fields_ = [(name, U) for name in ('bytes', 'rate', 'capacity_frames', 'latency_ms', 'timeout_ms', 'muted')]
    _fields_ += [('gain', F), ('reserved', U)]


class Info(C.Structure):
    _fields_ = [(name, Q) for name in (
        'submitted', 'consumed', 'silence', 'discarded', 'events', 'clock_position',
        'clock_frequency', 'source_hash', 'clipped_samples', 'client_frames', 'last_user_frame')]
    _fields_ += [(name, U) for name in (
        'state', 'status', 'os_error', 'rate', 'capacity_frames', 'queued_frames',
        'device_buffer_frames', 'channels', 'worker_live', 'creator_thread', 'worker_thread', 'session_muted')]
    _fields_ += [('stream_latency_hns', Q)]


class WindowsAudio:
    def __init__(self, path, *, muted=False, capacity_frames=8192):
        self.library = C.CDLL(str(path))
        open_stream = bind(self.library, 'jp_audio_open', I, C.POINTER(Config))
        self.submit_pcm = bind(self.library, 'jp_audio_submit', I, P, U)
        self.drain_pcm = bind(self.library, 'jp_audio_drain', I, U)
        self.close_pcm = bind(self.library, 'jp_audio_close', I, U)
        self.snapshot = bind(self.library, 'jp_audio_snapshot', I, C.POINTER(Info))
        self.closed = False
        config = Config(C.sizeof(Config), SAMPLE_RATE, capacity_frames, 40, WAIT_MS, muted, 1, 0)
        code = open_stream(C.byref(config))
        if code:
            if code not in (JP_AUDIO_STATE, JP_AUDIO_THREAD):
                self.close()
            raise RuntimeError(f'Could not open the Windows audio stream ({code})')

    def __enter__(self):
        return self

    def __exit__(self, _kind, _error, _trace):
        self.close()

    def submit(self, samples, *, start_frame=0):
        frames = len(samples) // 2 - start_frame
        code = self.submit_pcm(C.byref(samples, start_frame * 2 * C.sizeof(F)), frames)
        if code not in (0, JP_AUDIO_QUEUE):
            raise RuntimeError(f'Could not queue preview audio ({code})')
        return code == 0

    def drain(self):
        code = self.drain_pcm(WAIT_MS)
        if code:
            raise RuntimeError(f'Could not drain preview audio ({code})')

    def discard_queued(self):
        code = bind(self.library, 'jp_audio_discard_queued', I)()
        if code:
            raise RuntimeError(f'Could not discard queued preview audio ({code})')

    def info(self):
        status = Info()
        code = self.snapshot(C.byref(status))
        if code:
            raise RuntimeError(f'Could not inspect preview audio ({code})')
        return status

    def close(self):
        if self.closed:
            return
        code = self.close_pcm(WAIT_MS)
        if code == JP_AUDIO_TIMEOUT:
            code = self.close_pcm(WAIT_MS)
        if code:
            raise RuntimeError(f'Could not close preview audio ({code})')
        self.closed = True

    def summary(self):
        info = self.info()
        return dict(submitted_frames=info.submitted, consumed_frames=info.consumed,
                    queued_frames=info.queued_frames, pcm_hash=f'{info.source_hash:016x}',
                    sample_rate=info.rate, muted=bool(info.session_muted))


class ResetCue:
    """An authored 40 ms stereo confirmation tone with a short attack and release."""

    def __init__(self, stream):
        self.stream = stream
        frames, period, ramp = 1920, 80, 240
        self.samples = (F * (2 * frames))()
        for index in range(frames):
            wave = 1 - abs(2 * (index % period) / (period // 2) - 2)
            envelope = min(index, frames - index - 1, ramp) / ramp
            self.samples[index * 2] = self.samples[index * 2 + 1] = wave * envelope / 10
        self.accepted = self.dropped = 0

    def trigger(self):
        if self.stream.submit(self.samples):
            self.accepted += 1
        else:
            self.dropped += 1

    def finish(self):
        if self.accepted:
            self.stream.drain()
        return dict(accepted_cues=self.accepted, dropped_cues=self.dropped,
                    **self.stream.summary())
