"""Verify reusable color and depth targets at actual 4K and 8K output sizes."""

import argparse
import ctypes as C
import hashlib
import json
from pathlib import Path
from statistics import median
import time
from unittest.mock import patch

from build_native_aspect_window import sha
from native_gpu_test_support import Config, Failure, Report
from verify_native_gpu import png
import verify_native_aspect_window as fixture


class Stats(C.Structure):
    _fields_ = [(field, fixture.Q) for field in ('color_creations', 'depth_creations', 'color_hits', 'depth_hits')]
    _fields_ += [('retained_bytes', fixture.S), ('retained_targets', fixture.U)]


def verify(workspace, build, output):
    manifest = build / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    assert 'target_pool_base_sha256' in proof
    output.mkdir()
    results = []
    pending = None
    bind = fixture.bind
    I, P, Q, S, U = fixture.I, fixture.P, fixture.Q, fixture.S, fixture.U

    def with_pool(lib, name, *types):
        original = bind(lib, name, *types)
        if name == 'jp_window_render_aspect_frame':
            def remember(window, frame, settings, *args):
                nonlocal pending
                pending = frame, Config.from_buffer_copy(C.cast(settings, C.POINTER(Config)).contents)
                return original(window, frame, settings, *args)
            return remember
        if name != 'jp_window_resize':
            return original

        scaled = bind(lib, 'jp_window_render_scaled_frame', I, P, Q, P, U, U, U, P, P, P)
        pump = bind(lib, 'jp_window_pump', I, P)
        read = bind(lib, 'jp_window_readback', I, P, P, S, P)
        present = bind(lib, 'jp_window_present', I, P, U, P)
        pool = bind(lib, 'jp_window_set_target_pool', I, P, S)
        statistics = bind(lib, 'jp_window_target_pool_stats', I, P, C.POINTER(Stats))

        def run(window, width, height, failure):
            if pending is not None and not results:
                frame, config = pending
                config.budget = 512 << 20
                error = Failure()

                def counts():
                    result = Stats()
                    assert statistics(window, C.byref(result)) == 0
                    return {field: getattr(result, field) for field, _ in result._fields_}

                def draw(output_size, percent, frames, capture=False, preview=None):
                    w, h = output_size
                    assert original(window, w, h, C.byref(error)) == 0 and pump(window) == 1
                    region, report = (U * 4)(), Report()
                    measured = []
                    digest = None
                    for index in range(frames):
                        began = time.perf_counter_ns()
                        rc = scaled(window, frame, C.byref(config), 16, 9, percent,
                                    region, C.byref(report), C.byref(error))
                        measured.append(time.perf_counter_ns() - began)
                        assert rc == 0, (output_size, percent, rc, error.hresult)
                        assert tuple(region) == (0, 0, w, h)
                        assert (report.width, report.height) == (w * percent // 100, h * percent // 100)
                        if capture and index == frames - 1:
                            pixels = (C.c_ubyte * (w * h * 4))()
                            assert read(window, pixels, len(pixels), C.byref(error)) == 0
                            rgba = memoryview(pixels).cast('B')
                            digest = hashlib.sha256(rgba).hexdigest()
                            if preview:
                                step = w // 640
                                image = bytearray()
                                for y in range(step // 2, h, step):
                                    for x in range(step // 2, w, step):
                                        offset = (y * w + x) * 4
                                        image.extend(rgba[offset:offset + 4])
                                png(preview, w // step, h // step, image)
                        assert present(window, 0, C.byref(error)) == 0
                    return dict(output_size=[w, h], render_size=[report.width, report.height],
                                render_percent=percent, successful_presents=frames,
                                median_render_call_ns=int(median(measured)), rgba8_sha256=digest,
                                counters=counts())

                try:
                    reference = draw((3840, 2160), 50, 8, capture=True)
                    assert pool(window, 80 << 20) == 0
                    pooled = draw((3840, 2160), 50, 8, capture=True)
                    assert reference['rgba8_sha256'] == pooled['rgba8_sha256']
                    assert pooled['counters'] == dict(color_creations=1, depth_creations=1,
                                                      color_hits=7, depth_hits=7,
                                                      retained_bytes=16_588_800, retained_targets=2)
                    reused = draw((7680, 4320), 25, 2, capture=True,
                                  preview=output / '8k-target-pool-preview.png')
                    assert reused['counters']['color_creations'] == reused['counters']['depth_creations'] == 1
                    assert reused['counters']['color_hits'] == reused['counters']['depth_hits'] == 9

                    resized = draw((7680, 4320), 50, 2)
                    assert resized['counters']['color_creations'] == resized['counters']['depth_creations'] == 2
                    assert resized['counters']['color_hits'] == resized['counters']['depth_hits'] == 10
                    assert resized['counters']['retained_bytes'] == 66_355_200
                    assert pool(window, 1) == 0
                    fallback = draw((320, 180), 50, 2)
                    assert fallback['counters']['color_creations'] == fallback['counters']['depth_creations'] == 2
                    assert fallback['counters']['retained_targets'] == 0
                    results.extend((reference, pooled, reused, resized, fallback))
                finally:
                    assert pool(window, 0) == 0
            return original(window, width, height, failure)

        return run

    with patch.object(fixture, 'bind', with_pool):
        fixture.verify(workspace, build, output / 'small-window-regression')
    assert len(results) == 5
    evidence = dict(samples=results, exact_4k_pixel_match=True, resize_reused_internal_targets=True,
                    one_byte_budget_fell_back=True, preview_sha256=sha(output / '8k-target-pool-preview.png'),
                    renderer_sha256=proof['DLL_sha256'], manifest_sha256=sha(manifest),
                    verifier_sha256=sha(Path(__file__).resolve()),
                    legacy_aspect_report_sha256=sha(output / 'small-window-regression/verification.json'),
                    sustained_gameplay_verified=False)
    report = json.dumps(evidence, indent=2)
    (output / 'verification.json').write_text(report + '\n', encoding='utf-8')
    print(report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.output.resolve())
