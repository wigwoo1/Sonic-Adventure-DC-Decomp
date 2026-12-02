"""Compare accepted Presents with the presentation progress reported by DXGI."""

import argparse
import ctypes as C
import json
from pathlib import Path
from unittest.mock import patch

from build_native_aspect_window import sha
from native_packet_test_support import bind
import verify_host_window_queue as queue


class Statistics(C.Structure):
    _fields_ = [(field, C.c_uint32) for field in ('submitted', 'presented', 'present_refresh', 'sync_refresh')]
    _fields_ += [('sync_qpc', C.c_int64)]


DISJOINT = 104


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
    read_counter = bind(C.WinDLL('kernel32'), 'QueryPerformanceCounter', fixture.I,
                        C.POINTER(C.c_int64))
    run_sample = queue.benchmark.sample
    output.mkdir()

    def observe(runtime, frame, config, size, present_count):
        samples = []
        errors = {}
        endpoints = []
        ages = []
        window = runtime.window
        result, failure = Statistics(), fixture.Failure()
        counter = C.c_int64()
        result.submitted = 123
        assert query(None, C.byref(result), C.byref(failure)) == 1 and result.submitted == 123
        assert query(window, None, C.byref(failure)) == 1

        def read():
            previous = bytes(result)
            code = query(window, C.byref(result), C.byref(failure))
            if code == 0:
                if result.sync_qpc:
                    assert read_counter(C.byref(counter))
                    ages.append((counter.value - result.sync_qpc) * 1_000_000_000
                                // runtime.clock.frequency)
                return tuple(getattr(result, field) for field, _ in Statistics._fields_)
            assert bytes(result) == previous
            status = f'{code}:{failure.hresult & 0xffffffff:08x}'
            errors[status] = errors.get(status, 0) + 1
            if code == DISJOINT:
                samples.append(None)
            return None

        native_present = runtime.try_present

        def present(*args):
            if endpoints:
                observation = read()
                if observation is not None:
                    samples.append(observation)
            return native_present(*args)

        def counted(handle):
            endpoints.append(read())
            return present_count(handle)

        with patch.object(runtime, 'try_present', present):
            measurement = run_sample(runtime, frame, config, size, counted)
        assert len(endpoints) == 2
        stable = all(sample is not None for sample in endpoints) and not errors
        beginning, end = endpoints
        delta = None
        if stable:
            delta = {field: (end[index] - beginning[index]) & 0xffffffff
                     for index, (field, _) in enumerate(Statistics._fields_[:4])}
            delta['sync_qpc'] = end[-1] - beginning[-1]
            assert delta['sync_qpc'] >= 0
        seen = {(sample[1], sample[2]) for sample in samples if sample is not None and sample[-1] != 0}
        measurement['dxgi_statistics'] = dict(successful_polls=sum(row is not None for row in samples),
                                              poll_errors=errors, endpoint_delta=delta,
                                              sync_sample_age_ns_range=[min(ages), max(ages)] if ages else None,
                                              distinct_observed_present_refresh_pairs=len(seen))
        return measurement

    with patch.object(queue.benchmark, 'sample', observe):
        queue.verify(workspace, build, settings_build, output / 'queue-regression')
    source = output / 'queue-regression/verification.json'
    report = json.loads(source.read_bytes())
    assert sum(len(row['samples']) for row in report['measurements']) == 18
    report.update(physical_scanout_verified=False, statistics_verifier_sha256=sha(Path(__file__).resolve()),
                  queue_regression_sha256=sha(source))
    (output / 'verification.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    for row in report['measurements']:
        print('stats:', row['output'], {limit: (sample['accepted'], sample['dxgi_statistics'])
                                       for limit, sample in row['samples'].items()})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'settings_build', 'output'):
        parser.add_argument('--' + name.replace('_', '-'), type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.settings_build.resolve(), args.output.resolve())
