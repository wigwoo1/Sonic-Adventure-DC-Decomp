"""Measure retained-frame catalog reuse with real saved settings and GPU frames."""

import argparse
import ctypes as C
import json
from pathlib import Path
from statistics import median
import time
from unittest.mock import patch

from build_native_aspect_window import sha
from hd_texture_catalog import TextureIdentity
from host_catalog_runtime import CatalogDisplayRuntime, FrameLookupCache
from host_display_runtime import JP_GPU_ALLOCATION
import verify_host_texture_performance as fixture


def verify_retained_fallback(runtime, frames, config):
    first, second = frames
    catalog, lookup = runtime.catalog, runtime.lookup_cache
    path = next(catalog.directory.glob('*.hdtex'))
    identity = TextureIdentity(path.stem, 8, 8)
    width, height, pixels = catalog.load(identity)
    reduced = type(config).from_buffer_copy(config)
    reduced.budget = 512 * 512 * 4
    original_draw = runtime.draw
    catalog.install(identity, 512, 512, pixels[:4] * (512 * 512))
    runtime.reload()
    try:
        with patch.object(runtime, 'draw', wraps=original_draw) as draw:
            for frame, expected_calls in ((first, 2), (second, 4), (first, 5), (second, 6)):
                result = runtime.render(frame, reduced)
                assert [item.reason for item in result.hd_fallbacks] == ['render-budget']
                assert result.hd_uploads == 0 and result.report.textures_enabled
                assert draw.call_count == expected_calls
            assert len(lookup.entries) == 2 and lookup.payload_bytes == 0
            runtime.forget_frame(first)
            assert len(lookup.entries) == 1
            runtime.render(first, reduced)
            assert draw.call_count == 8
            runtime.reload()
            assert not lookup.entries
            runtime.render(first, reduced)
            assert draw.call_count == 10
        assert runtime.render(first, config).hd_uploads == 1
    finally:
        catalog.install(identity, width, height, pixels)
        runtime.reload()
        assert runtime.configure_cache(runtime.window, 1 << 20) == 0

    attempts = []

    def fail_first_hd(*args):
        attempts.append(bool(args[7]))
        if len(attempts) == 1:
            return JP_GPU_ALLOCATION
        return original_draw(*args)

    with patch.object(runtime, 'draw', fail_first_hd):
        fallback = runtime.render(first, config)
        assert [item.reason for item in fallback.hd_fallbacks] == ['render-allocation']
        restored = runtime.render(first, config)
        assert restored.hd_uploads == 1 and not restored.hd_fallbacks
        assert attempts == [True, False, True]
    runtime.reload()
    assert runtime.configure_cache(runtime.window, 1 << 20) == 0
    return dict(draw_calls_for_four_alternating_frames=6, retained_frame_fallbacks=2,
                retained_fallback_pixel_bytes=0, frame_retirement_retries_hd=True,
                reload_retries_hd=True, larger_render_budget_uses_hd=True,
                injected_allocation_failure_recovered_next_draw=True)


def verify(workspace, build, settings_build, output):
    output.mkdir()
    reference_factory = fixture.CachedDisplayRuntime
    original_sample = fixture.sample
    measurements = []
    use_resident_catalog = False
    retained_fallback = None

    def factory(*args, **kwargs):
        nonlocal use_resident_catalog
        resident = use_resident_catalog
        use_resident_catalog = True
        if resident:
            return CatalogDisplayRuntime(*args, **kwargs, catalog_budget=1 << 20, max_catalog_frames=4)
        return reference_factory(*args, **kwargs)

    def check_reload(runtime, frame_ids, config):
        catalog, lookup = runtime.catalog, runtime.lookup_cache
        identity = TextureIdentity(next(catalog.directory.glob('*.hdtex')).stem, 8, 8)
        width, height, original = catalog.load(identity)
        purple = original[:4]
        changed = bytes([purple[0] ^ 255, *purple[1:]]) * width * height

        def cached_color(frame):
            entries, _ = lookup.collect(frame, catalog, config.budget)
            assert len(entries) == 1
            return C.string_at(entries[0].rgba, 4)

        assert cached_color(frame_ids[0]) == purple
        catalog.install(identity, width, height, changed)
        try:
            assert cached_color(frame_ids[0]) == purple
            runtime.reload()
            assert lookup.payload_bytes == 0 and cached_color(frame_ids[0]) == changed[:4]
            runtime.forget_frame(frame_ids[0])
            assert len(lookup.entries) == lookup.payload_bytes == 0
        finally:
            catalog.install(identity, width, height, original)
            runtime.reload()

        bounded = FrameLookupCache(lookup.reader, max_frames=1, budget=len(original))
        assert len(bounded.collect(frame_ids[0], catalog, config.budget)[0]) == 1
        assert len(bounded.collect(frame_ids[1], catalog, config.budget)[0]) == 1
        assert len(bounded.entries) == 1 and bounded.payload_bytes == len(original)
        bounded.collect(frame_ids[0], catalog, config.budget)
        assert bounded.misses == 3 and bounded.hits == 0

    def measure(runtime, frames, config):
        nonlocal retained_fallback
        if not hasattr(runtime, 'cache_stats'):
            return original_sample(runtime, frames, config)
        lookup = getattr(runtime, 'lookup_cache', None)
        if lookup is not None:
            check_reload(runtime, frames, config)
            retained_fallback = verify_retained_fallback(runtime, frames, config)
        before_hits, before_misses = (lookup.hits, lookup.misses) if lookup else (0, 0)
        collect = runtime.textures.collect_with_fallbacks
        times = []

        def timed(*args):
            start = time.perf_counter_ns()
            result = collect(*args)
            times.append(time.perf_counter_ns() - start)
            return result

        assert runtime.clock_rebase(C.byref(runtime.clock))
        with patch.object(runtime.textures, 'collect_with_fallbacks', timed):
            result = original_sample(runtime, frames, config)
        assert len(times) == result['presents']
        hits = lookup.hits - before_hits if lookup else 0
        misses = lookup.misses - before_misses if lookup else len(times)
        if lookup:
            assert misses == 2 and hits == len(times) - 2 and len(lookup.entries) == 2
        measurements.append(dict(**result, resident_catalog=lookup is not None, lookup_calls=len(times),
                                 catalog_builds=misses, catalog_hits=hits,
                                 median_catalog_call_ns=int(median(times)),
                                 retained_catalog_bytes=lookup.payload_bytes if lookup else 0))
        return result

    with patch.object(fixture, 'CachedDisplayRuntime', factory), patch.object(fixture, 'sample', measure):
        fixture.verify(workspace, build, settings_build, output / 'render-regression')
    assert len(measurements) == 2 and [m['resident_catalog'] for m in measurements] == [False, True]
    assert retained_fallback
    result = dict(samples=measurements, explicit_reload_picked_up_new_catalog_bytes=True,
                  retired_frame_and_budget_cases_passed=True, same_gpu_pixels=True, playable=False,
                  retained_fallback=retained_fallback,
                  benchmark_sha256=sha(output / 'render-regression/verification.json'),
                  runtime_sha256=sha(Path(__file__).with_name('host_catalog_runtime.py')),
                  verifier_sha256=sha(Path(__file__).resolve()))
    evidence = json.dumps(result, indent=2)
    (output / 'verification.json').write_text(evidence + '\n', encoding='utf-8')
    print(evidence)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'settings_build', 'output'):
        parser.add_argument('--' + name.replace('_', '-'), type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.settings_build.resolve(), args.output.resolve())
