"""Qualify staged reads, commit, abort, retry and interrupted VMU writers."""

import argparse
import ctypes as C
import json
from pathlib import Path
import subprocess
import sys
import time

from build_native_aspect_window import sha
from native_packet_test_support import bind
from verify_native_vmu_checkpoint import (ARGUMENT, BUSY, IMAGE_BYTES, IO, STATE,
                                         checkpoint_api, verify as checkpoint_regression)
from verify_native_vmu_store import Info


BLOCK_BYTES = 512
U, P, I = C.c_uint32, C.c_void_p, C.c_int


def operation_api(dll):
    api = checkpoint_api(dll)
    library = C.CDLL(str(dll))
    for name in ('begin', 'commit', 'abort'):
        api['operation_' + name] = bind(library, 'jp_vmu_operation_' + name, I, U)
    return api


def stage(api, drive, blocks):
    for index, data in blocks.items():
        assert len(data) == BLOCK_BYTES
        assert api['write'](drive, index, C.create_string_buffer(data)) == 0


def child_session(dll, media, ready):
    api = operation_api(dll)
    assert api['initialize'](str(media)) == 0 and api['open'](0) == 0
    assert api['operation_begin'](0) == 0
    stage(api, 0, {3: b'P' * BLOCK_BYTES, 255: b'Q' * BLOCK_BYTES})
    ready.write_text('two blocks staged\n', encoding='utf-8')
    time.sleep(30)


