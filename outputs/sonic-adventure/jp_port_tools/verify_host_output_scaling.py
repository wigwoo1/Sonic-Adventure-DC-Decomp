"""Compare DXGI Present acceptance across output sizes at a fixed render size."""

import argparse
import ctypes as C
import json
from pathlib import Path
import time
from unittest.mock import patch

from build_native_aspect_window import sha
from host_display_panel import Settings, SettingsStore
from host_try_present_runtime import TryPresentRuntime
from native_gpu_test_support import Config
from verify_host_frame_profile import summary
from verify_host_window_route import Route
import verify_native_aspect_window as fixture


CASES = ((1920, 1080, 100), (3840, 2160, 50), (7680, 4320, 25))
INTERNAL = (1920, 1080)


def sample(runtime, frame, config, size, present_count):
    calls = []
    native_present = runtime.try_present
    steps = due = accepted = max_steps = 0

    def timed_present(*args):
        start = time.perf_counter_ns()
        result = native_present(*args)
        calls.append(time.perf_counter_ns() - start)
        return result

    def advance(count):
        nonlocal steps, max_steps
        steps += count
        max_steps = max(max_steps, count)

    for _ in range(4):
        assert runtime.step(lambda count: None, lambda: frame, config) is not None
    initial_busy = runtime.busy_attempts
    initial_occluded = runtime.occluded_attempts
    before = present_count(runtime.window)
    assert runtime.clock_rebase(C.byref(runtime.clock))
    simulation_phase = runtime.clock.timing.simulation_phase
    presentation_phase = runtime.clock.timing.presentation_phase
    origin = runtime.clock.last_counter
    deadline = time.monotonic() + 8
    maximum = runtime.clock.frequency
    with patch.object(runtime, 'try_present', timed_present):
        while runtime.clock.last_counter - origin < maximum:
            assert time.monotonic() < deadline
            batch, presented = runtime.step(advance, lambda: frame, config)
            due += batch.presentation_intervals
            if presented is not None:
                assert presented.content == (0, 0, *size)
                assert (presented.report.width, presented.report.height) == INTERNAL
                assert presented.report.shader_texture_bindings == presented.report.shader_sampler_bindings == 0
                accepted += 1

    elapsed = runtime.clock.last_counter - origin
    busy = runtime.busy_attempts - initial_busy
    occluded = runtime.occluded_attempts - initial_occluded
    elapsed_ns = elapsed * 1_000_000_000 // maximum
    assert steps == (simulation_phase + elapsed_ns * 60) // 1_000_000_000
    assert due == (presentation_phase + elapsed_ns * 240) // 1_000_000_000
    assert len(calls) == accepted + busy + occluded <= due
    assert present_count(runtime.window) - before == accepted > 0
    return dict(elapsed_ns=elapsed_ns, simulation_steps=steps,
                max_simulation_steps_per_callback=max_steps, due_present_intervals=due,
                accepted=accepted, accepted_per_second=round(accepted * maximum / elapsed, 2),
                busy=busy, occluded=occluded, present_call=summary(calls))


def verify(workspace, build, settings_build, output):
    output.mkdir()
    manifest = build / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    assert 'window_route_base_sha256' in proof
    settings_dll = settings_build / 'host_display_runtime_settings.dll'
    settings_proof = json.loads((settings_build / 'verification.json').read_bytes())
    assert sha(settings_dll) == settings_proof['settings_dll_sha256']
    store = SettingsStore(settings_dll, output / 'display-settings.bin')
    renderer, frames = Path(proof['DLL']), C.CDLL(proof['frames_DLL'])
    fixture_bind = fixture.bind
    results = []
    retained = None

    def intercept(lib, name, *types):
        original = fixture_bind(lib, name, *types)
        if name == 'jp_window_render_aspect_frame':
            def remember(window, frame, config_ptr, *args):
                nonlocal retained
                retained = frame, Config.from_buffer_copy(C.cast(config_ptr, C.POINTER(Config)).contents)
                return original(window, frame, config_ptr, *args)
            return remember
        if name != 'jp_window_resize':
            return original
        query = fixture_bind(lib, 'jp_window_query_route', fixture.I, fixture.P,
                             C.POINTER(Route), fixture.P)
        count = fixture_bind(lib, 'jp_window_presented', fixture.Q, fixture.P)

        def resize(window, next_width, next_height, failure_ptr):
            if retained is not None and not results:
                frame, config = retained
                config.budget = 384 << 20
                failure = fixture.Failure()
                for width, height, scale in (*CASES, *reversed(CASES)):
                    assert store.save(Settings(width, height, scale, 240, 16, 9, 0, 0)) == 0
                    with TryPresentRuntime(window, renderer, frames, store, 60, target_budget=80 << 20,
                                           cache_budget=1 << 20, catalog_budget=1 << 20,
                                           texture_pool_budget=1 << 20) as runtime:
                        route = Route()
                        assert query(window, C.byref(route), C.byref(failure)) == 0
                        assert (route.width, route.height) == (width, height)
                        results.append(dict(output=[width, height], render_percent=scale,
                                            renderer=route.render_adapter, monitor=route.monitor_name,
                                            output_adapter=route.output_adapter or None,
                                            **sample(runtime, frame, config, (width, height), count)))
            return original(window, next_width, next_height, failure_ptr)

        return resize

    with patch.object(fixture, 'bind', intercept):
        fixture.verify(workspace, build, output / 'aspect-regression')
    assert len(results) == 6
    evidence = dict(samples=results, internal_render_size=INTERNAL, target_present_fps=240,
                    simulation_hz=60, desktop_swapchain_included=True, physical_scanout_verified=False,
                    playable=False, renderer_sha256=proof['DLL_sha256'], manifest_sha256=sha(manifest),
                    aspect_regression_sha256=sha(output / 'aspect-regression/verification.json'),
                    verifier_sha256=sha(Path(__file__).resolve()))
    report = json.dumps(evidence, indent=2) + '\n'
    (output / 'verification.json').write_text(report, encoding='utf-8')
    print(report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'settings_build', 'output'):
        parser.add_argument('--' + name.replace('_', '-'), type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.settings_build.resolve(), args.output.resolve())
