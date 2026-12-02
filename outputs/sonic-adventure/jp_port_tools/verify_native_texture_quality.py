"""Verify rendered pixels and upload sizes for the authored texture presets."""

import argparse
from contextlib import ExitStack, contextmanager
import ctypes as C
from fractions import Fraction
import json
from pathlib import Path
import struct

from build_native_aspect_window import sha
from native_gpu_test_support import Config, Failure, GPU, Report
from native_packet_test_support import bind
from native_texture_test_support import Info, List, Name, Record, Runtime, field
from native_video_test_support import Video
from verify_native_gpu import png
from verify_native_texels import positions


I, P, Q, S, U = C.c_int, C.c_void_p, C.c_uint64, C.c_size_t, C.c_uint32


def expected_checkerboard(side):
    values = []
    for y in range(side):
        for x in range(side):
            left, right = Fraction(8 * x, side), Fraction(8 * (x + 1), side)
            top, bottom = Fraction(8 * y, side), Fraction(8 * (y + 1), side)
            red_area = sum(max(0, min(right, sx + 1) - max(left, sx)) *
                           max(0, min(bottom, sy + 1) - max(top, sy))
                           for sy in range(8) for sx in range(8) if (sx + sy) % 2 == 0)
            red_fraction = red_area / ((right - left) * (bottom - top))
            values.append((int(255 * red_fraction + Fraction(1, 2)), 0,
                           int(255 * (1 - red_fraction) + Fraction(1, 2)), 255))
    return values


@contextmanager
def checkerboard_frame(frames):
    """Own the authored texture and retained triangle until the caller is done."""
    def checked_cleanup(function, *args):
        assert function(*args) == 0

    with ExitStack() as cleanup:
        runtime = Runtime(frames)
        lib = runtime.dll
        video = Video(lib)
        assert video.init(64, 64, 0xff142030, 1) == 0
        cleanup.callback(video.shutdown)
        assert runtime.init(8, 128, 2 << 20) == 0
        cleanup.callback(runtime.shutdown)
        assert bind(lib, 'jp_queue_initialize', I, S)(2 << 20) == 0
        cleanup.callback(bind(lib, 'jp_queue_shutdown', None))
        assert bind(lib, 'jp_frames_initialize', I, U, U, S)(8, 8, 2 << 20) == 0
        cleanup.callback(checked_cleanup, bind(lib, 'jp_frames_shutdown', I))

        source = bytearray(176)
        for side, offset in ((1, 6), (2, 8), (4, 16), (8, 48)):
            pixels = [0xf800 if (x + y) % 2 == 0 else 0x001f for x, y in positions(side, side)]
            struct.pack_into('<' + 'H' * len(pixels), source, offset, *pixels)
        info = Info()
        surface = info.texsurface
        surface.Type, surface.BitDepth, surface.PixelFormat = 0x10000, 1, 1 << 27
        surface.nWidth = surface.nHeight = 8
        surface.TextureSize, surface.fSurfaceFlags = len(source), 5
        assert runtime.copy(C.byref(info), C.create_string_buffer(bytes(source)), len(source)) == 0
        names = (Name * 1)()
        runtime.setname(C.byref(names[0]), None, 1000, 0)
        runtime.entry(field(names[0]), C.byref(info), 1000, 2, 0xffffffff)
        record = runtime.resolve(names[0].texaddr)
        runtime.param(record)
        assert runtime.status() == 0 and record
        tcw = Record.from_address(record).texparambuffer
        listing = List(names, 1)
        assert runtime.select(C.byref(listing)) == 1

        assert bind(lib, 'jp_queue_reserve', I, U, U)(0, 4) == 0
        assert bind(lib, 'jp_queue_set_context', I, U, P)(0, (U * 4)(
            0x8000000a, 0xe0800000, 0x20800400, tcw)) == 0
        assert bind(lib, 'jp_frames_prepare_texture', I, U)(tcw & 0x1fffff) == 0
        bind(lib, 'njGetkmPointer', None)()
        target = bind(lib, 'njStartVertexTexOpaque', P)()
        assert target
        triangle = b''.join(struct.pack('<I5fII', flags, x, y, 1, x / 64, y / 64, 0xff00ff00, 0)
                           for flags, x, y in ((0xe0000000, -64, -64), (0xe0000000, 192, -64),
                                               (0xf0000000, -64, 192)))
        C.memmove(target, triangle, len(triangle))
        bind(lib, 'njEndVertex', None, P)(target + len(triangle))
        bind(lib, 'njSetkmPointer', None)()
        frame = Q()
        assert bind(lib, 'jp_queue_status', I)() == 0
        assert bind(lib, 'jp_frames_submit', I, C.POINTER(Q))(C.byref(frame)) == 0

        cleanup.callback(checked_cleanup, bind(lib, 'jp_frame_release', I, Q), frame.value)
        yield runtime, frame


