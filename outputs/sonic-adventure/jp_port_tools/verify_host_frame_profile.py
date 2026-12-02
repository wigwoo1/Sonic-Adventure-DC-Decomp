"""Profile paced frames with non-blocking D3D timestamp queries and CPU timers."""

import argparse
import ctypes as C
import json
import math
from pathlib import Path
from statistics import median
import time
from unittest.mock import patch

from build_native_aspect_window import sha
from native_packet_test_support import bind
import verify_host_texture_performance as fixture


class Sample(C.Structure):
    _fields_ = [(field, C.c_uint64) for field in ('sequence', 'begin', 'end', 'frequency')]
    _fields_ += [('timing_valid', C.c_uint32)]


def summary(values):
    ordered = sorted(values)
    return dict(samples=len(ordered), median_ns=int(median(ordered)),
                p95_ns=ordered[math.ceil(len(ordered) * 0.95) - 1], max_ns=ordered[-1]) if ordered else None


def verify(workspace, build, settings_build, output):
    manifest = build / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    assert 'profiler_base_sha256' in proof and sha(Path(proof['DLL'])) == proof['DLL_sha256']
    assert sha(Path(proof['frames_DLL'])) == proof['frames_DLL_sha256']
    C.CDLL(proof['frames_DLL'])
    library = C.CDLL(proof['DLL'])
    P, I = C.c_void_p, C.c_int
    api = {name: bind(library, 'jp_window_profiler_' + name, I, P)
           for name in ('close', 'begin', 'end', 'flush')}
    open_profiler = bind(library, 'jp_window_profiler_open', I, P, C.POINTER(P))
    poll = bind(library, 'jp_window_profiler_poll', I, P, C.POINTER(Sample))
    output.mkdir()
    results = []
    original_sample = fixture.sample

    def profile(display, frames, config):
        handle = P()
        assert open_profiler(display.window, C.byref(handle)) == 0
        cpu = {stage: [] for stage in ('scheduler_wait', 'catalog_lookup', 'render_call', 'present_call')}
        gpu = []
        dropped = expected = seen = disjoint = 0

        def drain():
            nonlocal seen, disjoint
            sample = Sample()
            while True:
                code = poll(handle, C.byref(sample))
                if code == 100:
                    return
                assert code == 0 and sample.sequence == seen + 1
                seen += 1
                if sample.timing_valid:
                    assert sample.frequency and sample.end >= sample.begin
                    gpu.append((sample.end - sample.begin) * 1_000_000_000 // sample.frequency)
                else:
                    disjoint += 1

        def timed(stage, function):
            def measure(*args):
                start = time.perf_counter_ns()
                result = function(*args)
                cpu[stage].append(time.perf_counter_ns() - start)
                return result
            return measure

        render = timed('render_call', display.render)

        def bracket(*args):
            nonlocal dropped, expected
            drain()
            code = api['begin'](handle)
            if code == 101:
                dropped += 1
                return render(*args)
            assert code == 0
            try:
                return render(*args)
            finally:
                assert api['end'](handle) == 0
                expected += 1

        try:
            pending = Sample(sequence=17)
            assert poll(handle, C.byref(pending)) == 100 and pending.sequence == 17
            with (patch.object(display, 'next_batch', timed('scheduler_wait', display.next_batch)),
                  patch.object(display, 'render', bracket),
                  patch.object(display, 'present', timed('present_call', display.present)),
                  patch.object(display.textures, 'collect', timed('catalog_lookup', display.textures.collect))):
                result = original_sample(display, frames, config)
            assert api['flush'](handle) == 0
            timeout = time.monotonic() + 5
            while seen < expected:
                drain()
                if seen < expected:
                    assert time.monotonic() < timeout
                    time.sleep(0.001)
            assert len(cpu['present_call']) == seen + dropped == result['presents']
            assert gpu and len(gpu) + disjoint == seen
            results.append(dict(**result, cache_enabled=hasattr(display, 'cache_stats'),
                                cpu={name: summary(values) for name, values in cpu.items()},
                                gpu_command_span=summary(gpu), disjoint_samples=disjoint, full_slots=dropped))
            return result
        finally:
            assert api['close'](handle) == 0

    with patch.object(fixture, 'sample', profile):
        fixture.verify(workspace, build, settings_build, output / 'performance-regression')
    assert len(results) == 4
    evidence = dict(samples=results, hardware_gpu_timestamps=True, window_present_cpu_call_timing=True,
                    texture_catalog_timing_included_in_render_call=True, playable=False,
                    manifest_sha256=sha(manifest), verifier_sha256=sha(Path(__file__).resolve()),
                    performance_regression_sha256=sha(output / 'performance-regression/verification.json'))
    report = json.dumps(evidence, indent=2)
    (output / 'verification.json').write_text(report + '\n', encoding='utf-8')
    print(report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'settings_build', 'output'):
        parser.add_argument('--' + name.replace('_', '-'), type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.settings_build.resolve(), args.output.resolve())
