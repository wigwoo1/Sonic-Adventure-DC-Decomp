"""Verify saved display settings on disk and in the authored renderer diagnostic."""

import argparse
import ctypes as C
import json
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch

from build_native_aspect_window import sha
from native_gpu_test_support import Config, Failure, Report
from verify_native_gpu import png
from verify_native_paced_presentation import Batch, Clock
import verify_native_aspect_window as fixture


class Settings(C.Structure):
    _fields_ = [(name, C.c_uint32) for name in (
        'output_width', 'output_height', 'render_percent', 'fps',
        'aspect_width', 'aspect_height', 'texture_percent', 'hd_textures')]

    def values(self):
        return [getattr(self, name) for name, _ in self._fields_]


def settings_api(path):
    lib = C.CDLL(str(path))
    pointer = C.POINTER(Settings)
    bind = fixture.bind
    return (bind(lib, 'host_display_settings_defaults', None, pointer),
            bind(lib, 'host_display_settings_read', fixture.I, C.c_wchar_p, pointer),
            bind(lib, 'host_display_settings_write', fixture.I, C.c_wchar_p, pointer))


def verify(workspace, build, output, compiler):
    output.mkdir()
    native = workspace / 'outputs/sonic-adventure/native'
    source_paths = [native / name for name in (
        'host_display_settings_win32.c', 'host_frame_timing.c', 'host_frame_timing_win32.c')]
    exports = ['host_display_settings_' + name for name in ('defaults', 'read', 'write')]
    exports += ['host_frame_timing_win32_' + name for name in ('open', 'close', 'next')]
    dll = output / 'display_settings.dll'
    subprocess.run([str(compiler), '-std=c17', '-shared', '-O2', '-Wall', '-Wextra', '-Werror',
                    '-fuse-ld=lld', *map(str, source_paths), '-Wl,user32.lib',
                    *('-Wl,/export:' + symbol for symbol in exports), '-o', str(dll)], check=True)

    defaults, read_settings, write_settings = settings_api(dll)
    stored = Settings()
    defaults(C.byref(stored))
    assert stored.values() == [960, 720, 100, 60, 4, 3, 100, 0]
    config_path = output / 'display settings.bin'
    assert read_settings(str(config_path), C.byref(stored)) == 2
    assert stored.values() == [960, 720, 100, 60, 4, 3, 100, 0]
    profiles = [Settings(320, 240, 25, 120, 16, 9, 0, 1),
                Settings(321, 180, 75, 240, 4, 3, 50, 0)]
    restored = []
    for wanted in profiles:
        assert write_settings(str(config_path), C.byref(wanted)) == 0
        assert read_settings(str(config_path), C.byref(stored)) == 0
        assert stored.values() == wanted.values()
        fresh = subprocess.check_output([sys.executable, '-B', __file__, '--reload',
                                         str(dll), str(config_path)], timeout=15)
        assert json.loads(fresh) == wanted.values()
        restored.append(Settings.from_buffer_copy(stored))

    old = config_path.read_bytes()
    invalid = Settings.from_buffer_copy(stored)
    invalid.fps = 660
    assert write_settings(str(config_path), C.byref(invalid)) == 1 and config_path.read_bytes() == old
    invalid_file = output / 'invalid-settings.bin'
    invalid_file.write_bytes(old + b'X')
    assert read_settings(str(invalid_file), C.byref(stored)) == 3
    assert stored.values() == restored[-1].values()

    bind = fixture.bind
    I, P, Q, S, U = fixture.I, fixture.P, fixture.Q, fixture.S, fixture.U
    kernel = C.WinDLL('kernel32')
    open_read = bind(kernel, 'CreateFileW', P, C.c_wchar_p, U, U, P, U, U, P)
    handle = open_read(str(config_path), 0x80000000, 1, None, 3, 0x80, None)
    assert handle not in (None, P(-1).value)
    try:
        assert write_settings(str(config_path), C.byref(profiles[0])) == 4
        assert config_path.read_bytes() == old and not list(output.glob('*.tmp'))
    finally:
        assert bind(kernel, 'CloseHandle', I, P)(handle)

    timer = C.CDLL(str(dll))
    open_clock = bind(timer, exports[3], I, C.POINTER(Clock), U, U)
    close_clock = bind(timer, exports[4], None, C.POINTER(Clock))
    next_batch = bind(timer, exports[5], I, C.POINTER(Clock), C.POINTER(Batch))
    staged = None
    results = []

    def bind_probe(lib, name, *types):
        original = bind(lib, name, *types)
        if name == 'jp_window_render_aspect_frame':
            def capture(window, frame, settings, *remaining):
                nonlocal staged
                staged = frame, Config.from_buffer_copy(C.cast(settings, C.POINTER(Config)).contents)
                return original(window, frame, settings, *remaining)
            return capture
        if name != 'jp_window_resize':
            return original

        render = bind(lib, 'jp_window_render_scaled_frame', I, P, Q, P, U, U, U, P, P, P)
        pump = bind(lib, 'jp_window_pump', I, P)
        present = bind(lib, 'jp_window_present', I, P, U, P)
        count = bind(lib, 'jp_window_presented', Q, P)
        read = bind(lib, 'jp_window_readback', I, P, P, S, P)

        def resize(window, width, height, failure):
            if staged is not None and not results:
                frame, config = staged
                error = Failure()
                for profile in restored:
                    w, h = profile.output_width, profile.output_height
                    assert original(window, w, h, C.byref(error)) == 0 and pump(window) == 1
                    config.textures = int(profile.texture_percent != 0)
                    rect, report = (U * 4)(), Report()
                    clock, batch = Clock(), Batch()
                    assert open_clock(C.byref(clock), 60, profile.fps)
                    origin, before = clock.last_counter, count(window)
                    ticks = intervals = 0
                    deadline = time.monotonic() + 5
                    try:
                        while clock.last_counter - origin < clock.frequency // 4:
                            assert time.monotonic() < deadline
                            event = next_batch(C.byref(clock), C.byref(batch))
                            if event == 0:
                                assert pump(window) == 1
                                continue
                            assert event == 1, event
                            ticks += batch.simulation_steps
                            intervals += batch.presentation_intervals
                            if batch.presentation_intervals:
                                rc = render(window, frame, C.byref(config), profile.aspect_width,
                                            profile.aspect_height, profile.render_percent, rect,
                                            C.byref(report), C.byref(error))
                                assert rc == 0, (rc, error.hresult)
                                assert report.textures_enabled == config.textures
                                assert bool(report.shader_sampler_bindings) == bool(config.textures)
                                assert present(window, 0, C.byref(error)) == 0
                        elapsed = (clock.last_counter - origin) * 1_000_000_000 // clock.frequency
                        assert ticks == elapsed * 60 // 1_000_000_000
                        assert intervals == elapsed * profile.fps // 1_000_000_000
                    finally:
                        close_clock(C.byref(clock))

                    assert 0 < count(window) - before <= intervals
                    assert (report.width, report.height) == (
                        max(1, rect[2] * profile.render_percent // 100),
                        max(1, rect[3] * profile.render_percent // 100))
                    results.append(dict(fps=profile.fps, output=[w, h], rect=list(rect),
                                        render=[report.width, report.height], textures=bool(config.textures),
                                        simulation_steps=ticks, presents=count(window) - before))
                    if not config.textures:
                        assert render(window, frame, C.byref(config), profile.aspect_width,
                                      profile.aspect_height, profile.render_percent, rect,
                                      C.byref(report), C.byref(error)) == 0
                        pixels = C.create_string_buffer(w * h * 4)
                        assert read(window, pixels, len(pixels), C.byref(error)) == 0
                        png(output / 'saved-settings-preview.png', w, h, pixels.raw)
            return original(window, width, height, failure)

        return resize

    with patch.object(fixture, 'bind', bind_probe):
        fixture.verify(workspace, build, output / 'aspect-regression')
    assert [r['rect'] for r in results] == [[0, 30, 320, 180], [40, 0, 240, 180]]
    result = dict(results=results, successful_process_reloads=len(restored),
                  invalid_write_preserved_file=True, locked_write_preserved_file=True,
                  malformed_read_preserved_live_settings=True, texture_quality_pipeline_verified=False,
                  aspect_regression_sha256=sha(output / 'aspect-regression/verification.json'),
                  preview_sha256=sha(output / 'saved-settings-preview.png'),
                  renderer_manifest_sha256=sha(build / 'build_verification.json'),
                  compiler_sha256=sha(compiler), dll_sha256=sha(dll),
                  source_sha256={path.relative_to(workspace).as_posix(): sha(path) for path in (
                      *source_paths, native / 'host_display_settings_win32.h', Path(__file__).resolve())},
                  playable=False)
    evidence = json.dumps(result, indent=2)
    (output / 'verification.json').write_text(evidence + '\n', encoding='utf-8')
    print(evidence)


if __name__ == '__main__':
    if len(sys.argv) == 4 and sys.argv[1] == '--reload':
        _, load_settings, _ = settings_api(Path(sys.argv[2]))
        settings = Settings()
        assert load_settings(sys.argv[3], C.byref(settings)) == 0
        print(json.dumps(settings.values()))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        for name in ('workspace', 'build', 'output', 'compiler'):
            parser.add_argument('--' + name, type=Path, required=True)
        args = parser.parse_args()
        verify(args.workspace.resolve(), args.build.resolve(), args.output.resolve(), args.compiler.resolve())
