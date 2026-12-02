"""Verify the shared synthetic card used by the Windows VMU window."""

import argparse
import ctypes as C
import json
from pathlib import Path
import subprocess
import tempfile

from build_native_aspect_window import sha
from native_packet_test_support import bind
from verify_native_vmu_checkpoint import BUSY, IMAGE_BYTES, IO, I, P, U, checkpoint_api

SAVE_OFFSET = 0x18000
SAVE_BYTES = 128
FORMAT = 6
EXISTS = 9


def verify(exe, dll):
    dll_hash = sha(dll)
    if sha(exe.parent / 'jp_native_vmu_store.dll') != dll_hash:
        raise ValueError('The DLL beside the window must match the game-side DLL')
    api = checkpoint_api(dll)
    kernel = C.WinDLL('kernel32', use_last_error=True)
    open_file = bind(kernel, 'CreateFileW', P, C.c_wchar_p, U, U, P, U, U, P)
    close_handle = bind(kernel, 'CloseHandle', I, P)
    checks = []

    def check(condition, name):
        if not condition:
            raise AssertionError(name)
        checks.append(name)

    def run(mode, expected=0, loaded=None):
        result = subprocess.run([str(exe), mode, str(root)], capture_output=True,
                                text=True, timeout=20)
        if result.returncode != expected or (loaded and loaded not in result.stdout):
            raise AssertionError(f'{mode}: status {result.returncode}\n{result.stdout}\n{result.stderr}')
        checks.append(mode + ' returned ' + str(expected) + (f' and reported {loaded}' if loaded else ''))

    with tempfile.TemporaryDirectory(prefix='vmu-window-café-') as directory:
        root = Path(directory)
        card = root / 'VMU_A1.VMU'
        run('--seed-card')
        initial = card.read_bytes()
        check(len(initial) == IMAGE_BYTES and initial[SAVE_OFFSET:SAVE_OFFSET + SAVE_BYTES] == bytes(SAVE_BYTES),
              'seeded exact card size and neutral save page')
        run('--seed-card', EXISTS)
        check(card.read_bytes() == initial, 'seed refused to overwrite existing card')
        run('--inspect-card', loaded='Loaded buttons: 00')

        check(api['initialize'](str(root)) == 0, 'game-side storage initialized')
        try:
            check(api['open'](0) == 0, 'game owns the card before window start')
            try:
                run('--card-test', BUSY)
            finally:
                check(api['close'](0) == 0, 'game released the card')
            check(card.read_bytes() == initial, 'busy card preserved completely')

            handle = open_file(str(card), 0x80000000, 1, None, 3, 0x80, None)
            check(handle not in (None, P(-1).value), 'Windows reader prevents replacing card')
            try:
                run('--card-test', IO, 'Loaded buttons: 00')
                check(card.read_bytes() == initial, 'failed window checkpoint preserved the entire card')
                check(not list(root.glob('.vmu-*.tmp')), 'failed checkpoint removed staging file')
            finally:
                check(close_handle(handle) != 0, 'Windows reader released card')

            run('--card-test', loaded='Loaded buttons: 00')
            expected = initial[:SAVE_OFFSET] + bytes([0x14]) * SAVE_BYTES + initial[SAVE_OFFSET + SAVE_BYTES:]
            check(card.read_bytes() == expected, 'guest wrote all 128 page bytes and preserved every other card byte')
            run('--inspect-card', loaded='Loaded buttons: 14')
            check(api['open'](0) == 0, 'game reacquired card after window exit')
            try:
                game_image = C.create_string_buffer(IMAGE_BYTES)
                check(api['read_image'](0, game_image, IMAGE_BYTES) == 0 and game_image.raw == expected,
                      'game-side checkpoint API read every byte back exactly')
            finally:
                check(api['close'](0) == 0, 'game closed the card')

            invalid = b'?' + expected[1:]
            card.write_bytes(invalid)
            run('--card-test', FORMAT)
            check(card.read_bytes() == invalid, 'unrecognized card was left unchanged')
        finally:
            check(api['shutdown']() == 0, 'game-side storage shut down')

    return dict(checks=checks, exe_sha256=sha(exe), checkpoint_dll_sha256=dll_hash,
                retail_inputs_used=False, playable_game=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', type=Path)
    parser.add_argument('dll', type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.exe.resolve(), args.dll.resolve()), indent=2))
