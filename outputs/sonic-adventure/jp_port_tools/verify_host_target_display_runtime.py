"""Verify paced 4K and 8K output and target reuse across saved settings reloads."""

import argparse
import ctypes as C
import hashlib
import json
from pathlib import Path
from statistics import median
import time
from unittest.mock import patch

from build_native_aspect_window import sha
from host_display_panel import Settings, SettingsStore
from host_target_display_runtime import TargetDisplayRuntime, TargetStats
from native_gpu_test_support import Config, Failure
from verify_native_gpu import png
import verify_native_aspect_window as fixture


def verify(workspace, build, settings_build, output):
    output.mkdir()
    manifest = build / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    assert 'target_pool_base_sha256' in proof
    settings_dll = settings_build / 'host_display_runtime_settings.dll'
    runtime_proof = json.loads((settings_build / 'verification.json').read_bytes())
    assert sha(settings_dll) == runtime_proof['settings_dll_sha256']
    renderer = Path(proof['DLL'])
    frames = C.CDLL(proof['frames_DLL'])
    store = SettingsStore(settings_dll, output / 'display-settings.bin')
    profiles = ((3840, 2160, 50, 60), (7680, 4320, 25, 120),
                (7680, 4320, 25, 240), (7680, 4320, 50, 240))
    assert store.save(Settings(*profiles[0], 16, 9, 0, 0)) == 0
    bind = fixture.bind
    I, P, Q, S, U = fixture.I, fixture.P, fixture.Q, fixture.S, fixture.U
    pending = None
    results = []

    def with_runtime(lib, name, *types):
        original = bind(lib, name, *types)
        if name == 'jp_window_render_aspect_frame':
            def remember(window, frame, settings, *args):
                nonlocal pending
                pending = frame, Config.from_buffer_copy(C.cast(settings, C.POINTER(Config)).contents)
                return original(window, frame, settings, *args)
            return remember
        if name != 'jp_window_resize':
            return original

        read = bind(lib, 'jp_window_readback', I, P, P, S, P)
        count = bind(lib, 'jp_window_presented', Q, P)
        stats = bind(lib, 'jp_window_target_pool_stats', I, P, C.POINTER(TargetStats))

        def probe(window, width, height, failure):
            if pending is not None and not results:
                frame, configuration = pending
                configuration.budget = 512 << 20
                with TargetDisplayRuntime(window, renderer, frames, store, 60, target_budget=80 << 20,
                                          cache_budget=1 << 20, catalog_budget=1 << 20,
                                          texture_pool_budget=1 << 20) as runtime:
                    for index, (w, h, scale, fps) in enumerate(profiles):
                        if index:
                            previous_phase = runtime.clock.timing.simulation_phase
                            assert store.save(Settings(w, h, scale, fps, 16, 9, 0, 0)) == 0
                            runtime.reload()
                            assert runtime.clock.timing.simulation_phase == previous_phase
                        assert runtime.clock_rebase(C.byref(runtime.clock))
                        before = runtime.target_stats()
                        presents_before = count(window)
                        origin = runtime.clock.last_counter
                        starting_phase = runtime.clock.timing.simulation_phase
                        starting_present_phase = runtime.clock.timing.presentation_phase
                        ticks = intervals = presents = 0
                        deadline = time.monotonic() + 10
                        timed_calls = []
                        render = runtime.render

                        def measure(*args):
                            began = time.perf_counter_ns()
                            result = render(*args)
                            timed_calls.append(time.perf_counter_ns() - began)
                            return result

                        def advance(steps):
                            nonlocal ticks
                            ticks += steps

                        last = None
                        with patch.object(runtime, 'render', measure):
                            while runtime.clock.last_counter - origin < runtime.clock.frequency:
                                assert time.monotonic() < deadline
                                batch, rendered = runtime.step(advance, lambda: frame, configuration)
                                intervals += batch.presentation_intervals
                                if rendered is not None:
                                    presents += 1
                                    last = rendered
                        elapsed = (runtime.clock.last_counter - origin) * 1_000_000_000 // runtime.clock.frequency
                        assert ticks == (elapsed * 60 + starting_phase) // 1_000_000_000
                        assert intervals == (elapsed * fps + starting_present_phase) // 1_000_000_000
                        assert 1 < presents == count(window) - presents_before <= intervals
                        assert last.content == (0, 0, w, h)
                        internal = (w * scale // 100, h * scale // 100)
                        assert (last.report.width, last.report.height) == internal and last.uploaded_texels == 0
                        delta = runtime.target_stats()
                        created = 1 if index in (0, 3) else 0
                        assert delta.color_creations - before.color_creations == created
                        assert delta.depth_creations - before.depth_creations == created
                        assert delta.color_hits - before.color_hits == delta.depth_hits - before.depth_hits == presents - created
                        assert delta.retained_bytes == internal[0] * internal[1] * 8 and delta.retained_targets == 2
                        results.append(dict(output_size=[w, h], render_size=internal, fps_target=fps,
                                            elapsed_ns=elapsed, simulation_steps=ticks, due_presents=intervals,
                                            successful_presents=presents, created_pairs=created,
                                            reused_pairs=presents - created, retained_bytes=delta.retained_bytes,
                                            median_cpu_render_call_ns=int(median(timed_calls))))
                        if index == 1:
                            runtime.render(frame, configuration)
                            pixels = (C.c_ubyte * (w * h * 4))()
                            assert read(window, pixels, len(pixels), failure) == 0
                            rgba = memoryview(pixels).cast('B')
                            results[-1]['rgba8_sha256'] = hashlib.sha256(rgba).hexdigest()
                            preview = bytearray()
                            for y in range(6, h, 12):
                                for x in range(6, w, 12):
                                    offset = (y * w + x) * 4
                                    preview.extend(rgba[offset:offset + 4])
                            png(output / 'paced-8k-backbuffer-preview.png', 640, 360, preview)
                released = TargetStats()
                assert stats(window, C.byref(released)) == 0 and released.retained_targets == released.retained_bytes == 0
            return original(window, width, height, failure)

        return probe

    with patch.object(fixture, 'bind', with_runtime):
        fixture.verify(workspace, build, output / 'aspect-regression')
    assert len(results) == len(profiles)
    evidence = dict(samples=results, target_pool_released_on_close=True, simulation_phase_preserved=True,
                    renderer_manifest_sha256=sha(manifest), settings_dll_sha256=sha(settings_dll),
                    screenshot_sha256=sha(output / 'paced-8k-backbuffer-preview.png'),
                    runtime_sha256=sha(Path(__file__).with_name('host_target_display_runtime.py')),
                    verifier_sha256=sha(Path(__file__).resolve()),
                    aspect_regression_sha256=sha(output / 'aspect-regression/verification.json'), playable=False)
    report = json.dumps(evidence, indent=2)
    (output / 'verification.json').write_text(report + '\n', encoding='utf-8')
    print(report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'settings_build', 'output'):
        parser.add_argument('--' + name.replace('_', '-'), type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.settings_build.resolve(), args.output.resolve())
