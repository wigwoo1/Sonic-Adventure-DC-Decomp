"""Measure an identical paced synthetic scene with and without texture reuse."""

import argparse
import ctypes as C
import json
from pathlib import Path
from statistics import median
import time
from unittest.mock import patch

from build_native_aspect_window import sha
from hd_texture_catalog import FrameTextures, SURFACE_MASK, TextureCatalog
from host_cached_display_runtime import CachedDisplayRuntime
from host_display_panel import Settings, SettingsStore
from host_display_runtime import DisplayRuntime
from native_texture_test_support import Runtime
from verify_hd_texture_catalog import capture_relocated_frame
from verify_native_gpu import png
import verify_native_texture_quality as fixture


def sample(display, frame_ids, config):
    ticks = scheduled = presents = uploaded = 0
    render_times = []
    render = display.render

    def timed_render(frame, settings):
        start = time.perf_counter_ns()
        outcome = render(frame, settings)
        render_times.append(time.perf_counter_ns() - start)
        return outcome

    def advance(steps):
        nonlocal ticks
        ticks += steps

    display.render = timed_render
    start_counter = display.clock.last_counter
    watchdog = time.monotonic() + 10
    try:
        while display.clock.last_counter - start_counter < display.clock.frequency:
            assert time.monotonic() < watchdog
            batch, result = display.step(advance, lambda: frame_ids[presents % len(frame_ids)], config)
            scheduled += batch.presentation_intervals
            if result is not None:
                presents += 1
                uploaded += result.uploaded_texels
    finally:
        display.render = render

    elapsed_ns = ((display.clock.last_counter - start_counter) * 1_000_000_000 //
                  display.clock.frequency)
    assert ticks == elapsed_ns * 60 // 1_000_000_000 and presents > 1
    assert scheduled == elapsed_ns * 240 // 1_000_000_000 and presents <= scheduled
    return dict(elapsed_ns=elapsed_ns, simulation_steps=ticks, presentation_intervals=scheduled,
                presents=presents, uploaded_texels=uploaded, median_render_call_ns=int(median(render_times)))


def verify(workspace, build, settings_build, output):
    output.mkdir()
    manifest = build / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    assert 'texture_cache_base_sha256' in proof
    renderer = Path(proof['DLL'])
    settings_dll = settings_build / 'host_display_runtime_settings.dll'
    native_settings_proof = json.loads((settings_build / 'verification.json').read_bytes())
    assert sha(settings_dll) == native_settings_proof['settings_dll_sha256']
    store = SettingsStore(settings_dll, output / 'display-settings.bin')
    assert store.save(Settings(320, 240, 50, 240, 16, 9, 100, 1)) == 0
    catalog = TextureCatalog(output / 'catalog')
    frames = Runtime(Path(proof['frames_DLL']))
    reader = FrameTextures(renderer, frames.dll)
    bind = fixture.bind
    I, P, Q, S, U = fixture.I, fixture.P, fixture.Q, fixture.S, fixture.U
    header = None
    results = []

    def probe_bind(lib, name, *types):
        original = bind(lib, name, *types)
        if name == 'jp_queue_set_context':
            def remember(index, words):
                nonlocal header
                header = words[2], words[3]
                return original(index, words)
            return remember
        if name != 'jp_window_render_texture_quality':
            return original

        size = bind(lib, 'jp_window_size', I, P, P, P)
        resize = bind(lib, 'jp_window_resize', I, P, U, U, P)
        read = bind(lib, 'jp_window_readback', I, P, P, S, P)
        count = bind(lib, 'jp_window_presented', Q, P)

        def probe(window, frame, settings, aw, ah, render, percent, rect, report, uploaded, failure):
            if not results:
                tsp, tcw = header
                identity = reader.identify(frame, tsp, tcw)
                assert identity is not None
                purple = b'\x92\x63\xdb\xff'
                catalog.install(identity, 16, 16, purple * 256)
                encoded_size = S()
                address = reader.surface(frame, tcw & SURFACE_MASK, C.byref(encoded_size))
                assert address and encoded_size.value
                relocated, relocated_tcw = capture_relocated_frame(
                    frames, C.string_at(address, encoded_size.value), tsp)
                config = fixture.Config.from_buffer_copy(C.cast(settings, C.POINTER(fixture.Config)).contents)
                original_width, original_height = U(), U()
                assert size(window, C.byref(original_width), C.byref(original_height)) == 0
                pixel_data = C.create_string_buffer(320 * 240 * 4)
                reference = None
                try:
                    assert (tcw & SURFACE_MASK) != (relocated_tcw & SURFACE_MASK)
                    assert reader.identify(relocated, tsp, relocated_tcw) == identity
                    # Reverse the order in the second pair to reduce warm-up bias.
                    for use_cache in (False, True, True, False):
                        runtime = (CachedDisplayRuntime(window, renderer, frames.dll, store, 60, catalog,
                                                        cache_budget=1 << 20) if use_cache else
                                   DisplayRuntime(window, renderer, frames.dll, store, 60, catalog))
                        with runtime:
                            before = count(window)
                            result = sample(runtime, (frame, relocated), config)
                            assert count(window) - before == result['presents']
                            assert result['uploaded_texels'] == (341 if use_cache else 341 * result['presents'])
                            if use_cache:
                                stats = runtime.cache_stats()
                                assert stats.entries == stats.misses == 1 and stats.hits == result['presents'] - 1
                                result.update(cache_hits=stats.hits, cache_payload_bytes=stats.payload_bytes)
                            runtime.render(frame, config)
                            assert read(window, pixel_data, len(pixel_data), failure) == 0
                            if reference is None:
                                reference = pixel_data.raw
                                middle = (120 * 320 + 160) * 4
                                assert reference[middle:middle + 4] == purple
                            assert pixel_data.raw == reference
                            results.append(dict(cache_enabled=use_cache, **result))
                    png(output / 'cached-scene-backbuffer.png', 320, 240, reference)
                finally:
                    assert bind(frames.dll, 'jp_frame_release', I, Q)(relocated) == 0
                    assert resize(window, original_width.value, original_height.value, failure) == 0
            return original(window, frame, settings, aw, ah, render, percent, rect, report, uploaded, failure)

        return probe

    with patch.object(fixture, 'bind', probe_bind):
        fixture.verify(workspace, build, output / 'texture-regression')
    assert len(results) == 4
    report = dict(samples=results, same_pixels=True, target_fps=240,
                  backbuffer_sha256=sha(output / 'cached-scene-backbuffer.png'),
                  manifest_sha256=sha(manifest), settings_dll_sha256=sha(settings_dll),
                  runtime_sha256=sha(Path(__file__).with_name('host_cached_display_runtime.py')),
                  verifier_sha256=sha(Path(__file__)),
                  regression_sha256=sha(output / 'texture-regression/verification.json'), playable=False)
    evidence = json.dumps(report, indent=2)
    (output / 'verification.json').write_text(evidence + '\n', encoding='utf-8')
    print(evidence)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'settings_build', 'output'):
        parser.add_argument('--' + name.replace('_', '-'), type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.settings_build.resolve(), args.output.resolve())
