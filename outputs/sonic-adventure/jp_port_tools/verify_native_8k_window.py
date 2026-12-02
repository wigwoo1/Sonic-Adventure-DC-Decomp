"""Exercise the existing renderer at 7680×4320 with original synthetic geometry."""

import argparse
import ctypes as C
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

from build_native_aspect_window import sha
from native_gpu_test_support import Config, Failure, Report
from verify_native_gpu import png
import verify_native_aspect_window as fixture


WIDTH, HEIGHT = 7680, 4320
PREVIEW_STEP = 12


def expected_pixel(x, y, render_width, render_height):
    """Evaluate the synthetic triangle at the nearest internal pixel center."""
    rx = ((2 * x + 1) * render_width) // (2 * WIDTH)
    ry = ((2 * y + 1) * render_height) // (2 * HEIGHT)
    logical_x = (rx + 0.5) * 64 / render_width
    logical_y = (ry + 0.5) * 64 / render_height
    top = (49 - logical_y) / 39
    right = (logical_x - 10 - 22 * top) / 44
    left = 1 - top - right
    weights = (left, top, right)
    if any(abs(weight) < 0.002 for weight in weights):
        return None  # Leave subpixel edge-coverage convention to the renderer.
    if min(weights) < 0:
        return (10, 17, 28, 255)
    colors = ((255, 161, 110), (137, 226, 160), (131, 162, 255))
    return tuple(round(sum(weight * color[channel] for weight, color in zip(weights, colors)))
                 for channel in range(3)) + (255,)


def inspect_backbuffer(pixels, render_width, render_height, preview_path):
    view = memoryview(pixels).cast('B')
    preview = bytearray()
    checked = 0
    for y in range(PREVIEW_STEP // 2, HEIGHT, PREVIEW_STEP):
        for x in range(PREVIEW_STEP // 2, WIDTH, PREVIEW_STEP):
            offset = (y * WIDTH + x) * 4
            actual = view[offset:offset + 4]
            preview.extend(actual)
            expected = expected_pixel(x, y, render_width, render_height)
            if expected is not None:
                assert max(abs(a - b) for a, b in zip(actual, expected)) <= 1, (
                    x, y, tuple(actual), expected)
                checked += 1
    assert checked > 200_000
    png(preview_path, WIDTH // PREVIEW_STEP, HEIGHT // PREVIEW_STEP, preview)
    return checked, hashlib.sha256(view).hexdigest()


def verify(workspace, build, output):
    assert 'scale_base_manifest_sha256' in json.loads((build / 'build_verification.json').read_bytes())
    output.mkdir()
    results = []
    pending_frame = None
    original_bind = fixture.bind

    def with_8k(lib, name, *types):
        original = original_bind(lib, name, *types)
        if name == 'jp_window_render_aspect_frame':
            def remember(window, frame, settings, *remaining):
                nonlocal pending_frame
                pending_frame = frame, Config.from_buffer_copy(C.cast(settings, C.POINTER(Config)).contents)
                return original(window, frame, settings, *remaining)
            return remember
        if name != 'jp_window_resize':
            return original

        I, P, Q, S, U = fixture.I, fixture.P, fixture.Q, fixture.S, fixture.U
        resize = original_bind(lib, 'jp_window_resize', I, P, U, U, P)
        pump = original_bind(lib, 'jp_window_pump', I, P)
        scaled = original_bind(lib, 'jp_window_render_scaled_frame', I, P, Q, P, U, U, U, P, P, P)
        size = original_bind(lib, 'jp_window_size', I, P, P, P)
        read = original_bind(lib, 'jp_window_readback', I, P, P, S, P)
        present = original_bind(lib, 'jp_window_present', I, P, U, P)
        count = original_bind(lib, 'jp_window_presented', Q, P)

        def probe(window, width, height, failure):
            if pending_frame is not None and not results:
                frame, config = pending_frame
                config.budget = 512 << 20
                error = Failure()
                original_width, original_height = U(), U()
                assert size(window, C.byref(original_width), C.byref(original_height)) == 0
                rc = resize(window, WIDTH, HEIGHT, C.byref(error))
                assert rc == 0 and pump(window) == 1, (rc, error.hresult)
                try:
                    pixels = (C.c_ubyte * (WIDTH * HEIGHT * 4))()
                    for scale in (25, 100):
                        actual_rect, actual_report = (U * 4)(), Report()
                        rc = scaled(window, frame, C.byref(config), 16, 9, scale, actual_rect,
                                    C.byref(actual_report), C.byref(error))
                        assert rc == 0, (scale, rc, error.code, error.hresult)
                        assert tuple(actual_rect) == (0, 0, WIDTH, HEIGHT)
                        internal = (WIDTH * scale // 100, HEIGHT * scale // 100)
                        assert (actual_report.width, actual_report.height) == internal
                        assert actual_report.triangles == actual_report.draw_calls == 1
                        assert actual_report.shader_sampler_bindings == actual_report.texture_uploads == 0
                        assert read(window, pixels, len(pixels), C.byref(error)) == 0
                        before = count(window)
                        rc = present(window, 0, C.byref(error))
                        assert rc == 0 and count(window) == before + 1, (scale, rc, error.hresult)
                        preview = output / f'8k-backbuffer-{scale}pct-preview.png'
                        checked, buffer_hash = inspect_backbuffer(pixels, *internal, preview)
                        results.append(dict(scale_percent=scale, backbuffer=[WIDTH, HEIGHT],
                                            render_size=internal, dxgi_presents=1, pixels_checked=checked,
                                            bytes_read_back=len(pixels), rgba8_sha256=buffer_hash,
                                            preview_sha256=sha(preview)))
                finally:
                    assert resize(window, original_width.value, original_height.value, C.byref(error)) == 0
                    assert pump(window) == 1
            return original(window, width, height, failure)

        return probe

    with patch.object(fixture, 'bind', with_8k):
        fixture.verify(workspace, build, output / 'small-window-regression')
    assert len(results) == 2
    result = dict(results=results, synthetic_scene=True, physical_8k_scanout_verified=False,
                  playable=False, build_sha256=sha(build / 'build_verification.json'),
                  verifier_sha256=sha(Path(__file__).resolve()),
                  small_window_regression_sha256=sha(output / 'small-window-regression/verification.json'))
    evidence = json.dumps(result, indent=2)
    (output / 'verification.json').write_text(evidence + '\n', encoding='utf-8')
    print(evidence)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.output.resolve())
