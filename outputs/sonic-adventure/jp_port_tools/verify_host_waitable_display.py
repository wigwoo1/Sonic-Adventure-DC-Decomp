"""Qualify a waitable swapchain with a fixed-step synthetic scene."""

import argparse
import ctypes as C
import json
from pathlib import Path
import time
from unittest.mock import patch

from build_native_aspect_window import sha
from host_waitable_display_runtime import JP_WINDOW_WAITABLE_NOT_READY, WaitableDisplayRuntime
from host_try_present_runtime import JP_PRESENT_BUSY
from verify_host_client_scaling import CLIENT_SIZE, ClientWindow
from verify_native_paced_presentation import Batch
import verify_host_output_scaling as benchmark


def verify_retry():
    runtime = object.__new__(WaitableDisplayRuntime)
    runtime.window = runtime.pending_presentation = None
    runtime.queue_not_ready = runtime.busy_attempts = 0
    batch = Batch(1, 1, 0)
    runtime.next_batch = lambda: batch
    readiness = iter((JP_WINDOW_WAITABLE_NOT_READY, 0))
    presents = iter((JP_PRESENT_BUSY, 0))
    runtime.try_begin = lambda window, failure: next(readiness)
    runtime.try_present = lambda window, failure: next(presents)
    runtime.render = lambda frame, config: frame
    steps = []
    frames = iter((1,))
    acquire = lambda: next(frames)
    assert runtime.step(steps.append, acquire, None) == (batch, None)
    assert runtime.step(steps.append, acquire, None) == (batch, None)
    assert runtime.step(steps.append, acquire, None) == (batch, 1)
    assert steps == [1, 1, 1]
    assert runtime.pending_presentation is None and runtime.queue_not_ready == runtime.busy_attempts == 1


def verify(workspace, build, settings_build, output):
    verify_retry()
    manifest = build / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    assert 'window_waitable_base_sha256' in proof
    output.mkdir()
    fixture = benchmark.fixture
    native_bind = fixture.bind
    run_sample = benchmark.sample
    results = {}
    for waitable in (False, True):
        label = 'waitable' if waitable else 'default'
        draws = 0

        def intercept(lib, name, *types):
            if waitable and name == 'jp_window_open':
                return native_bind(lib, 'jp_window_open_waitable', *types)
            original = native_bind(lib, name, *types)
            if name != 'jp_window_render_aspect_frame':
                return original
            try_begin = native_bind(lib, 'jp_window_try_begin_frame', fixture.I, fixture.P, fixture.P)

            def draw(window, frame, config, *args):
                nonlocal draws
                failure = fixture.Failure()
                assert try_begin(None, C.byref(failure)) == 1
                if not waitable:
                    assert try_begin(window, C.byref(failure)) == 1
                elif draws < 4:
                    deadline = time.monotonic() + 3
                    while True:
                        code = try_begin(window, C.byref(failure))
                        if code == 0:
                            break
                        assert code == JP_WINDOW_WAITABLE_NOT_READY and time.monotonic() < deadline
                        time.sleep(0.001)
                draws += 1
                return original(window, frame, config, *args)
            return draw

        def sample(runtime, frame, config, size, present_count):
            client = ClientWindow()
            client.resize(*CLIENT_SIZE)
            result = run_sample(runtime, frame, config, size, present_count)
            assert client.size() == CLIENT_SIZE
            if waitable:
                result['not_ready_including_warmup'] = runtime.queue_not_ready
            return result

        run = output / label
        runtime = WaitableDisplayRuntime if waitable else benchmark.TryPresentRuntime
        with (patch.object(fixture, 'bind', intercept), patch.object(benchmark, 'sample', sample),
              patch.object(benchmark, 'TryPresentRuntime', runtime)):
            benchmark.verify(workspace, build, settings_build, run)
        report = run / 'verification.json'
        assert draws == 7
        results[label] = dict(report_sha256=sha(report), **json.loads(report.read_bytes()))

    assert len({(row['renderer'], row['monitor'], row['output_adapter'])
                for group in results.values() for row in group['samples']}) == 1
    evidence = dict(results=results, client_size=CLIENT_SIZE, simulated_retries_verified=True,
                    physical_scanout_verified=False, playable=False,
                    renderer_manifest_sha256=sha(manifest), verifier_sha256=sha(Path(__file__).resolve()),
                    runtime_sha256=sha(Path(__file__).with_name('host_waitable_display_runtime.py')))
    (output / 'verification.json').write_text(json.dumps(evidence, indent=2) + '\n', encoding='utf-8')
    for label, group in results.items():
        print('waitable:', label, [(row['output'], row['accepted_per_second'], row['busy'],
                                    row.get('not_ready_including_warmup')) for row in group['samples']])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'settings_build', 'output'):
        parser.add_argument('--' + name.replace('_', '-'), type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.settings_build.resolve(), args.output.resolve())
