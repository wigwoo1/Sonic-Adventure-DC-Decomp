"""Exercise F5 and closing a read/write VMU card session in the Windows window."""

import argparse
import ctypes as C
import json
from pathlib import Path
import subprocess
import tempfile

from build_native_aspect_window import sha
from native_packet_test_support import bind
from verify_host_vmu_guest_save import EXPECTED_PAGE, PAGE, SIZE
from verify_native_vmu_checkpoint import BUSY, IMAGE_BYTES, IO, I, P, U, checkpoint_api


def verify(window, fixture_probe, capture, return_capture=None):
    dll = window.parent / 'jp_native_vmu_store.dll'
    if sha(dll) != sha(fixture_probe.parent / dll.name):
        raise ValueError('The window and fixture seeder use different checkpoint DLLs')
    api = checkpoint_api(dll)
    kernel = C.WinDLL('kernel32', use_last_error=True)
    open_file = bind(kernel, 'CreateFileW', P, C.c_wchar_p, U, U, P, U, U, P)
    close_handle = bind(kernel, 'CloseHandle', I, P)
    checks = []

    def check(condition, label):
        if not condition:
            raise AssertionError(label)
        checks.append(label)

    def run(exe, option, *extra, status=0, message=None, directory=None):
        result = subprocess.run([str(exe), option, str(directory or root), *map(str, extra)],
                                capture_output=True, text=True, timeout=20)
        if result.returncode != status or (message and message not in result.stdout):
            raise AssertionError(f'{option}: {result.returncode}\n{result.stdout}\n{result.stderr[-4000:]}')
        checks.append(option + f' returned {status}')

    with tempfile.TemporaryDirectory(prefix='vmu-window-save-') as directory:
        root = Path(directory)
        card = root / 'VMU_A1.VMU'
        run(fixture_probe, '--seed')
        initial = card.read_bytes()
        check(len(initial) == IMAGE_BYTES and initial[PAGE:PAGE + SIZE] == bytes(SIZE),
              'fixture is a full card with a neutral page')
        run(window, '--boot-discard-test', message='closing without F5')
        check(card.read_bytes() == initial, 'closing discarded guest writes without changing the card')
        run(fixture_probe, '--read', message='first=00; saved indicator=0')

        check(api['initialize'](str(root)) == 0, 'separate game-side storage initialized')
        try:
            check(api['open'](0) == 0, 'game-side process holds the card')
            try:
                run(window, '--boot-card-write', status=BUSY)
            finally:
                check(api['close'](0) == 0, 'game-side process released the card')
            check(card.read_bytes() == initial, 'contending writable launch preserved the card')

            handle = open_file(str(card), 0x80000000, 1, None, 3, 0x80, None)
            check(handle not in (None, P(-1).value), 'real Windows reader blocked replacement')
            try:
                run(window, '--boot-save-test', root / 'must-not-capture.bmp', status=IO)
                check(card.read_bytes() == initial and not list(root.glob('.vmu-*.tmp')) and
                      not (root / 'must-not-capture.bmp').exists(), 'failed F5 preserved the card and did not report success')
            finally:
                check(close_handle(handle) != 0, 'Windows reader released the file')

            run(window, '--boot-save-test', capture, message='unrelated flash change rejected')
            expected = initial[:PAGE] + EXPECTED_PAGE + initial[PAGE + SIZE:]
            check(card.read_bytes() == expected and capture.is_file(), 'F5 wrote exactly the guest page')
            run(fixture_probe, '--read', message='first=35; saved indicator=1')
            check(api['open'](0) == 0, 'game-side storage reacquired the card after window close')
            try:
                buffer = C.create_string_buffer(IMAGE_BYTES)
                check(api['read_image'](0, buffer, IMAGE_BYTES) == 0 and buffer.raw == expected,
                      'game-side storage read back all bytes')
            finally:
                check(api['close'](0) == 0, 'game-side storage released the saved card')
        finally:
            check(api['shutdown']() == 0, 'separate game-side storage shut down')

        if return_capture:
            return_root = root / 'return-card'
            return_root.mkdir()
            run(fixture_probe, '--seed', directory=return_root)
            return_card = return_root / card.name
            before_return = return_card.read_bytes()
            run(window, '--boot-return-test', return_capture, directory=return_root,
                message='retry committed the guest page and closed')
            after_return = before_return[:PAGE] + EXPECTED_PAGE + before_return[PAGE + SIZE:]
            check(return_card.read_bytes() == after_return and return_capture.is_file(),
                  'F8 retry preserved all bytes outside the guest page')
            run(fixture_probe, '--read', directory=return_root, message='first=35; saved indicator=1')

    result = dict(checks=checks, window_sha256=sha(window), fixture_probe_sha256=sha(fixture_probe),
                  checkpoint_dll_sha256=sha(dll), screenshot_bmp_sha256=sha(capture),
                  retail_inputs_used=False, playable_game=False)
    if return_capture:
        result['blocked_save_return_screenshot_sha256'] = sha(return_capture)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('window', type=Path)
    parser.add_argument('fixture_probe', type=Path)
    parser.add_argument('capture', type=Path)
    parser.add_argument('--save-return-capture', type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.window.resolve(), args.fixture_probe.resolve(), args.capture.resolve(),
                            args.save_return_capture.resolve() if args.save_return_capture else None), indent=2))