def verify(workspace, build, output):
    work = workspace / 'work/sonic-adventure'
    assert output.is_relative_to(work) and not output.is_relative_to(work / 'build')
    manifest = build / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    dll = Path(proof['DLL'])
    assert 'vmu_checkpoint_baseline_sha256' in proof and sha(dll) == proof['DLL_sha256']
    output.mkdir()
    regression = output / 'checkpoint-regression'
    checkpoint_regression(workspace, build, regression)
    media = output / 'media'
    media.mkdir()
    card, second = media / 'VMU_A1.VMU', media / 'VMU_A2.VMU'
    checks = []
    api = operation_api(dll)
    initialize, clear = api['initialize'], api['clear_error']
    begin, commit, abort = (api['operation_' + name] for name in ('begin', 'commit', 'abort'))

    def check(condition, label):
        assert condition, label
        checks.append(label)

    def checkpoint(drive):
        buffer = C.create_string_buffer(IMAGE_BYTES)
        assert api['read_image'](drive, buffer, IMAGE_BYTES) == 0
        return buffer.raw

    def read(drive, index):
        buffer = C.create_string_buffer(BLOCK_BYTES)
        assert api['read'](drive, index, buffer) == 0
        return buffer.raw

    def writes():
        state = Info()
        assert api['snapshot'](C.byref(state)) == 0
        return state.writes

    check(initialize(str(media)) == 0, 'initialize independent media')
    for drive in (0, 1):
        check(api['create'](drive) == api['open'](drive) == 0, f'create and open card {drive}')
    empty = bytes(IMAGE_BYTES)
    check(begin(8) == ARGUMENT, 'reject invalid drive')
    clear()
    check(begin(2) == STATE, 'reject detached drive')
    clear()
    check(commit(0) == STATE, 'reject commit without an operation')
    clear()
    check(begin(0) == 0 and begin(0) == STATE, 'reject nested operation on the same drive')
    clear()

    markers = {0: b'D' * BLOCK_BYTES, 251: b'F' * BLOCK_BYTES, 255: b'R' * BLOCK_BYTES}
    expected = bytearray(empty)
    for index, data in markers.items():
        expected[index * BLOCK_BYTES:(index + 1) * BLOCK_BYTES] = data
    stage(api, 0, markers)
    check(all(read(0, block) == data for block, data in markers.items()),
          'block reader sees all staged directory, allocation and root markers')
    check(card.read_bytes() == checkpoint(0) == empty and writes() == 0,
          'staged blocks are absent from disk and the committed checkpoint')
    check(api['commit'](0, C.create_string_buffer(empty), C.create_string_buffer(empty), IMAGE_BYTES) == STATE,
          'direct checkpoint cannot bypass an active block operation')
    clear()
    check(begin(1) == 0, 'another attached card may stage independently')
    stage(api, 1, {7: b'X' * BLOCK_BYTES})
    check(commit(0) == 0 and card.read_bytes() == checkpoint(0) == expected and writes() == 3,
          'committing writes exactly the full first image and records its logical blocks')
    check(second.read_bytes() == empty and read(1, 7) == b'X' * BLOCK_BYTES,
          'first commit keeps the second drive isolated')
    check(abort(1) == 0 and read(1, 7) == bytes(BLOCK_BYTES) and writes() == 3,
          'aborting restores second-drive reads and does not count writes')

    kernel = C.WinDLL('kernel32', use_last_error=True)
    open_file = bind(kernel, 'CreateFileW', P, C.c_wchar_p, U, U, P, U, U, P)
    close = bind(kernel, 'CloseHandle', I, P)
    held = open_file(str(card), 0x80000000, 1, None, 3, 0x80, None)
    check(held not in (None, P(-1).value), 'real handle prevents replacing the card')
    try:
        check(begin(0) == 0, 'begin retryable operation')
        stage(api, 0, {0: b'N' * BLOCK_BYTES})
        check(commit(0) == IO and card.read_bytes() == expected, 'failed commit leaves prior disk intact')
        clear()
        check(checkpoint(0) == expected and read(0, 0) == b'N' * BLOCK_BYTES and writes() == 3,
              'failed commit retains staging for retry and committed counter')
    finally:
        assert close(held)
    expected[:BLOCK_BYTES] = b'N' * BLOCK_BYTES
    check(commit(0) == 0 and card.read_bytes() == expected and writes() == 4, 'retry commits without restaging')
    check(begin(0) == 0, 'begin operation for detach rollback')
    stage(api, 0, {12: b'T' * BLOCK_BYTES})
    check(api['close'](0) == api['open'](0) == 0 and checkpoint(0) == expected and read(0, 12) == bytes(BLOCK_BYTES),
          'closing a card drops uncommitted changes')
    check(api['close'](0) == 0, 'release card for interrupted owner')

    marker = output / 'owner.ready'
    command = [sys.executable, '-B', str(Path(__file__).resolve()), '--child', str(dll), str(media), str(marker)]
    with (output / 'owner.log').open('wb') as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline = time.monotonic() + 10
            while not marker.is_file():
                assert process.poll() is None and time.monotonic() < deadline
                time.sleep(0.01)
            check(api['open'](0) == BUSY and card.read_bytes() == expected,
                  'staged child blocks another writer and leaves disk unchanged')
            clear()
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=5)
    check(api['open'](0) == 0 and checkpoint(0) == expected and card.read_bytes() == expected,
          'forced exit loses only uncommitted changes and releases the writer lock')
    check(begin(0) == 0, 'begin operation ahead of a failed block write')
    stage(api, 0, {15: b'Z' * BLOCK_BYTES})
    check(api['write'](0, 256, C.create_string_buffer(b'Z' * BLOCK_BYTES)) == ARGUMENT and abort(0) == 0,
          'explicit abort can discard staged changes while an error is sticky')
    clear()
    check(checkpoint(0) == expected and read(0, 15) == bytes(BLOCK_BYTES), 'abort leaves committed bytes intact')
    stage(api, 1, {7: b'W' * BLOCK_BYTES})
    check(second.read_bytes()[7 * BLOCK_BYTES:8 * BLOCK_BYTES] == b'W' * BLOCK_BYTES,
          'ordinary block writes still persist immediately')
    check(begin(0) == 0, 'begin operation before shutdown')
    stage(api, 0, {10: b'Y' * BLOCK_BYTES})
    check(api['shutdown']() == 0 and card.read_bytes() == expected and not list(media.glob('.vmu-*.tmp')),
          'shutdown discards the active operation without leaving staging files')
    report = dict(checks=checks, whole_card_checkpoint_regression_sha256=sha(regression / 'verification.json'),
                  build_manifest_sha256=sha(manifest), DLL_sha256=sha(dll),
                  verifier_sha256=sha(Path(__file__).resolve()), final_test_card_sha256=sha(card),
                  user_saves_used=False, playable=False)
    (output / 'verification.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(len(checks), 'staged VMU operation assertions passed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--child', nargs=3, type=Path)
    for name in ('workspace', 'build', 'output'):
        parser.add_argument('--' + name, type=Path)
    args = parser.parse_args()
    if args.child:
        child_session(*args.child)
    else:
        if not all((args.workspace, args.build, args.output)):
            parser.error('--workspace, --build and --output are required')
        verify(args.workspace.resolve(), args.build.resolve(), args.output.resolve())
