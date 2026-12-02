"""Measure CPU and GPU stages in the paced 4K/8K target-pool test."""

import argparse
from collections import deque
import ctypes as C
import json
from pathlib import Path
import time
from unittest.mock import patch

from build_native_aspect_window import sha
from native_packet_test_support import bind
from verify_host_frame_profile import Sample, summary
import verify_host_target_display_runtime as fixture


def verify(workspace, build, settings_build, output):
    manifest = build / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    assert 'target_pool_base_sha256' in proof and 'profiler_base_sha256' in proof
    assert sha(Path(proof['frames_DLL'])) == proof['frames_DLL_sha256']
    assert sha(Path(proof['DLL'])) == proof['DLL_sha256']
    frames = C.CDLL(proof['frames_DLL'])
    renderer = C.CDLL(proof['DLL'])
    I, P = C.c_int, C.c_void_p
    open_profiler = bind(renderer, 'jp_window_profiler_open', I, P, C.POINTER(P))
    poll = bind(renderer, 'jp_window_profiler_poll', I, P, C.POINTER(Sample))
    api = {operation: bind(renderer, 'jp_window_profiler_' + operation, I, P)
           for operation in ('begin', 'end', 'flush', 'close')}
    output.mkdir()
    stages = {}

    class ProfiledDisplayRuntime(fixture.TargetDisplayRuntime):
        def __init__(self, window, *args, **kwargs):
            self.profiler = P()
            self.pacing = False
            self.pending = deque()
            self.last_sequence = 0
            super().__init__(window, *args, **kwargs)
            if open_profiler(window, C.byref(self.profiler)) != 0:
                super().close()
                raise RuntimeError('Could not open the Direct3D frame profiler')
            self.native_present = self.present
            self.present = self.measure_present

        def stage(self):
            settings = self.settings
            key = (settings.output_width, settings.output_height, settings.render_percent, settings.fps)
            if key not in stages:
                stages[key] = dict(render_call=[], present_call=[], scheduler_wait=[], gpu_span=[],
                                   disjoint=0, full_slots=0)
            return stages[key]

        def drain(self):
            sample = Sample()
            while self.pending:
                code = poll(self.profiler, C.byref(sample))
                if code == 100:
                    return
                assert code == 0 and sample.sequence == self.last_sequence + 1
                self.last_sequence = sample.sequence
                stage = self.pending.popleft()
                if sample.timing_valid:
                    stage['gpu_span'].append((sample.end - sample.begin) * 1_000_000_000 // sample.frequency)
                else:
                    stage['disjoint'] += 1

        def step(self, *args):
            self.pacing = True
            try:
                return super().step(*args)
            finally:
                self.pacing = False

        def next_batch(self):
            stage = self.stage()
            start = time.perf_counter_ns()
            batch = super().next_batch()
            stage['scheduler_wait'].append(time.perf_counter_ns() - start)
            return batch

        def render(self, frame, config):
            if not self.pacing:
                return super().render(frame, config)
            self.drain()
            stage = self.stage()
            code = api['begin'](self.profiler)
            assert code in (0, 101)
            start = time.perf_counter_ns()
            try:
                return super().render(frame, config)
            finally:
                stage['render_call'].append(time.perf_counter_ns() - start)
                if code == 0:
                    assert api['end'](self.profiler) == 0
                    self.pending.append(stage)
                else:
                    stage['full_slots'] += 1

        def measure_present(self, *args):
            start = time.perf_counter_ns()
            result = self.native_present(*args)
            self.stage()['present_call'].append(time.perf_counter_ns() - start)
            return result

        def close(self):
            try:
                if self.profiler:
                    try:
                        assert api['flush'](self.profiler) == 0
                        deadline = time.monotonic() + 5
                        while self.pending:
                            self.drain()
                            if self.pending:
                                assert time.monotonic() < deadline
                                time.sleep(0.001)
                    finally:
                        assert api['close'](self.profiler) == 0
                        self.profiler = P()
            finally:
                super().close()

    with patch.object(fixture, 'TargetDisplayRuntime', ProfiledDisplayRuntime):
        fixture.verify(workspace, build, settings_build, output / 'paced-regression')
    runtime_report = output / 'paced-regression/verification.json'
    baseline = json.loads(runtime_report.read_bytes())
    result = []
    for row in baseline['samples']:
        output_w, output_h = row['output_size']
        render_w, _ = row['render_size']
        key = output_w, output_h, render_w * 100 // output_w, row['fps_target']
        stage = stages[key]
        assert len(stage['render_call']) == len(stage['present_call']) == row['successful_presents']
        assert len(stage['gpu_span']) + stage['disjoint'] + stage['full_slots'] == row['successful_presents']
        result.append(dict(**row, cpu_render=summary(stage['render_call']), cpu_present=summary(stage['present_call']),
                           scheduler_wait=summary(stage['scheduler_wait']), gpu_command_span=summary(stage['gpu_span']),
                           gpu_disjoint=stage['disjoint'], gpu_probes_skipped=stage['full_slots']))
    evidence = dict(samples=result, measured_gpu_and_cpu=True, render_span_includes_composite=True,
                    output_observed_through_dxgi=True, physical_scanout_verified=False,
                    renderer_manifest_sha256=sha(manifest), paced_verification_sha256=sha(runtime_report),
                    verification_sha256=sha(Path(__file__).resolve()), playable=False)
    report = json.dumps(evidence, indent=2)
    (output / 'verification.json').write_text(report + '\n', encoding='utf-8')
    print(report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'settings_build', 'output'):
        parser.add_argument('--' + name.replace('_', '-'), type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.settings_build.resolve(), args.output.resolve())
