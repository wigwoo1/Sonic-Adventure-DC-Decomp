"""Round-trip an authored VMU program through the SDK filesystem and Windows VMU window."""

import argparse
import ctypes as C
import json
from pathlib import Path
import struct
import subprocess
import tempfile

from build_native_aspect_window import sha
from native_packet_test_support import bind
from verify_host_vmu_boot import BLOCK, ROOT
from verify_host_vmu_guest_save import EXPECTED_PAGE, PAGE, SIZE
from verify_native_vmu_checkpoint import BUSY
from verify_native_vmu_fs import COMPLETE, INIT, I, P, U, Time
from verify_native_vmu_store import binding

DRIVE = 0
GAME_FILE = b'SAVE-LAMP'
DATA_FILE = b'KEEP-DATA'


def verify(sdk_build, window, fixture, capture):
    manifest = sdk_build / 'build_verification.json'
    build = json.loads(manifest.read_bytes())
    dll = sdk_build / 'jp_native_vmu_fs.dll'
    if sha(dll) != build['DLL_sha256'] or 'vmu_operation_manifest_sha256' not in build:
        raise ValueError('Expected the qualified native SDK filesystem build')
    lib, store = binding(dll)
    checks = []
    events = []

    def check(condition, label):
        if not condition:
            raise AssertionError(label)
        checks.append(label)

    def run(exe, option, directory, *extra, status=0, message=None):
        result = subprocess.run([str(exe), option, str(directory), *map(str, extra)],
                                capture_output=True, text=True, timeout=20)
        if result.returncode != status or (message and message not in result.stdout):
            raise AssertionError(f'{option}: {result.returncode}\n{result.stdout}\n{result.stderr[-3200:]}')
        checks.append(f'{option} returned {status}')

    init = bind(lib, 'buInit', I, I, I, P, INIT)
    exit_fs = bind(lib, 'buExit', I)
    execute = bind(lib, 'buExecServer', None)
    set_done = bind(lib, 'buSetCompleteCallback', None, COMPLETE)
    stat = bind(lib, 'buStat', I, I)
    error = bind(lib, 'buGetLastError', I, I)
    format_card = bind(lib, 'buFormatDisk', I, I, P, I, C.POINTER(Time), U)
    save = bind(lib, 'buSaveFile', I, I, C.c_char_p, P, U, C.POINTER(Time), U)
    save_exec = bind(lib, 'buSaveExecFile', I, I, C.c_char_p, P, U, C.POINTER(Time), U)
    rewrite_exec = bind(lib, 'buRewriteExecFile', I, I, C.c_char_p, P, U, U)
    load = bind(lib, 'buLoadFile', I, I, C.c_char_p, P, U)
    load_ex = bind(lib, 'buLoadFileEx', I, I, C.c_char_p, P, U, U)

    @COMPLETE
    def complete(drive, operation, status, _param):
        events.append((drive, operation, status))
        return 0

    @INIT
    def initialized():
        set_done(complete)

    def settle(operation, marker):
        for _ in range(10000):
            if stat(DRIVE) == 0:
                break
        else:
            raise AssertionError(f'SDK operation {operation} remained busy')
        check(events[marker:] == [(DRIVE, operation, 0)] and error(DRIVE) == 0,
              f'SDK completion {operation} succeeded exactly once')

    def command(operation, function, *args):
        marker = len(events)
        check(function(DRIVE, *args) == 0 and len(events) == marker,
              f'SDK command {operation} queued asynchronously')
        settle(operation, marker)

    def attach():
        check(store['open'](DRIVE) == 0, 'SDK storage acquired the card')
        marker = len(events)
        execute()
        settle(1, marker)

    def detach():
        check(store['close'](DRIVE) == 0, 'SDK storage handed off the card')
        marker = len(events)
        execute()
        check(events[marker:] == [(DRIVE, 2, 0)], 'SDK reported the card removed')

    def read_file(name, length):
        out = C.create_string_buffer(length)
        command(11, load, name, out, length // BLOCK)
        return out.raw

    with tempfile.TemporaryDirectory(prefix='vmu-sdk-handoff-') as directory:
        root = Path(directory)
        source = root / 'fixture'
        destination = root / 'handoff'
        source.mkdir()
        destination.mkdir()
        run(fixture, '--seed', source)
        executable = (source / 'VMU_A1.VMU').read_bytes()[:3 * BLOCK]
        check(executable[PAGE:PAGE + SIZE] == bytes(SIZE), 'authored executable starts with a neutral save page')
        check(store['initialize'](str(destination)) == 0, 'SDK initialized independent card storage')
        initialized_fs = False
        try:
            check(store['create'](DRIVE) == store['open'](DRIVE) == 0, 'SDK storage created a new blank card')
            stack = C.create_string_buffer(8 * 7712)
            date = Time(2026, 12, 2, 9, 0, 0, 3)
            volume = C.create_string_buffer(b'VMU HANDOFF TEST'.ljust(32, b'\0'), 32)
            check(init(15, 1, stack, initialized) == 0, 'original SDK filesystem began with a fresh work area')
            initialized_fs = True
            marker = len(events)
            execute()
            settle(1, marker)
            command(3, format_card, volume, 0, C.byref(date), 0)
            command(13, save_exec, GAME_FILE, C.create_string_buffer(executable), 3, C.byref(date), 0x80000000)
            unrelated_data = bytes(range(255, -1, -1)) * 2
            command(12, save, DATA_FILE, C.create_string_buffer(unrelated_data), 1, C.byref(date), 0x80000000)
            check(read_file(GAME_FILE, len(executable)) == executable, 'SDK executable load matches authored input')
            card = destination / 'VMU_A1.VMU'
            before = card.read_bytes()
            check(struct.unpack_from('<H', before, ROOT + 64)[0] == 255,
                  'card uses the SDK last-block field')
            run(window, '--boot-card-write', destination, status=BUSY)
            detach()

            run(window, '--boot-save-test', destination, capture, message='unrelated flash change rejected')
            expected_card = before[:PAGE] + EXPECTED_PAGE + before[PAGE + SIZE:]
            check(card.read_bytes() == expected_card and capture.is_file(),
                  'window saved the new guest page and preserved all surrounding card bytes')
            attach()
            saved = executable[:PAGE] + EXPECTED_PAGE + executable[PAGE + SIZE:]
            check(read_file(GAME_FILE, len(saved)) == saved, 'original SDK loaded the VMU file with the saved guest data')
            page_block = C.create_string_buffer(BLOCK)
            command(14, load_ex, GAME_FILE, page_block, PAGE // BLOCK, 1)
            check(page_block.raw == saved[2 * BLOCK:3 * BLOCK], 'SDK partial file load returned the modified block exactly')
            check(read_file(DATA_FILE, len(unrelated_data)) == unrelated_data,
                  'SDK loaded the unrelated file unchanged')

            sdk_page = bytes([0x64]) * SIZE
            sdk_executable = executable[:PAGE] + sdk_page + executable[PAGE + SIZE:]
            command(20, rewrite_exec, GAME_FILE, C.create_string_buffer(sdk_executable[2 * BLOCK:]), 2, 1)
            check(read_file(GAME_FILE, len(sdk_executable)) == sdk_executable,
                  'SDK rewrote the guest page through the executable file API')
            return_image = card.read_bytes()
            check(return_image == before[:PAGE] + sdk_page + before[PAGE + SIZE:],
                  'SDK rewrite preserved metadata and unrelated data bytes')
            detach()
            run(fixture, '--read', destination, message='first=64; saved indicator=1')
            check(card.read_bytes() == return_image, 'guest reread the SDK update without another disk write')
        finally:
            if initialized_fs:
                check(exit_fs() == 0, 'SDK filesystem shut down cleanly')
            check(store['shutdown']() == 0, 'SDK card storage shut down cleanly')

    return dict(checks=checks, sdk_dll_sha256=sha(dll), sdk_build_manifest_sha256=sha(manifest),
                window_sha256=sha(window), fixture_probe_sha256=sha(fixture),
                screenshot_bmp_sha256=sha(capture), retail_inputs_used=False, playable_game=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sdk_build', type=Path)
    parser.add_argument('window', type=Path)
    parser.add_argument('fixture', type=Path)
    parser.add_argument('capture', type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.sdk_build.resolve(), args.window.resolve(), args.fixture.resolve(),
                            args.capture.resolve()), indent=2))
