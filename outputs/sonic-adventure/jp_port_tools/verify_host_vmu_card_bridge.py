"""Exercise card ownership and whole-image checkpoints across Windows processes."""

import argparse
import ctypes as C
import json
import subprocess
import tempfile
import time
from pathlib import Path

from build_native_aspect_window import sha
from native_packet_test_support import bind
from verify_native_vmu_checkpoint import BUSY, IMAGE_BYTES, I, P, U, checkpoint_api, image


def verify(probe, dll):
    dll_hash = sha(dll)
    if sha(probe.parent / 'jp_native_vmu_store.dll') != dll_hash:
        raise ValueError('The checkpoint DLL beside the probe must match the game-side DLL')
    api = checkpoint_api(dll)
    checks = []
    kernel = C.WinDLL('kernel32', use_last_error=True)
    open_file = bind(kernel, 'CreateFileW', P, C.c_wchar_p, U, U, P, U, U, P)
    close_handle = bind(kernel, 'CloseHandle', I, P)

    def check(condition, description):
        if not condition:
            raise AssertionError(description)
        checks.append(description)

    def guest(mode, ready):
        return subprocess.Popen([str(probe), str(root), mode, str(ready)],
                                stdin=subprocess.PIPE, stdout=log, stderr=log)

    def run(mode, expected=0):
        with guest(mode, root / 'unused') as process:
            try:
                check(process.wait(timeout=15) == expected, f'{mode} returned {expected}')
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=15)

    def wait_ready(process, marker):
        deadline = time.monotonic() + 15
        while not marker.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        check(marker.exists() and process.poll() is None, f'{marker.stem} reached live handoff')

    def read_game_card(expected):
        check(api['open'](0) == 0, 'game-side API acquired the card')
        try:
            saved = C.create_string_buffer(IMAGE_BYTES)
            check(api['read_image'](0, saved, IMAGE_BYTES) == 0 and saved.raw == expected,
                  'game-side API read exact whole card')
        finally:
            check(api['close'](0) == 0, 'game-side API released the card')

    with tempfile.TemporaryDirectory(prefix='vmu-café-') as directory:
        root = Path(directory)
        card = root / 'VMU_A1.VMU'
        initial = bytearray(image(71))
        # ADDI 0x40, ST 0x21, NOP. The probe starts with accumulator 1.
        initial[0x400:0x405] = bytes((0x81, 0x40, 0x12, 0x21, 0x00))
        other = root / 'VMU_A2.VMU'
        neighbor = image(72)
        other.write_bytes(neighbor)
        check(api['initialize'](str(root)) == 0, 'game-side API initialized synthetic directory')
        try:
            check(api['create'](0) == api['open'](0) == 0, 'game-side API created and owns card')
            check(api['commit'](0, bytes(IMAGE_BYTES), bytes(initial), IMAGE_BYTES) == 0,
                  'game-side API installed authored guest program')
            with (root / 'guest.log').open('w+b') as log:
                try:
                    run('save', BUSY)
                    check(card.read_bytes() == initial, 'contending emulator preserved all card bytes')
                    check(api['close'](0) == 0, 'game-side API allowed handoff')
                    run('discard')
                    check(card.read_bytes() == initial, 'detach without checkpoint preserved all card bytes')

                    marker = root / 'crash.ready'
                    with guest('hold', marker) as process:
                        try:
                            wait_ready(process, marker)
                            check(api['open'](0) == BUSY, 'emulator lease excludes game process')
                            api['clear_error']()
                            check(card.read_bytes() == initial, 'unsaved emulator edits stayed off disk')
                        finally:
                            process.kill()
                            process.wait(timeout=15)
                    read_game_card(initial)

                    marker = root / 'retry.ready'
                    handle = open_file(str(card), 0x80000000, 1, None, 3, 0x80, None)
                    check(handle not in (None, P(-1).value), 'Windows reader denied card replacement')
                    with guest('retry', marker) as process:
                        try:
                            try:
                                wait_ready(process, marker)
                                check(card.read_bytes() == initial, 'failed checkpoint preserved all card bytes')
                                check(not list(root.glob('.vmu-*.tmp')), 'failed checkpoint cleaned staging')
                            finally:
                                check(close_handle(handle), 'Windows reader released card')
                            process.communicate(b'\n', timeout=15)
                            check(process.returncode == 0, 'same emulator recovered and checkpointed twice')
                        finally:
                            if process.poll() is None:
                                process.kill()
                                process.wait(timeout=15)

                    expected = initial.copy()
                    expected[0] = 0x34
                    expected[0xffff:0x10001] = bytes((0x91, 0x72))
                    expected[-1] = 0x53
                    check(card.read_bytes() == expected, 'both banks and final byte persisted exactly')
                    read_game_card(expected)
                    check(other.read_bytes() == neighbor, 'second synthetic card was untouched')
                except Exception:
                    log.seek(0)
                    print(log.read().decode(errors='replace')[-5000:])
                    raise
        finally:
            check(api['shutdown']() == 0, 'game-side API shut down')
    return dict(checks=checks, probe_sha256=sha(probe), game_side_dll_sha256=dll_hash,
                retail_inputs_used=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('probe', type=Path)
    parser.add_argument('checkpoint_dll', type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.probe.resolve(), args.checkpoint_dll.resolve()), indent=2))
