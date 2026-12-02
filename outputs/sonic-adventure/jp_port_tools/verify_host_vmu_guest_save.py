"""Verify firmware-driven VMU card saves against independent disk bytes."""

import argparse
import ctypes as C
import json
from pathlib import Path
import subprocess
import tempfile

from build_native_aspect_window import sha
from native_packet_test_support import bind
from verify_native_vmu_checkpoint import BUSY, IO, I, P, U, checkpoint_api

PAGE = 0x500
SIZE = 128
EXPECTED_PAGE = bytes(range(0x35, 0x35 + SIZE))


def verify(exe):
    dll = exe.parent / 'jp_native_vmu_store.dll'
    api = checkpoint_api(dll)
    kernel = C.WinDLL('kernel32', use_last_error=True)
    open_file = bind(kernel, 'CreateFileW', P, C.c_wchar_p, U, U, P, U, U, P)
    close = bind(kernel, 'CloseHandle', I, P)
    checks = []

    def check(condition, label):
        if not condition:
            raise AssertionError(label)
        checks.append(label)

    def run(mode, status=0, message=None):
        result = subprocess.run([str(exe), mode, str(root)], capture_output=True,
                                text=True, timeout=20)
        if result.returncode != status or (message and message not in result.stdout):
            raise AssertionError(f'{mode}: status {result.returncode}\n{result.stdout}\n{result.stderr[-3000:]}')
        checks.append(f'{mode} returned {status}' + (f' and reported {message}' if message else ''))

    with tempfile.TemporaryDirectory(prefix='vmu-guest-save-') as directory:
        root = Path(directory)
        card = root / 'VMU_A1.VMU'
        run('--seed')
        initial = card.read_bytes()
        check(len(initial) == 131072 and initial[PAGE:PAGE + SIZE] == bytes(SIZE),
              'fixture starts with one zero-filled save page')
        run('--boot-held-legacy', message='Empty startup interrupt vector wrote to address zero.')
        run('--boot-held', message='Held startup button wrote only the intended page.')
        check(card.read_bytes() == initial, 'both held-button probes left the on-disk fixture untouched')
        run('--read', message='first=00; saved indicator=0')
        run('--reject', message='firmware error; flash page unchanged')
        check(card.read_bytes() == initial, 'unsupported firmware bank leaves the disk unchanged')
        run('--discard', message='firmware wrote and reread all 128 bytes')
        check(card.read_bytes() == initial, 'voluntary discard retained the previous full disk image')

        check(api['initialize'](str(root)) == 0, 'independent game-side storage initialized')
        try:
            check(api['open'](0) == 0, 'game-side process acquired the card')
            try:
                run('--commit', BUSY)
            finally:
                check(api['close'](0) == 0, 'game-side process released the card')
            check(card.read_bytes() == initial, 'contending writer preserved card bytes')

            handle = open_file(str(card), 0x80000000, 1, None, 3, 0x80, None)
            check(handle not in (None, P(-1).value), 'Windows reader denied replacement')
            try:
                run('--commit', IO, 'firmware wrote and reread all 128 bytes')
                check(card.read_bytes() == initial and not list(root.glob('.vmu-*.tmp')),
                      'failed checkpoint preserved original image and removed staged data')
            finally:
                check(close(handle) != 0, 'Windows reader released the file')

            run('--commit', message='firmware wrote and reread all 128 bytes')
            saved = initial[:PAGE] + EXPECTED_PAGE + initial[PAGE + SIZE:]
            check(card.read_bytes() == saved, 'exact guest-written page persisted and remaining bytes matched')
            run('--read', message='first=35; saved indicator=1')
            check(api['open'](0) == 0, 'game-side storage reacquired card after guest exit')
            try:
                image = C.create_string_buffer(len(saved))
                check(api['read_image'](0, image, len(saved)) == 0 and image.raw == saved,
                      'game-side storage read every committed byte back')
            finally:
                check(api['close'](0) == 0, 'game-side storage released the reopened card')
        finally:
            check(api['shutdown']() == 0, 'independent game-side storage shut down')
    return dict(checks=checks, exe_sha256=sha(exe), checkpoint_dll_sha256=sha(dll),
                retail_inputs_used=False, playable_game=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.exe.resolve()), indent=2))