def verify(workspace, build, output):
    manifest = build / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    assert 'texture_quality_base_sha256' in proof
    for name, checksum in proof['authored_source_sha256'].items():
        assert sha(workspace / name) == checksum, name
    renderer, frames = Path(proof['DLL']), Path(proof['frames_DLL'])
    assert sha(renderer) == proof['DLL_sha256'] and sha(frames) == proof['frames_DLL_sha256']
    output.mkdir()
    results = []

    with ExitStack() as cleanup:
        _, frame = cleanup.enter_context(checkerboard_frame(frames))

        gpu = GPU(renderer)
        cleanup.callback(gpu.close, gpu.handle)
        window, error = P(), Failure()
        size = 192
        assert bind(gpu.lib, 'jp_window_open', I, P, U, U, I, P, P)(
            gpu.handle, size, size, 1, C.byref(window), C.byref(error)) == 0
        cleanup.callback(bind(gpu.lib, 'jp_window_close', None, P), window)
        assert bind(gpu.lib, 'jp_window_pump', I, P)(window) == 1
        draw = bind(gpu.lib, 'jp_window_render_texture_quality', I, P, Q, P, U, U, U, U, P, P, P, P)
        read = bind(gpu.lib, 'jp_window_readback', I, P, P, S, P)
        present = bind(gpu.lib, 'jp_window_present', I, P, U, P)
        config = Config.make(size, size)
        buffer = C.create_string_buffer(size * size * 4)
        for percent, side, texels in ((100, 8, 85), (75, 6, 46), (50, 4, 21), (25, 2, 5), (0, 1, 0)):
            rect, report, uploaded = (U * 4)(), Report(), Q()
            rc = draw(window, frame.value, C.byref(config), 0, 0, 100, percent, rect,
                      C.byref(report), C.byref(uploaded), C.byref(error))
            assert rc == 0 and uploaded.value == texels, (percent, rc, error.hresult, uploaded.value)
            assert report.texture_uploads == report.shader_sampler_bindings == bool(percent)
            if percent == 0:
                assert report.decoded_texels == report.shader_texture_bindings == 0
            assert read(window, buffer, len(buffer), C.byref(error)) == 0
            palette = expected_checkerboard(side) if percent else [(0, 255, 0, 255)]
            raw = buffer.raw
            for y in range(size):
                for x in range(size):
                    offset = (y * size + x) * 4
                    expected = palette[(y * side // size) * side + x * side // size]
                    actual = raw[offset:offset + 4]
                    assert max(abs(a - b) for a, b in zip(actual, expected)) <= 1, (
                        percent, x, y, tuple(actual), expected)
            if percent in (100, 75, 0):
                png(output / f'texture-quality-{percent}.png', size, size, raw)
            assert present(window, 0, C.byref(error)) == 0
            results.append(dict(texture_percent=percent, top_level=[side, side] if percent else None,
                                uploaded_texels=texels, decoded_texels=report.decoded_texels,
                                pixels_checked=size * size))

    result = dict(results=results, renderer_sha256=sha(renderer), frames_sha256=sha(frames),
                  manifest_sha256=sha(manifest), verifier_sha256=sha(Path(__file__).resolve()),
                  previews={path.name: sha(path) for path in sorted(output.glob('*.png'))},
                  synthetic_texture=True, playable=False)
    evidence = json.dumps(result, indent=2)
    (output / 'verification.json').write_text(evidence + '\n', encoding='utf-8')
    print(evidence)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.output.resolve())
