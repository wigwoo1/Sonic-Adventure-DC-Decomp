"""Qualify whole-card commits, stale-base rejection and process handoff."""

import argparse
import ctypes as C
import json
from pathlib import Path
import random
import subprocess
import sys
import time

from build_native_aspect_window import sha
from native_packet_test_support import bind
from verify_native_vmu_store import binding


IMAGE_BYTES = 256 * 512
ARGUMENT, STATE, IO, BUSY = 1, 4, 5, 7
U, P, I = C.c_uint32, C.c_void_p, C.c_int


def checkpoint_api(dll):
    lib, api = binding(dll)
    api['read_image'] = bind(lib, 'jp_vmu_checkpoint_read', I, U, P, C.c_size_t)
    api['commit'] = bind(lib, 'jp_vmu_checkpoint_commit', I, U, P, P, C.c_size_t)
    return api


def image(seed):
    return random.Random(seed).randbytes(IMAGE_BYTES)


def child_session(dll, root, marker, commit):
    api = checkpoint_api(dll)
    assert api['initialize'](str(root)) == 0 and api['open'](0) == 0
    base = C.create_string_buffer(IMAGE_BYTES)
    assert api['read_image'](0, base, IMAGE_BYTES) == 0
    desired = C.create_string_buffer(image(79))
    if commit:
        assert api['commit'](0, base, desired, IMAGE_BYTES) == 0
    marker.write_text('owner active\n', encoding='utf-8')
    time.sleep(30)


def verify(workspace, build, output):
    work = workspace / 'work/sonic-adventure'
    assert output.is_relative_to(work) and not output.is_relative_to(work / 'build')
    manifest = build / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    dll = Path(proof['DLL'])
    assert 'vmu_store_baseline_sha256' in proof and sha(dll) == proof['DLL_sha256']
    for name, checksum in proof['authored_source_sha256'].items():
        assert sha(workspace / name) == checksum, name
    media = output / 'media'
    output.mkdir()
    media.mkdir()
    card = media / 'VMU_A1.VMU'
    other = media / 'SONICADV_JP.SAV'
    other.write_bytes(b'Separate synthetic save metadata')
    other_hash = sha(other)
    api = checkpoint_api(dll)
    checks = []

    def check(condition, name):
        assert condition, name
        checks.append(name)

    def snapshot():
        current = C.create_string_buffer(IMAGE_BYTES)
        check(api['read_image'](0, current, IMAGE_BYTES) == 0, 'attached full-image read')
        return current.raw

    def commit(old, new, bytes_count=IMAGE_BYTES):
        return api['commit'](0, C.create_string_buffer(old), C.create_string_buffer(new), bytes_count)

    check(api['initialize'](str(media)) == 0, 'initialize isolated storage')
    check(api['create'](0) == api['open'](0) == 0, 'create and attach test card')
    zero = snapshot()
    check(zero == bytes(IMAGE_BYTES), 'unformatted base is zero-filled')
    first = image(6)
    check(commit(zero, first, IMAGE_BYTES - 1) == ARGUMENT, 'short commit rejected')
    api['clear_error']()
    guard = C.create_string_buffer(b'\xA5' * (IMAGE_BYTES + 32))
    before = bytes(guard)
    check(api['read_image'](0, C.byref(guard, 16), IMAGE_BYTES + 1) == ARGUMENT and bytes(guard) == before,
          'oversized snapshot leaves output intact')
    api['clear_error']()
    check(api['read_image'](0, C.byref(guard, 16), IMAGE_BYTES) == 0 and
          bytes(guard)[16:16 + IMAGE_BYTES] == zero and bytes(guard)[:16] == before[:16] and
          bytes(guard)[16 + IMAGE_BYTES:] == before[16 + IMAGE_BYTES:], 'snapshot preserves both canaries')
    check(commit(zero, first) == 0 and card.read_bytes() == first and snapshot() == first,
          'all 256 blocks committed together')
    check(commit(zero, image(7)) == STATE and card.read_bytes() == first, 'stale base rejected')
    api['clear_error']()
    check(commit(first, first) == 0 and card.read_bytes() == first, 'identical update accepted')
    block = C.create_string_buffer(512)
    check(api['read'](0, 255, block) == 0 and block.raw == first[-512:],
          'existing block reader sees the published full-image state')

    kernel = C.WinDLL('kernel32', use_last_error=True)
    open_file = bind(kernel, 'CreateFileW', P, C.c_wchar_p, U, U, P, U, U, P)
    close = bind(kernel, 'CloseHandle', I, P)
    handle = open_file(str(card), 0x80000000, 1, None, 3, 0x80, None)
    check(handle not in (None, P(-1).value), 'real reader denies replacing the target file')
    second = image(42)
    try:
        check(commit(first, second) == IO and card.read_bytes() == first, 'failed rename preserves disk')
        api['clear_error']()
        check(snapshot() == first and not list(media.glob('.vmu-*.tmp')), 'rename failure preserves cache and cleans staging')
    finally:
        assert close(handle)
    check(commit(first, second) == 0 and card.read_bytes() == second, 'retry succeeds after reader releases card')
    external = image(43)
    card.write_bytes(external)
    check(commit(second, first) == STATE and card.read_bytes() == external, 'external edit detected before replace')
    api['clear_error']()
    check(snapshot() == second, 'external edit leaves owned snapshot intact')
    check(api['close'](0) == api['open'](0) == 0 and snapshot() == external,
          'reopening accepts the external bytes explicitly')
    check(api['close'](0) == 0, 'parent releases card before handoff')

    for case, committed, expected in (('before_commit', False, external), ('after_commit', True, image(79))):
        marker = output / (case + '.ready')
        command = [sys.executable, '-B', str(Path(__file__).resolve()), '--child', str(dll),
                   str(media), str(marker), 'commit' if committed else 'hold']
        with (output / (case + '.log')).open('wb') as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                deadline = time.monotonic() + 10
                while not marker.is_file():
                    assert process.poll() is None and time.monotonic() < deadline, case
                    time.sleep(0.01)
                check(api['open'](0) == BUSY, 'second owner rejected: ' + case)
                api['clear_error']()
            finally:
                if process.poll() is None:
                    process.terminate()
                process.wait(timeout=5)
        check(api['open'](0) == 0 and snapshot() == expected and card.read_bytes() == expected,
              'reopen obtains a complete checkpoint after owner exit: ' + case)
        check(api['close'](0) == 0, 'release recovered card: ' + case)

    check(api['shutdown']() == 0, 'shutdown normally')
    check(sha(other) == other_hash and not list(media.glob('.vmu-*.tmp')), 'separate save and staging cleanup')
    report = dict(checks=checks, renderer_used=False, real_process_handoff_verified=True,
                  user_saves_used=False, playable=False, build_manifest_sha256=sha(manifest),
                  DLL_sha256=sha(dll), verifier_sha256=sha(Path(__file__).resolve()),
                  final_test_card_sha256=sha(card))
    (output / 'verification.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(len(checks), 'VMU checkpoint assertions passed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--child', nargs=4)
    for name in ('workspace', 'build', 'output'):
        parser.add_argument('--' + name, type=Path)
    args = parser.parse_args()
    if args.child:
        child_dll, child_root, child_marker, action = args.child
        child_session(Path(child_dll), Path(child_root), Path(child_marker), action == 'commit')
    else:
        if not all((args.workspace, args.build, args.output)):
            parser.error('--workspace, --build and --output are required')
        verify(args.workspace.resolve(), args.build.resolve(), args.output.resolve())
