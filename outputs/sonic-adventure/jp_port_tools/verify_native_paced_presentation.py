"""Drive the authored direct renderer with the Win32 scheduler and synthetic triangles."""

import argparse
from contextlib import ExitStack
import ctypes as C
from ctypes import wintypes
import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import time

from native_gpu_test_support import Config, Failure, GPU, Report
from native_packet_test_support import bind
from native_texture_test_support import Runtime
from native_video_test_support import Video
from verify_native_gpu import png


I = C.c_int
P = C.c_void_p
Q = C.c_uint64
S = C.c_size_t
U = C.c_uint32


class Timing(C.Structure):
    _fields_ = [(name, U) for name in (
        'simulation_hz', 'presentation_hz', 'simulation_phase', 'presentation_phase')]


class Clock(C.Structure):
    _fields_ = [('timing', Timing), ('timer', P), ('frequency', Q),
                ('last_counter', Q), ('remainder', Q)]


class Batch(C.Structure):
    _fields_ = [(name, U) for name in (
        'simulation_steps', 'presentation_intervals', 'interpolation_numerator')]


class TriangleQueue:
    """Submit one authored colored triangle to the retained native frame queue."""

    def __init__(self, lib):
        self.reserve = bind(lib, 'jp_queue_reserve', I, U, U)
        self.context = bind(lib, 'jp_queue_set_context', I, U, P)
        self.enter = bind(lib, 'njGetkmPointer', None)
        self.leave = bind(lib, 'njSetkmPointer', None)
        self.start = bind(lib, 'njStartVertexNonTexOpaque', P)
        self.end = bind(lib, 'njEndVertex', None, P)
        self.submit = bind(lib, 'jp_frames_submit', I, C.POINTER(Q))
        self.status = bind(lib, 'jp_queue_status', I)
        self.release = bind(lib, 'jp_frame_release', I, Q)
        self.live_frames = bind(lib, 'jp_frames_live_count', U)

    def record(self, raw):
        if self.reserve(0, 1 + len(raw) // 32) or self.context(0, (U * 4)(0x80000002, 0xe0800000, 0x208000c0, 0)):
            raise RuntimeError('Could not prepare the preview geometry queue')
        self.enter()
        try:
            target = self.start()
            if not target:
                raise RuntimeError('Could not acquire native triangle storage')
            C.memmove(target, bytes(raw), len(raw))
            self.end(target + len(raw))
        finally:
            self.leave()

    @staticmethod
    def rectangle_packets(rectangles):
        raw = bytearray()
        for left, top, right, bottom, color in rectangles:
            for flag, x, y in ((0xe0000000, left, top), (0xe0000000, right, top),
                                (0xe0000000, left, bottom), (0xf0000000, right, bottom)):
                raw.extend(struct.pack('<I5fII', flag, x, y, 1, 0, 0, color, 0))
        return raw

    def record_rectangles(self, rectangles):
        if rectangles:
            self.record(self.rectangle_packets(rectangles))

    def capture(self, step, offset=None, rectangles=()):
        if offset is None:
            offset = 8 * math.sin(step * math.pi / 90)
        raw = bytearray()
        for flags, x, y, color in ((0xe0000000, 10, 49, 0xff68d5ff),
                                   (0xe0000000, 32, 10, 0xfff9da71),
                                   (0xf0000000, 54, 49, 0xffaa7aff)):
            raw.extend(struct.pack('<I5fII', flags, x + offset, y, 1, 0, 0, color, 0))
        raw.extend(self.rectangle_packets(rectangles))
        self.record(raw)
        frame_id = Q()
        if self.status() or self.submit(C.byref(frame_id)):
            raise RuntimeError('Could not retain a native triangle frame')
        return frame_id.value


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(workspace, baseline, compiler, output):
    project = workspace / 'outputs/sonic-adventure'
    source = project / 'native'
    scripts = project / 'jp_port_tools'
    manifest = baseline / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    assert proof['exit_code'] == proof['diagnostic_bytes'] == 0
    for name, checksum in proof['authored_source_sha256'].items():
        assert sha(workspace / name) == checksum, name
    renderer_path = Path(proof['DLL'])
    frames_path = Path(proof['frames_DLL'])
    assert sha(renderer_path) == proof['DLL_sha256']
    assert sha(frames_path) == proof['frames_DLL_sha256']

    output.mkdir()
    dll = output / 'host_frame_timing_win32.dll'
    exports = ['host_frame_timing_win32_' + name for name in ('open', 'close', 'next')]
    subprocess.run([str(compiler), '-shared', '-std=c17', '-O2', '-Wall', '-Wextra', '-Werror',
                    '-fuse-ld=lld', str(source / 'host_frame_timing.c'),
                    str(source / 'host_frame_timing_win32.c'), '-Wl,user32.lib',
                    *('-Wl,/export:' + name for name in exports), '-o', str(dll)], check=True)
    timer = C.CDLL(str(dll))
    clock_open = bind(timer, exports[0], I, C.POINTER(Clock), U, U)
    clock_close = bind(timer, exports[1], None, C.POINTER(Clock))
    clock_next = bind(timer, exports[2], I, C.POINTER(Clock), C.POINTER(Batch))
    peek = bind(C.WinDLL('user32'), 'PeekMessageW', I, C.POINTER(wintypes.MSG), P, U, U, U)

    with ExitStack() as cleanup:
        runtime = Runtime(frames_path)
        lib = runtime.dll
        video = Video(lib)
        assert video.init(64, 64, 0xff142030, 1) == 0
        cleanup.callback(video.shutdown)
        assert runtime.init(8, 128, 2 << 20) == 0
        cleanup.callback(runtime.shutdown)
        assert bind(lib, 'jp_queue_initialize', I, S)(2 << 20) == 0
        cleanup.callback(bind(lib, 'jp_queue_shutdown', None))
        assert bind(lib, 'jp_frames_initialize', I, U, U, S)(8, 8, 2 << 20) == 0
        frames_shutdown = bind(lib, 'jp_frames_shutdown', I)
        queue = TriangleQueue(lib)

        gpu = GPU(renderer_path)
        cleanup.callback(gpu.close, gpu.handle)
        renderer = gpu.lib
        window = P()
        failure = Failure()
        open_window = bind(renderer, 'jp_window_open', I, P, U, U, I, P, P)
        pump = bind(renderer, 'jp_window_pump', I, P)
        draw = bind(renderer, 'jp_window_render_configured_frame', I, P, Q, P, P, P)
        present = bind(renderer, 'jp_window_present', I, P, U, P)
        count = bind(renderer, 'jp_window_presented', Q, P)
        readback = bind(renderer, 'jp_window_readback', I, P, P, S, P)
        width, height = 320, 320
        assert open_window(gpu.handle, width, height, 1, C.byref(window), C.byref(failure)) == 0
        cleanup.callback(bind(renderer, 'jp_window_close', None, P), window)
        config = Config.make(width, height, textures=0)
        config.clear_rgba[:] = (0.04, 0.065, 0.11, 1.0)
        report = Report()

        def render(step):
            frame_id = queue.capture(step)
            try:
                rc = draw(window, frame_id, C.byref(config), C.byref(report), C.byref(failure))
                assert rc == 0, (rc, failure.code, failure.batch, failure.hresult)
                assert report.triangles == report.draw_calls == 1
                assert report.texture_uploads == report.shader_texture_bindings == 0
            finally:
                assert queue.release(frame_id) == 0

        def show():
            rc = present(window, 0, C.byref(failure))
            assert rc == 0, (rc, failure.code, failure.hresult)

        assert pump(window) == 1
        render(0)
        show()
        results = []
        for fps in (60, 120, 240):
            clock = Clock()
            batch = Batch()
            assert clock_open(C.byref(clock), 60, fps)
            origin = clock.last_counter
            initial_presents = count(window)
            steps = intervals = presents = 0
            timeout = time.monotonic() + 10
            try:
                while clock.last_counter - origin < clock.frequency:
                    assert time.monotonic() < timeout, 'One-second pacing sample exceeded ten seconds'
                    event = clock_next(C.byref(clock), C.byref(batch))
                    if event == 0:
                        assert not peek(C.byref(wintypes.MSG()), None, 0x12, 0x12, 0)
                        assert pump(window) == 1
                        continue
                    assert event == 1, event
                    steps += batch.simulation_steps
                    intervals += batch.presentation_intervals
                    if batch.presentation_intervals:
                        render(steps)
                        show()
                        presents += 1
                elapsed = (clock.last_counter - origin) * 1_000_000_000 // clock.frequency
                assert steps == elapsed * 60 // 1_000_000_000
                assert intervals == elapsed * fps // 1_000_000_000
                assert 0 < presents <= intervals and presents == count(window) - initial_presents
                results.append(dict(target_fps=fps, elapsed_ns=elapsed, simulation_steps=steps,
                                    presentation_intervals=intervals, dxgi_presents=presents,
                                    coalesced_intervals=intervals - presents))
            finally:
                clock_close(C.byref(clock))

        render(17)
        pixels = C.create_string_buffer(width * height * 4)
        assert readback(window, pixels, len(pixels), C.byref(failure)) == 0
        raw = pixels.raw
        center = (height // 2 * width + width // 2) * 4
        assert raw[center:center + 4] != raw[:4] and raw[center + 3] == raw[3] == 255
        show()
        screenshot = output / 'paced-presentation-backbuffer.png'
        png(screenshot, width, height, raw)
        assert queue.live_frames() == 0
        assert frames_shutdown() == 0

    result = dict(scope='synthetic paced DXGI presentation on Windows', results=results,
                  screenshot_sha256=sha(screenshot), scheduler_dll_sha256=sha(dll),
                  renderer_baseline_manifest_sha256=sha(manifest),
                  renderer_sha256=sha(renderer_path), frames_sha256=sha(frames_path),
                  compiler_sha256=sha(compiler), gameplay_verified=False,
                  source_sha256={p.relative_to(workspace).as_posix(): sha(p) for p in (
                      scripts / Path(__file__).name, source / 'host_frame_timing.c',
                      source / 'host_frame_timing.h', source / 'host_frame_timing_win32.c',
                      source / 'host_frame_timing_win32.h')})
    evidence = json.dumps(result, indent=2)
    (output / 'verification.json').write_text(evidence + '\n', encoding='utf-8')
    print(evidence)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ('workspace', 'baseline', 'compiler', 'output'):
        parser.add_argument('--' + argument, type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.baseline.resolve(), args.compiler.resolve(), args.output.resolve())
