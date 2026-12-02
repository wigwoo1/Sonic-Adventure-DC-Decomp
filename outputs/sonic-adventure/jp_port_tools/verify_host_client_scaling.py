"""Measure output scaling with a fixed Win32 client area, on the same renderer."""

import argparse
import ctypes as C
from ctypes import wintypes as W
import json
from pathlib import Path
from unittest.mock import patch

from build_native_aspect_window import sha
from native_packet_test_support import bind
import verify_host_output_scaling as benchmark


CLIENT_SIZE = (1280, 720)
FIXTURE_CLASS = 'SA_Native_Renderer_Research_Window'
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010


class ClientWindow:
    def __init__(self):
        user = C.WinDLL('user32', use_last_error=True)
        kernel = C.WinDLL('kernel32', use_last_error=True)
        callback = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
        enumerate_windows = bind(user, 'EnumThreadWindows', W.BOOL, W.DWORD, callback, W.LPARAM)
        class_name = bind(user, 'GetClassNameW', C.c_int, W.HWND, W.LPWSTR, C.c_int)
        thread_id = bind(kernel, 'GetCurrentThreadId', W.DWORD)
        self.client_rect = bind(user, 'GetClientRect', W.BOOL, W.HWND, C.POINTER(W.RECT))
        self.outer_rect = bind(user, 'GetWindowRect', W.BOOL, W.HWND, C.POINTER(W.RECT))
        self.set_position = bind(user, 'SetWindowPos', W.BOOL, W.HWND, W.HWND,
                                 C.c_int, C.c_int, C.c_int, C.c_int, W.UINT)
        matches = []

        @callback
        def collect(hwnd, _param):
            name = C.create_unicode_buffer(128)
            if class_name(hwnd, name, len(name)) and name.value == FIXTURE_CLASS:
                matches.append(hwnd)
            return True

        assert enumerate_windows(thread_id(), collect, 0) and len(matches) == 1, matches
        self.handle = matches[0]

    def rect(self, query):
        rect = W.RECT()
        if not query(self.handle, C.byref(rect)):
            raise C.WinError(C.get_last_error())
        return rect.left, rect.top, rect.right, rect.bottom

    def size(self):
        left, top, right, bottom = self.rect(self.client_rect)
        return right - left, bottom - top

    def resize(self, width, height):
        old_width, old_height = self.size()
        left, top, right, bottom = self.rect(self.outer_rect)
        flags = SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE
        if not self.set_position(self.handle, None, 0, 0, right - left - old_width + width,
                                 bottom - top - old_height + height, flags):
            raise C.WinError(C.get_last_error())
        assert self.size() == (width, height)


def verify(workspace, build, settings_build, output):
    output.mkdir()
    run_sample = benchmark.sample
    samples = {}
    for mode, fixed in (('default_client', False), ('fixed_client', True)):
        geometry = []

        def measure(runtime, frame, config, size, present_count):
            client = ClientWindow()
            if fixed:
                client.resize(*CLIENT_SIZE)
            before = client.size()
            if fixed:
                assert before == CLIENT_SIZE
            result = run_sample(runtime, frame, config, size, present_count)
            assert client.size() == before
            geometry.append(before)
            return result

        run = output / mode
        with patch.object(benchmark, 'sample', measure):
            benchmark.verify(workspace, build, settings_build, run)
        report = run / 'verification.json'
        evidence = json.loads(report.read_bytes())
        assert len(geometry) == len(evidence['samples']) == 6
        samples[mode] = dict(benchmark_sha256=sha(report),
                             cases=[dict(row, client_size=size)
                                    for row, size in zip(evidence['samples'], geometry, strict=True)])
    assert any(row['client_size'] != CLIENT_SIZE for row in samples['default_client']['cases'])
    assert len({(row['renderer'], row['monitor'], row['output_adapter'])
                for group in samples.values() for row in group['cases']}) == 1
    result = dict(modes=samples, fixed_size=CLIENT_SIZE, physical_scanout_verified=False,
                  playable=False, renderer_manifest_sha256=sha(build / 'build_verification.json'),
                  scaling_verifier_sha256=sha(Path(benchmark.__file__)),
                  verifier_sha256=sha(Path(__file__).resolve()))
    (output / 'verification.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    for mode, group in samples.items():
        print(mode, [(row['output'], row['client_size'], row['accepted_per_second'])
                     for row in group['cases']])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'settings_build', 'output'):
        parser.add_argument('--' + name.replace('_', '-'), type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.settings_build.resolve(), args.output.resolve())
