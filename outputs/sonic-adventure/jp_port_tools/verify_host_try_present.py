"""Compare blocking and DXGI_DO_NOT_WAIT on the same synthetic 8K swapchain."""

import argparse
import ctypes as C
import hashlib
import json
from pathlib import Path
import time
from unittest.mock import patch

from build_native_aspect_window import sha
from host_display_panel import Settings, SettingsStore
from host_target_display_runtime import TargetDisplayRuntime
from host_try_present_runtime import TryPresentRuntime, JP_PRESENT_BUSY, JP_PRESENT_OCCLUDED
from native_gpu_test_support import Config, Failure
from verify_host_frame_profile import summary
from verify_native_gpu import png
from verify_native_paced_presentation import Batch
import verify_native_aspect_window as fixture


def verify_retry_policy():
    runtime = object.__new__(TryPresentRuntime)
    runtime.busy_attempts = runtime.occluded_attempts = 0
    runtime.window = runtime.pending_presentation = None
    marker = object()
    calls = []
    batch = Batch(1, 1, 0)
    runtime.next_batch = lambda: batch
    runtime.render = lambda frame, config: marker
    statuses = iter((JP_PRESENT_BUSY, JP_PRESENT_OCCLUDED, 0))
    runtime.try_present = lambda window, failure: next(statuses)
    acquired = []

    def acquire():
        acquired.append(1)
        return 1

    assert runtime.step(calls.append, acquire, None) == (batch, None)
    assert runtime.step(calls.append, acquire, None) == (batch, None)
    assert runtime.step(calls.append, acquire, None) == (batch, marker)
    assert calls == [1, 1, 1] and len(acquired) == 1
    assert runtime.pending_presentation is None and runtime.busy_attempts == runtime.occluded_attempts == 1


def verify(workspace, build, settings_build, output):
    verify_retry_policy()
    output.mkdir()
    manifest = build / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    assert 'try_present_base_sha256' in proof
    settings_dll = settings_build / 'host_display_runtime_settings.dll'
    runtime_proof = json.loads((settings_build / 'verification.json').read_bytes())
    assert sha(settings_dll) == runtime_proof['settings_dll_sha256']
    renderer = Path(proof['DLL'])
    frames = C.CDLL(proof['frames_DLL'])
    store = SettingsStore(settings_dll, output / 'display-settings.bin')
    assert store.save(Settings(7680, 4320, 25, 240, 16, 9, 0, 0)) == 0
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
        try_present = bind(lib, 'jp_window_try_present', I, P, P)

        def probe(window, width, height, failure):
            if pending is not None and not results:
                frame, configuration = pending
                configuration.budget = 512 << 20
                assert try_present(None, failure) == 1
                for runtime_type in (TargetDisplayRuntime, TryPresentRuntime, TryPresentRuntime, TargetDisplayRuntime):
                    nonblocking = runtime_type is TryPresentRuntime
                    with runtime_type(window, renderer, frames, store, 60, target_budget=80 << 20,
                                      cache_budget=1 << 20, catalog_budget=1 << 20,
                                      texture_pool_budget=1 << 20) as runtime:
                        render_count = presents = intervals = ticks = max_batch_steps = 0
                        durations = []
                        present_name = 'try_present' if nonblocking else 'present'
                        native_present = getattr(runtime, present_name)

                        def measure(*args):
                            start = time.perf_counter_ns()
                            result = native_present(*args)
                            durations.append(time.perf_counter_ns() - start)
                            return result

                        def advance(steps):
                            nonlocal ticks, max_batch_steps
                            ticks += steps
                            max_batch_steps = max(max_batch_steps, steps)

                        def acquire():
                            nonlocal render_count
                            render_count += 1
                            return frame

                        assert runtime.clock_rebase(C.byref(runtime.clock))
                        origin, count_before = runtime.clock.last_counter, count(window)
                        deadline = time.monotonic() + 10
                        with patch.object(runtime, present_name, measure):
                            while runtime.clock.last_counter - origin < runtime.clock.frequency:
                                assert time.monotonic() < deadline
                                batch, rendered = runtime.step(advance, acquire, configuration)
                                intervals += batch.presentation_intervals
                                if rendered is not None:
                                    assert rendered.content == (0, 0, 7680, 4320)
                                    presents += 1
                        elapsed = (runtime.clock.last_counter - origin) * 1_000_000_000 // runtime.clock.frequency
                        busy = runtime.busy_attempts if nonblocking else 0
                        occluded = runtime.occluded_attempts if nonblocking else 0
                        waiting = int(runtime.pending_presentation is not None) if nonblocking else 0
                        assert ticks == elapsed * 60 // 1_000_000_000
                        assert intervals == elapsed * 240 // 1_000_000_000
                        assert len(durations) == presents + busy + occluded <= intervals
                        assert presents > 0 and count(window) - count_before == presents
                        assert render_count == presents + waiting
                        results.append(dict(nonblocking=nonblocking, elapsed_ns=elapsed, simulation_steps=ticks,
                                            max_simulation_steps_per_callback=max_batch_steps,
                                            due_intervals=intervals, successful_presents=presents,
                                            busy_attempts=busy, occluded_attempts=occluded,
                                            fresh_renders=render_count, present_call=summary(durations)))
                        if nonblocking and len(results) == 2:
                            runtime.render(frame, configuration)
                            pixels = (C.c_ubyte * (7680 * 4320 * 4))()
                            assert read(window, pixels, len(pixels), failure) == 0
                            rgba = memoryview(pixels).cast('B')
                            results[-1]['rgba8_sha256'] = hashlib.sha256(rgba).hexdigest()
                            preview = bytearray()
                            for y in range(6, 4320, 12):
                                for x in range(6, 7680, 12):
                                    offset = (y * 7680 + x) * 4
                                    preview.extend(rgba[offset:offset + 4])
                            png(output / 'try-present-8k-preview.png', 640, 360, preview)
            return original(window, width, height, failure)

        return probe

    with patch.object(fixture, 'bind', with_runtime):
        fixture.verify(workspace, build, output / 'aspect-regression')
    assert len(results) == 4
    evidence = dict(samples=results, injected_busy_and_occluded_retry_policy=True,
                    physical_scanout_verified=False, playable=False, manifest_sha256=sha(manifest),
                    runtime_sha256=sha(Path(__file__).with_name('host_try_present_runtime.py')),
                    verifier_sha256=sha(Path(__file__).resolve()),
                    screenshot_sha256=sha(output / 'try-present-8k-preview.png'),
                    aspect_regression_sha256=sha(output / 'aspect-regression/verification.json'))
    report = json.dumps(evidence, indent=2)
    (output / 'verification.json').write_text(report + '\n', encoding='utf-8')
    print(report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'settings_build', 'output'):
        parser.add_argument('--' + name.replace('_', '-'), type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.settings_build.resolve(), args.output.resolve())
