"""Verify the Windows LCD window launches an original card program read-only."""

import argparse
import json
from pathlib import Path
import struct
import subprocess
import tempfile

from build_native_aspect_window import sha
from verify_host_vmu_boot import BLOCK, DIRECTORY, END_DIRECTORY, ENTRY_SIZE, GAME, ROOT
from verify_native_vmu_checkpoint import BUSY, checkpoint_api


def verify(window, seeder, capture):
    dll = window.parent / 'jp_native_vmu_store.dll'
    if sha(dll) != sha(seeder.parent / dll.name):
        raise ValueError('The window and fixture seeder must use the same checkpoint library')
    checkpoint = checkpoint_api(dll)
    checks = []

    def check(condition, label):
        if not condition:
            raise AssertionError(label)
        checks.append(label)

    def run(exe, option, *extra, status=0):
        proc = subprocess.run([str(exe), option, str(root), *map(str, extra)],
                              capture_output=True, text=True, timeout=20)
        if status != proc.returncode:
            raise AssertionError(f'{option}: status {proc.returncode}\n{proc.stdout}\n{proc.stderr[-4000:]}')
        return proc.stdout

    with tempfile.TemporaryDirectory(prefix='vmu-window-boot-') as directory:
        root = Path(directory)
        card = root / 'VMU_A1.VMU'
        run(seeder, '--seed')
        initial = card.read_bytes()
        check(len(initial) == 256 * BLOCK, 'created one formatted fixture with the boot probe')

        result = run(window, '--boot-window-test', capture)
        check('QPC, and read-only shortcut verified' in result and capture.is_file(),
              'guest LCD reacted to Windows keys, QPC advanced it and F5 stayed read-only')
        check(card.read_bytes() == initial, 'window exit preserved every original card byte')

        entries = range(DIRECTORY, END_DIRECTORY, ENTRY_SIZE)
        game = next(offset for offset in entries if initial[offset] == GAME)
        free = next(offset for offset in entries if initial[offset] == 0)
        relocated = bytearray(initial)
        relocated[free:free + ENTRY_SIZE] = initial[game:game + ENTRY_SIZE]
        relocated[game:game + ENTRY_SIZE] = bytes(ENTRY_SIZE)
        card.write_bytes(relocated)
        relocated_bmp = root / 'relocated.bmp'
        run(window, '--boot-window-test', relocated_bmp)
        check(relocated_bmp.read_bytes() == capture.read_bytes() and card.read_bytes() == relocated,
              'relocated directory entry yielded the same rendered frame')

        invalid = bytearray(initial)
        struct.pack_into('<H', invalid, ROOT + 76, 0xffff)
        card.write_bytes(invalid)
        run(window, '--boot-card', status=20)
        check(card.read_bytes() == invalid, 'regular boot option rejected and preserved the malformed card')

        card.write_bytes(initial)
        check(checkpoint['initialize'](str(root)) == 0, 'separate game-side process initialized')
        try:
            check(checkpoint['open'](0) == 0, 'game-side process acquired the card lease')
            run(window, '--boot-card', status=BUSY)
            check(card.read_bytes() == initial, 'boot option refused a card in use without a write')
        finally:
            check(checkpoint['shutdown']() == 0, 'game-side process released the card lease')

        run(window, '--boot-window-test', root / 'reopen.bmp')
        check((root / 'reopen.bmp').read_bytes() == capture.read_bytes() and card.read_bytes() == initial,
              'reopen after contention rendered the same frame with identical card bytes')

    return dict(checks=checks, exe_sha256=sha(window), seeder_sha256=sha(seeder),
                checkpoint_dll_sha256=sha(dll), screenshot_bmp_sha256=sha(capture),
                retail_inputs_used=False, playable_game=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('window', type=Path)
    parser.add_argument('seeder', type=Path)
    parser.add_argument('capture', type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.window.resolve(), args.seeder.resolve(), args.capture.resolve()), indent=2))
