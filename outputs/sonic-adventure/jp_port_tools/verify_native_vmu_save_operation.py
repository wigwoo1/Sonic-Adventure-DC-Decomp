"""Check that VMU filesystem save completion follows the actual disk commit."""

import argparse
import ctypes as C
import json
from pathlib import Path
import subprocess
import sys

from build_native_aspect_window import sha
from native_packet_test_support import bind
from verify_native_vmu_fs import COMPLETE, INIT, PROGRESS, Time
from verify_native_vmu_store import binding


I, U, P = C.c_int32, C.c_uint32, C.c_void_p
DRIVE, SAVE_OP, VERIFY_FLAG = 0, 12, 0x80000000
WRITE_ERROR = C.c_int32(0xffffff40).value


def verify(workspace, build, output):
    work_root = workspace / 'work/sonic-adventure'
    assert output.is_relative_to(work_root) and not output.is_relative_to(work_root / 'build')
    manifest = build / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    dll = Path(proof['DLL'])
    assert 'vmu_operation_manifest_sha256' in proof and sha(dll) == proof['DLL_sha256']
    output.mkdir()
    regression = output / 'filesystem-regression'
    subprocess.run([sys.executable, '-B', str(Path(__file__).with_name('verify_native_vmu_fs.py')),
                    '--workspace', str(workspace), '--build', str(build), '--output', str(regression)], check=True)
    media = output / 'media'
    media.mkdir()
    path = media / 'VMU_A1.VMU'
    lib, store = binding(dll)
    checks = []
    events = []
    pending = []

    def check(condition, name):
        assert condition, name
        checks.append(name)

    init = bind(lib, 'buInit', I, I, I, P, INIT)
    exit_fs = bind(lib, 'buExit', I)
    execute = bind(lib, 'buExecServer', None)
    set_done = bind(lib, 'buSetCompleteCallback', None, COMPLETE)
    set_progress = bind(lib, 'buSetProgressCallback', None, PROGRESS)
    stat = bind(lib, 'buStat', I, I)
    error = bind(lib, 'buGetLastError', I, I)
    format_card = bind(lib, 'buFormatDisk', I, I, P, I, C.POINTER(Time), U)
    remount = bind(lib, 'buRemount', I, I)
    save = bind(lib, 'buSaveFile', I, I, C.c_char_p, P, U, C.POINTER(Time), U)
    load = bind(lib, 'buLoadFile', I, I, C.c_char_p, P, U)
    file_size = bind(lib, 'buGetFileSize', I, I, C.c_char_p)

    @COMPLETE
    def complete(drive, operation, status, _param):
        events.append((drive, operation, status, error(drive), sha(path)))
        return 0

    @PROGRESS
    def progress(drive, operation, count, total):
        if operation == SAVE_OP:
            pending.append((drive, count, total, sha(path)))
        return 0

    @INIT
    def initialized():
        set_done(complete)
        set_progress(progress)

    def settle(op, status=0):
        for _ in range(10000):
            if stat(DRIVE) == 0:
                break
        else:
            raise AssertionError('queued VMU command remained busy')
        check(events[-1][:4] == (DRIVE, op, status, status), f'operation {op} completion and last error match')
        return events[-1][-1]

    check(store['initialize'](str(media)) == 0, 'own fresh card directory')
    check(store['create'](DRIVE) == store['open'](DRIVE) == 0, 'create and attach a fresh VMU')
    work = C.create_string_buffer(8 * 7712)
    date = Time(2026, 11, 5, 10, 32, 47, 4)
    volume = C.create_string_buffer(b'VMU OPERATION TEST'.ljust(32, b'\0'), 32)
    check(init(15, 1, work, initialized) == 0, 'initialize original filesystem service')
    execute()
    settle(1)
    check(format_card(DRIVE, volume, 0, C.byref(date), 0) == 0, 'queue actual format')
    settle(3)

    name = b'VMU_TEST'
    contents = bytes(range(256)) * 8
    first = C.create_string_buffer(contents)
    overwrite = C.create_string_buffer(b'W' * len(contents))
    blank = sha(path)
    events.clear()
    check(save(DRIVE, name, first, 4, C.byref(date), VERIFY_FLAG) == 0 and not events,
          'save queues without reporting completion')
    saved = settle(SAVE_OP)
    check(saved == sha(path) and saved != blank, 'success callback sees the committed file image')
    check(pending and all(row[0] == DRIVE and row[-1] == blank for row in pending),
          'disk remains unchanged during actual filesystem write and verify progress')
    persisted = path.read_bytes()
    success_progress = len(pending)
    pending.clear()
    events.clear()

    kernel = C.WinDLL('kernel32', use_last_error=True)
    open_file = bind(kernel, 'CreateFileW', P, C.c_wchar_p, U, U, P, U, U, P)
    close = bind(kernel, 'CloseHandle', I, P)
    handle = open_file(str(path), 0x80000000, 1, None, 3, 0x80, None)
    check(handle not in (None, P(-1).value), 'deny target replacement with a real shared-read handle')
    try:
        check(save(DRIVE, name, overwrite, 4, C.byref(date), VERIFY_FLAG) == 0 and not events,
              'overwrite queues with no early success')
        failed = settle(SAVE_OP, WRITE_ERROR)
        check(failed == saved and path.read_bytes() == persisted and not list(media.glob('.vmu-*.tmp')),
              'failed completion preserves every previous disk byte and cleans the temporary file')
        check(pending and all(row[-1] == saved for row in pending), 'overwrite progress saw the old image')
        check(file_size(DRIVE, name) < 0, 'failed durability invalidates mounted cache before callback returns')
    finally:
        assert close(handle)
    failed_progress = len(pending)
    check(remount(DRIVE) == 0, 'explicit remount queued')
    settle(1)
    loaded = C.create_string_buffer(len(contents))
    check(load(DRIVE, name, loaded, 4) == 0, 'previous content load queued')
    settle(11)
    check(loaded.raw == contents, 'previous file is readable byte-for-byte after remount')
    check(save(DRIVE, name, overwrite, 4, C.byref(date), VERIFY_FLAG) == 0, 'overwrite can be retried')
    check(settle(SAVE_OP) == sha(path) != saved, 'retry callback sees the new committed file')
    check(load(DRIVE, name, loaded, 4) == 0, 'new content load queued')
    settle(11)
    check(loaded.raw == overwrite.raw[:-1], 'retried data is readable byte-for-byte')
    check(exit_fs() == store['shutdown']() == 0, 'orderly shutdown releases filesystem and storage')

    report = dict(checks=checks, successful_save_progress_callbacks=success_progress,
                  failed_save_progress_callbacks=failed_progress,
                  prior_saved_card_sha256=saved, final_card_sha256=sha(path),
                  build_manifest_sha256=sha(manifest), DLL_sha256=sha(dll),
                  filesystem_regression_sha256=sha(regression / 'verification.json'),
                  verifier_sha256=sha(Path(__file__).resolve()), user_saves_used=False, playable=False)
    (output / 'verification.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(len(checks), 'VMU save completion assertions passed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'build', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    verify(args.workspace.resolve(), args.build.resolve(), args.output.resolve())
