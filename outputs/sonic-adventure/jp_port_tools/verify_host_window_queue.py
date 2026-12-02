"""Compare D3D11 frame queue limits with fixed scene and client dimensions."""

import argparse
import ctypes as C
import json
from pathlib import Path
from unittest.mock import patch

from build_native_aspect_window import sha
from native_packet_test_support import bind
from verify_host_client_scaling import CLIENT_SIZE, ClientWindow
import verify_host_output_scaling as benchmark


def verify(workspace, build, settings_build, output):
    manifest = build / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    assert 'window_queue_base_sha256' in proof
    assert sha(Path(proof['DLL'])) == proof['DLL_sha256']
    assert sha(Path(proof['frames_DLL'])) == proof['frames_DLL_sha256']
    C.CDLL(proof['frames_DLL'])
    renderer = C.CDLL(proof['DLL'])
    fixture = benchmark.fixture
    get_limit = bind(renderer, 'jp_window_get_queue_limit', fixture.I,
                     fixture.P, C.POINTER(fixture.U), fixture.P)
    set_limit = bind(renderer, 'jp_window_set_queue_limit', fixture.I, fixture.P, fixture.U, fixture.P)
    run_sample = benchmark.sample
    output.mkdir()
    measurements = []

    def compare(runtime, frame, config, size, count):
        window = runtime.window
        failure = fixture.Failure()
        active = fixture.U()

        def read():
            assert get_limit(window, C.byref(active), C.byref(failure)) == 0
            return active.value

        original = read()
        assert 1 <= original <= 16 and original not in (1, 8)
        assert set_limit(window, 17, C.byref(failure)) == 1 and read() == original
        assert get_limit(window, None, C.byref(failure)) == 1
        assert get_limit(None, C.byref(active), C.byref(failure)) == 1 and active.value == original
        assert set_limit(window, 0, C.byref(failure)) == 0
        reset_readback = read()
        assert reset_readback in (0, original)
        client = ClientWindow()
        client.resize(*CLIENT_SIZE)
        limits = (original, 1, 8)
        if len(measurements) >= len(benchmark.CASES):
            limits = tuple(reversed(limits))
        results = {}
        try:
            for limit in limits:
                assert set_limit(window, limit, C.byref(failure)) == 0
                assert read() == limit
                sample = run_sample(runtime, frame, config, size, count)
                assert client.size() == CLIENT_SIZE
                assert read() == limit
                results[limit] = sample
        finally:
            assert set_limit(window, original, C.byref(failure)) == 0 and read() == original
        measurements.append(dict(output=size, default_queue_limit=original,
                                 reset_queue_limit_readback=reset_readback,
                                 limits_in_test_order=limits,
                                 samples=results))
        return results[original]

    with patch.object(benchmark, 'sample', compare):
        benchmark.verify(workspace, build, settings_build, output / 'output-scaling-regression')
    assert len(measurements) == 6
    report = dict(measurements=measurements, fixed_client_size=CLIENT_SIZE,
                  fixed_internal_size=benchmark.INTERNAL, physical_scanout_verified=False,
                  playable=False, renderer_build_sha256=sha(manifest),
                  renderer_sha256=proof['DLL_sha256'], verifier_sha256=sha(Path(__file__).resolve()),
                  output_scaling_regression_sha256=sha(output / 'output-scaling-regression/verification.json'))
    (output / 'verification.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    for entry in measurements:
        print('queue:', entry['output'], {key: row['accepted_per_second']
                                         for key, row in entry['samples'].items()})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'settings_build', 'output'):
        parser.add_argument('--' + name.replace('_', '-'), type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.settings_build.resolve(), args.output.resolve())
