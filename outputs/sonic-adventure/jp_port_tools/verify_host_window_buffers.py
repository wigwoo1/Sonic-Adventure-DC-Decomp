"""Compare double and triple buffering with identical Windows presentation settings."""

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
    assert 'window_buffers_base_sha256' in proof
    assert sha(Path(proof['DLL'])) == proof['DLL_sha256']
    assert sha(Path(proof['frames_DLL'])) == proof['frames_DLL_sha256']
    C.CDLL(proof['frames_DLL'])
    library = C.CDLL(proof['DLL'])
    fixture = benchmark.fixture
    native_bind = fixture.bind
    run_sample = benchmark.sample
    open_buffers = native_bind(library, 'jp_window_open_with_buffers', fixture.I, fixture.P,
                               fixture.U, fixture.U, fixture.I, fixture.U, fixture.P, fixture.P)
    query = native_bind(library, 'jp_window_get_buffer_count', fixture.I, fixture.P, fixture.P, fixture.P)
    output.mkdir()
    reports = []
    for index, requested in enumerate((2, 3, 3, 2), 1):
        def verify_count(window, failure):
            value = fixture.U(99)
            assert query(window, C.byref(value), failure) == 0 and value.value == requested

        def intercept(lib, name, *types):
            original = native_bind(lib, name, *types)
            if name != 'jp_window_open':
                return original

            def create(gpu, width, height, visible, out, failure):
                window = C.cast(out, C.POINTER(fixture.P)).contents
                assert window.value is None
                for invalid in (1, 4):
                    assert open_buffers(gpu, width, height, visible, invalid, out, failure) == 1
                    assert window.value is None
                value = fixture.U(99)
                assert query(None, C.byref(value), failure) == 1 and value.value == 99
                code = (original(gpu, width, height, visible, out, failure) if requested == 2 else
                        open_buffers(gpu, width, height, visible, requested, out, failure))
                if code == 0:
                    assert query(window, None, failure) == 1
                    verify_count(window, failure)
                return code
            return create

        def sample(runtime, frame, config, size, present_count):
            client = ClientWindow()
            client.resize(*CLIENT_SIZE)
            failure = fixture.Failure()
            verify_count(runtime.window, C.byref(failure))
            result = run_sample(runtime, frame, config, size, present_count)
            verify_count(runtime.window, C.byref(failure))
            assert client.size() == CLIENT_SIZE
            width, height = size
            result['color_buffer_payload_bytes'] = width * height * 4 * requested
            return result

        run = output / f'sweep-{index}'
        with patch.object(fixture, 'bind', intercept), patch.object(benchmark, 'sample', sample):
            benchmark.verify(workspace, build, settings_build, run)
        source = run / 'verification.json'
        reports.append(dict(buffer_count=requested, scaling_report_sha256=sha(source),
                            **json.loads(source.read_bytes())))

    assert len({(row['renderer'], row['monitor'], row['output_adapter'])
                for run in reports for row in run['samples']}) == 1
    report = dict(sweeps=reports, client_size=CLIENT_SIZE, physical_scanout_verified=False,
                  playable=False, renderer_manifest_sha256=sha(manifest),
                  verifier_sha256=sha(Path(__file__).resolve()))
    (output / 'verification.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    for run in reports:
        print('buffers:', run['buffer_count'], [(row['output'], row['accepted_per_second'])
                                                for row in run['samples']])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'settings_build', 'output'):
        parser.add_argument('--' + name.replace('_', '-'), type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.settings_build.resolve(), args.output.resolve())
