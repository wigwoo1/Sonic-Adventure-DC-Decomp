"""Check whether DWM synchronization refreshes stale DXGI display statistics."""

import argparse
import ctypes as C
import json
from pathlib import Path
import time
from unittest.mock import patch

from build_native_aspect_window import sha
from native_packet_test_support import bind
from verify_host_window_statistics import DISJOINT, Statistics
import verify_host_window_queue as queue


def verify(workspace, build, settings_build, output):
    manifest = build / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    assert 'window_statistics_base_sha256' in proof
    assert sha(Path(proof['DLL'])) == proof['DLL_sha256']
    assert sha(Path(proof['frames_DLL'])) == proof['frames_DLL_sha256']
    C.CDLL(proof['frames_DLL'])
    library = C.CDLL(proof['DLL'])
    fixture = queue.benchmark.fixture
    query = bind(library, 'jp_window_query_statistics', fixture.I, fixture.P,
                 C.POINTER(Statistics), fixture.P)
    flush = bind(C.WinDLL('dwmapi'), 'DwmFlush', C.c_long)
    read_counter = bind(C.WinDLL('kernel32'), 'QueryPerformanceCounter', fixture.I,
                        C.POINTER(C.c_int64))
    run_sample = queue.benchmark.sample
    output.mkdir()

    def measure(runtime, frame, config, size, present_count):
        result, error, now = Statistics(), fixture.Failure(), C.c_int64()

        def snapshot():
            code = query(runtime.window, C.byref(result), C.byref(error))
            if code:
                return dict(status=code, hresult=f'{error.hresult & 0xffffffff:08x}')
            assert read_counter(C.byref(now))
            fields = {key: getattr(result, key) for key, _ in Statistics._fields_}
            age = ((now.value - result.sync_qpc) * 1_000_000_000 // runtime.clock.frequency
                   if result.sync_qpc else None)
            return dict(status=0, sync_sample_age_ns=age, **fields)

        measurement = run_sample(runtime, frame, config, size, present_count)
        before = snapshot()
        if before['status'] == DISJOINT:
            measurement['initial_statistics_disjoint'] = True
            before = snapshot()
        start = time.perf_counter_ns()
        hr = flush()
        elapsed = time.perf_counter_ns() - start
        after = snapshot()
        advanced = None
        if before['status'] == after['status'] == 0:
            advanced = after['sync_qpc'] > before['sync_qpc']
        measurement['compositor_flush'] = dict(hresult=f'{hr & 0xffffffff:08x}',
                                               wait_ns=elapsed, before=before, after=after,
                                               sync_timestamp_advanced=advanced)
        return measurement

    with patch.object(queue.benchmark, 'sample', measure):
        queue.verify(workspace, build, settings_build, output / 'queue-regression')
    report_path = output / 'queue-regression/verification.json'
    report = json.loads(report_path.read_bytes())
    assert sum(len(case['samples']) for case in report['measurements']) == 18
    report.update(flush_after_measured_interval=True, physical_scanout_verified=False,
                  compositor_verifier_sha256=sha(Path(__file__).resolve()),
                  queue_regression_sha256=sha(report_path))
    (output / 'verification.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    for case in report['measurements']:
        for limit, sample in case['samples'].items():
            observed = sample['compositor_flush']
            print('flush:', case['output'], limit, observed['hresult'], observed['sync_timestamp_advanced'],
                  observed['before'].get('sync_sample_age_ns'), observed['after'].get('sync_sample_age_ns'),
                  observed['wait_ns'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'settings_build', 'output'):
        parser.add_argument('--' + name.replace('_', '-'), type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.settings_build.resolve(), args.output.resolve())
