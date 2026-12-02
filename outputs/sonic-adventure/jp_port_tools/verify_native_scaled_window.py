"""Verify GPU render scaling using the existing synthetic aspect fixture."""

import argparse
import ctypes as C
import json
from pathlib import Path
from unittest.mock import patch

from build_native_aspect_window import sha
from native_gpu_test_support import Config, Failure, Report
from verify_native_gpu import png
import verify_native_aspect_window as aspect_check


def verify(workspace, build, output):
    output.mkdir()
    cases = []
    latest_gpu = None

    class ObservedGPU(aspect_check.GPU):
        def __init__(self, path):
            nonlocal latest_gpu
            super().__init__(path)
            latest_gpu = self

    original_bind = aspect_check.bind

    def with_scaling(lib, name, *types):
        original = original_bind(lib, name, *types)
        if name != 'jp_window_render_aspect_frame':
            return original

        I, P, Q, S, U = aspect_check.I, aspect_check.P, aspect_check.Q, aspect_check.S, aspect_check.U
        scaled = original_bind(lib, 'jp_window_render_scaled_frame', I, P, Q, P, U, U, U, P, P, P)
        read = original_bind(lib, 'jp_window_readback', I, P, P, S, P)

        def check(window, frame, settings, aspect_width, aspect_height, rect, report, failure):
            if not cases:
                assert (aspect_width, aspect_height) == (16, 9)
                display_width, display_height = 320, 240
                left, top, width, height = (0, 30, 320, 180)
                pixel_buffer = C.create_string_buffer(display_width * display_height * 4)
                for scale in (1, 25, 50, 75, 100):
                    config = Config.from_buffer_copy(C.cast(settings, C.POINTER(Config)).contents)
                    config.width = max(1, width * scale // 100)
                    config.height = max(1, height * scale // 100)
                    actual_rect, actual_report, error = (U * 4)(), Report(), Failure()
                    rc, render_pixels, _, _ = latest_gpu.image(frame, config)
                    assert rc == 0
                    rc = scaled(window, frame, C.byref(config), aspect_width, aspect_height, scale,
                                actual_rect, C.byref(actual_report), C.byref(error))
                    assert rc == 0, (scale, rc, error.code, error.hresult)
                    assert tuple(actual_rect) == (left, top, width, height)
                    assert (actual_report.width, actual_report.height) == (config.width, config.height)
                    assert actual_report.shader_sampler_bindings == actual_report.texture_uploads == 0
                    assert read(window, pixel_buffer, len(pixel_buffer), C.byref(error)) == 0
                    # Independent nearest-pixel reference using normalized pixel centers.
                    row = b'\x00\x00\x00\xff' * display_width
                    x_coords = [int((x + 0.5) / width * config.width) for x in range(width)]
                    rows = []
                    for y in range(height):
                        source_y = int((y + 0.5) / height * config.height)
                        offsets = [(source_y * config.width + x) * 4 for x in x_coords]
                        rows.append(b''.join(render_pixels[index:index + 4] for index in offsets))
                    expected = row * top + b''.join(rows) + row * (display_height - top - height)
                    assert expected == pixel_buffer.raw, f'Unexpected backbuffer at {scale}% scale'
                    cases.append(dict(scale_percent=scale, render_size=[config.width, config.height],
                                      pixels_compared=display_width * display_height))
                    if scale == 25:
                        png(output / '25pct-scale-backbuffer.png', display_width, display_height,
                            pixel_buffer.raw)

                before = (tuple(actual_rect), bytes(actual_report))
                for invalid in (0, 101):
                    assert scaled(window, frame, settings, aspect_width, aspect_height, invalid,
                                  actual_rect, C.byref(actual_report), C.byref(error)) == 1
                config.budget = 1
                assert scaled(window, frame, C.byref(config), aspect_width, aspect_height, 25,
                              actual_rect, C.byref(actual_report), C.byref(error)) == 7
                assert before == (tuple(actual_rect), bytes(actual_report))
            return original(window, frame, settings, aspect_width, aspect_height, rect, report, failure)

        return check

    with patch.object(aspect_check, 'GPU', ObservedGPU), patch.object(aspect_check, 'bind', with_scaling):
        aspect_check.verify(workspace, build, output / 'aspect-regression')
    assert len(cases) == 5
    result = dict(cases=cases, input_rejections=3, backbuffer_pixels=sum(c['pixels_compared'] for c in cases),
                  screenshot_sha256=sha(output / '25pct-scale-backbuffer.png'),
                  aspect_regression_sha256=sha(output / 'aspect-regression/verification.json'),
                  build_sha256=sha(build / 'build_verification.json'),
                  verifier_sha256=sha(Path(__file__).resolve()), playable=False)
    evidence = json.dumps(result, indent=2)
    (output / 'verification.json').write_text(evidence + '\n', encoding='utf-8')
    print(evidence)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.output.resolve())
