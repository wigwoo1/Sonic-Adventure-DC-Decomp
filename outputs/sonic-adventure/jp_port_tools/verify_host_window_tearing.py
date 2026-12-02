"""Compare normal and tearing-enabled window presentation with the same fixture."""

import argparse
import ctypes as C
import json
from pathlib import Path
from unittest.mock import patch

from build_native_aspect_window import sha
from verify_host_client_scaling import CLIENT_SIZE, ClientWindow
import verify_host_output_scaling as benchmark


def verify(workspace, build, settings_build, output):
    manifest = build / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    assert 'window_tearing_base_sha256' in proof
    output.mkdir()
    native_bind = benchmark.fixture.bind
    baseline_sample = benchmark.sample
    results = {}
    for requested in (False, True):
        label = 'tearing_requested' if requested else 'default'
        active = []

        def intercept(lib, name, *types):
            if name != 'jp_window_open':
                return native_bind(lib, name, *types)
            open_window = native_bind(lib, 'jp_window_open_tearing' if requested else name, *types)
            enabled = native_bind(lib, 'jp_window_tearing_enabled', benchmark.fixture.I, benchmark.fixture.P)
            present = native_bind(lib, 'jp_window_present', benchmark.fixture.I,
                                  benchmark.fixture.P, benchmark.fixture.U, benchmark.fixture.P)

            def create(gpu, width, height, visible, out, failure):
                assert enabled(None) == -1
                code = open_window(gpu, width, height, visible, out, failure)
                if code:
                    return code
                window = C.cast(out, C.POINTER(benchmark.fixture.P)).contents
                state = enabled(window)
                assert state in (0, 1)
                if not requested:
                    assert state == 0
                active.append(bool(state))
                assert present(window, 1, failure) == 0
                return code
            return create

        def sample(runtime, frame, config, size, present_count):
            client = ClientWindow()
            client.resize(*CLIENT_SIZE)
            result = baseline_sample(runtime, frame, config, size, present_count)
            assert client.size() == CLIENT_SIZE
            return result

        run = output / label
        with patch.object(benchmark.fixture, 'bind', intercept), patch.object(benchmark, 'sample', sample):
            benchmark.verify(workspace, build, settings_build, run)
        assert len(active) == 1
        trace = run / 'verification.json'
        results[label] = dict(active=active[0], details=json.loads(trace.read_bytes()),
                              trace_sha256=sha(trace))
        print(label, active[0], [row['accepted_per_second']
                                for row in results[label]['details']['samples']])

    assert len({(row['renderer'], row['monitor'], row['output_adapter'])
                for variant in results.values() for row in variant['details']['samples']}) == 1
    evidence = dict(results=results, client_size=CLIENT_SIZE, sync_interval_one_verified=True,
                    null_window_query_rejected=True, physical_scanout_verified=False, playable=False,
                    renderer_build_sha256=sha(manifest), verifier_sha256=sha(Path(__file__).resolve()))
    (output / 'verification.json').write_text(json.dumps(evidence, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'settings_build', 'output'):
        parser.add_argument('--' + name.replace('_', '-'), type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.settings_build.resolve(), args.output.resolve())
