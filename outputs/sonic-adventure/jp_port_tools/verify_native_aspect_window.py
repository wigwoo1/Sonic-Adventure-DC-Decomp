"""Compare GPU aspect composition to independent backbuffer pixel expectations."""

import argparse
from contextlib import ExitStack
import ctypes as C
import json
from pathlib import Path
import struct

from build_native_aspect_window import sha
from native_gpu_test_support import Config, Failure, GPU, Report
from native_packet_test_support import bind
from native_texture_test_support import Runtime
from native_video_test_support import Video
from verify_native_gpu import png


I, P, Q, S, U = C.c_int, C.c_void_p, C.c_uint64, C.c_size_t, C.c_uint32


def verify(workspace, build, output):
    manifest = build / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    assert proof['status'] == 'aspect_compositor_compiled'
    for name, checksum in proof['authored_source_sha256'].items():
        assert sha(workspace / name) == checksum, name
    dll, frames = Path(proof['DLL']), Path(proof['frames_DLL'])
    assert sha(dll) == proof['DLL_sha256'] and sha(frames) == proof['frames_DLL_sha256']
    output.mkdir()

    with ExitStack() as cleanup:
        texture = Runtime(frames)
        lib = texture.dll
        video = Video(lib)
        assert video.init(64, 64, 0xff142030, 1) == 0
        cleanup.callback(video.shutdown)
        assert texture.init(8, 128, 2 << 20) == 0
        cleanup.callback(texture.shutdown)
        assert bind(lib, 'jp_queue_initialize', I, S)(2 << 20) == 0
        cleanup.callback(bind(lib, 'jp_queue_shutdown', None))
        assert bind(lib, 'jp_frames_initialize', I, U, U, S)(8, 8, 2 << 20) == 0
        assert bind(lib, 'jp_queue_reserve', I, U, U)(0, 4) == 0
        assert bind(lib, 'jp_queue_set_context', I, U, P)(
            0, (U * 4)(0x80000002, 0xe0800000, 0x208000c0, 0)) == 0
        bind(lib, 'njGetkmPointer', None)()
        target = bind(lib, 'njStartVertexNonTexOpaque', P)()
        assert target
        triangle = b''.join(struct.pack('<I5fII', flags, x, y, 1, 0, 0, color, 0)
                            for flags, x, y, color in ((0xe0000000, 10, 49, 0xffffa16e),
                                                        (0xe0000000, 32, 10, 0xff89e2a0),
                                                        (0xf0000000, 54, 49, 0xff83a2ff)))
        C.memmove(target, triangle, len(triangle))
        bind(lib, 'njEndVertex', None, P)(target + len(triangle))
        bind(lib, 'njSetkmPointer', None)()
        assert bind(lib, 'jp_queue_status', I)() == 0
        frame = Q()
        assert bind(lib, 'jp_frames_submit', I, C.POINTER(Q))(C.byref(frame)) == 0

        gpu = GPU(dll)
        cleanup.callback(gpu.close, gpu.handle)
        renderer = gpu.lib
        window = P()
        failure = Failure()
        assert bind(renderer, 'jp_window_open', I, P, U, U, I, P, P)(
            gpu.handle, 320, 240, 1, C.byref(window), C.byref(failure)) == 0
        cleanup.callback(bind(renderer, 'jp_window_close', None, P), window)
        pump = bind(renderer, 'jp_window_pump', I, P)
        resize = bind(renderer, 'jp_window_resize', I, P, U, U, P)
        draw = bind(renderer, 'jp_window_render_aspect_frame', I, P, Q, P, U, U, P, P, P)
        read = bind(renderer, 'jp_window_readback', I, P, P, S, P)
        count = bind(renderer, 'jp_window_presented', Q, P)
        present = bind(renderer, 'jp_window_present', I, P, U, P)
        results = []
        cases = [((320, 240), (16, 9), (0, 30, 320, 180)),
                 ((321, 180), (4, 3), (40, 0, 240, 180)),
                 ((321, 180), (0, 0), (0, 0, 321, 180)),
                 ((256, 144), (16, 9), (0, 0, 256, 144))]

        for size, aspect, wanted in cases:
            assert resize(window, *size, C.byref(failure)) == 0 and pump(window) == 1
            width, height = size
            left, top, content_width, content_height = wanted
            settings = Config.make(content_width, content_height, textures=0)
            settings.clear_rgba[:] = (0.04, 0.065, 0.11, 1.0)
            rc, reference, reference_report, _ = gpu.image(frame.value, settings)
            assert rc == 0 and reference_report.triangles == 1
            rect, report = (U * 4)(), Report()
            before = count(window)
            rc = draw(window, frame.value, C.byref(settings), *aspect, rect,
                      C.byref(report), C.byref(failure))
            assert rc == 0, (rc, failure.code, failure.hresult)
            assert tuple(rect) == wanted and count(window) == before
            assert (report.width, report.height) == (content_width, content_height)
            assert report.shader_texture_bindings == report.shader_sampler_bindings == 0
            pixels = C.create_string_buffer(width * height * 4)
            assert read(window, pixels, len(pixels), C.byref(failure)) == 0
            expected = bytearray(b'\x00\x00\x00\xff' * (width * height))
            for y in range(content_height):
                start = ((y + top) * width + left) * 4
                row = y * content_width * 4
                expected[start:start + content_width * 4] = reference[row:row + content_width * 4]
            assert pixels.raw == expected, (size, aspect)
            if len(results) == 0:
                png(output / '16x9-letterbox-backbuffer.png', width, height, pixels.raw)
            assert present(window, 0, C.byref(failure)) == 0 and count(window) == before + 1
            results.append(dict(output_size=size, aspect=aspect, content_rect=wanted,
                                pixels_compared=width * height))

        settings.budget = 1
        rect_before, report_before = tuple(rect), bytes(report)
        for aspect, error in (((0, 9), 1), ((0xffffffff, 1), 1), ((4, 3), 7)):
            assert draw(window, frame.value, C.byref(settings), *aspect, rect,
                        C.byref(report), C.byref(failure)) == error
            assert tuple(rect) == rect_before and bytes(report) == report_before
        assert bind(lib, 'jp_frame_release', I, Q)(frame.value) == 0
        assert bind(lib, 'jp_frames_shutdown', I)() == 0

    result = dict(cases=results, rejection_checks=3, visible_dxgi_presents=len(results),
                  aspect_build_sha256=sha(manifest), renderer_sha256=sha(dll),
                  screenshot_sha256=sha(output / '16x9-letterbox-backbuffer.png'),
                  verifier_sha256=sha(Path(__file__).resolve()), playable=False)
    evidence = json.dumps(result, indent=2)
    (output / 'verification.json').write_text(evidence + '\n')
    print(evidence)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.output.resolve())
