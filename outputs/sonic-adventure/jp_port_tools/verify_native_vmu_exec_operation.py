"""Measure visibility and rollback of native SDK executable file commands."""

import argparse
import ctypes as C
import json
from pathlib import Path
import tempfile

from build_native_aspect_window import sha
from native_packet_test_support import bind
from verify_native_vmu_fs import COMPLETE, INIT, PROGRESS, I, P, U, Time
from verify_native_vmu_store import binding

DRIVE = 0
SAVE_EXEC, REWRITE_EXEC = 13, 20
VERIFY_FLAG = 0x80000000
WRITE_ERROR = C.c_int32(0xffffff40).value
FILE_EXISTS = C.c_int32(0xffffff06).value
DISK_FULL = C.c_int32(0xffffff04).value
INVALID_PARAMETER = C.c_int32(0xffffff00).value


def verify(build):
    dll = build / 'jp_native_vmu_fs.dll'
    manifest = build / 'build_verification.json'
    expected = json.loads(manifest.read_bytes())
    if sha(dll) != expected['DLL_sha256']:
        raise ValueError('Filesystem DLL does not match its build manifest')
    lib, store = binding(dll)
    checks = []
    events = []
    progress = []

    def check(condition, description):
        if not condition:
            raise AssertionError(description)
        checks.append(description)

    init = bind(lib, 'buInit', I, I, I, P, INIT)
    exit_fs = bind(lib, 'buExit', I)
    execute = bind(lib, 'buExecServer', None)
    complete_callback = bind(lib, 'buSetCompleteCallback', None, COMPLETE)
    progress_callback = bind(lib, 'buSetProgressCallback', None, PROGRESS)
    stat = bind(lib, 'buStat', I, I)
    error = bind(lib, 'buGetLastError', I, I)
    format_card = bind(lib, 'buFormatDisk', I, I, P, I, C.POINTER(Time), U)
    save_exec = bind(lib, 'buSaveExecFile', I, I, C.c_char_p, P, U, C.POINTER(Time), U)
    save_data = bind(lib, 'buSaveFile', I, I, C.c_char_p, P, U, C.POINTER(Time), U)
    rewrite = bind(lib, 'buRewriteExecFile', I, I, C.c_char_p, P, U, U)
    load = bind(lib, 'buLoadFile', I, I, C.c_char_p, P, U)
    remove = bind(lib, 'buDeleteFile', I, I, C.c_char_p)
    remount = bind(lib, 'buRemount', I, I)
    file_size = bind(lib, 'buGetFileSize', I, I, C.c_char_p)
    kernel = C.WinDLL('kernel32', use_last_error=True)
    open_file = bind(kernel, 'CreateFileW', P, C.c_wchar_p, U, U, P, U, U, P)
    close_handle = bind(kernel, 'CloseHandle', I, P)

    @COMPLETE
    def completed(drive, operation, status, _param):
        events.append((drive, operation, status, error(drive), sha(card)))
        return 0

    @PROGRESS
    def progressed(drive, operation, _count, _total):
        if operation in (SAVE_EXEC, REWRITE_EXEC):
            progress.append((drive, operation, sha(card)))
        return 0

    @INIT
    def initialized():
        complete_callback(completed)
        progress_callback(progressed)

    def settle(operation, prior, status, baseline=None):
        samples = []
        for _ in range(10000):
            if stat(DRIVE) == 0:
                break
            if baseline:
                samples.append(sha(card))
        else:
            raise AssertionError('SDK command stayed busy')
        if len(events) != prior + 1 or events[-1][:4] != (DRIVE, operation, status, status):
            raise AssertionError(f'operation {operation} expected result {status}; observed {events[prior:]}')
        checks.append(f'operation {operation} delivered one matching result {status}')
        check(events[-1][-1] == sha(card), f'operation {operation} callback observed final committed bytes')
        if baseline:
            observed = samples + [row[-1] for row in progress]
            check(bool(observed), f'executable operation {operation} had an in-progress observation')
            check(all(value == baseline for value in observed),
                  f'executable operation {operation} preserved the old image until completion')

    def command(operation, fn, *args, status=0, staged=False):
        before = sha(card)
        prior = len(events)
        progress.clear()
        check(fn(DRIVE, *args) == 0 and len(events) == prior,
              f'operation {operation} queued without synchronous completion')
        settle(operation, prior, status, before if staged else None)

    def verify_load(contents, label):
        output = C.create_string_buffer(len(contents))
        command(11, load, name, output, len(contents) // 512)
        check(output.raw == contents, label)

    with tempfile.TemporaryDirectory(prefix='vmu-exec-commit-') as directory:
        root = Path(directory)
        card = root / 'VMU_A1.VMU'
        name = b'EXEC-TEST'
        timestamp = Time(2026, 12, 2, 9, 0, 0, 3)
        volume = C.create_string_buffer(b'EXEC TRANSACTION'.ljust(32, b'\0'), 32)
        workspace = C.create_string_buffer(8 * 7712)
        original = bytes((i * 19) % 251 for i in range(2048))
        rewritten = bytes((i * 7) % 253 for i in range(1024))
        payload = C.create_string_buffer(original)
        patch = C.create_string_buffer(rewritten)
        check(store['initialize'](str(root)) == 0, 'initialized private card storage')
        sdk_live = False
        try:
            check(store['create'](DRIVE) == store['open'](DRIVE) == 0, 'created and attached the test card')
            check(init(15, 1, workspace, initialized) == 0, 'initialized original SDK filesystem')
            sdk_live = True
            execute()
            settle(1, 0, 0)
            command(3, format_card, volume, 0, C.byref(timestamp), 0)
            other = b'OTHER'
            command(12, save_data, other, payload, 1, C.byref(timestamp), VERIFY_FLAG)
            blank = card.read_bytes()
            command(SAVE_EXEC, save_exec, other, payload, 4, C.byref(timestamp), VERIFY_FLAG, status=FILE_EXISTS)
            check(card.read_bytes() == blank and file_size(DRIVE, other) == 1,
                  'executable name conflict preserved the other file and mount')

            command(SAVE_EXEC, save_exec, name, payload, 4, C.byref(timestamp), VERIFY_FLAG, staged=True)
            installed = card.read_bytes()
            check(installed != blank and installed[:2048] == original, 'executable install committed every payload byte')
            command(SAVE_EXEC, save_exec, name, payload, 4, C.byref(timestamp), VERIFY_FLAG, status=DISK_FULL)
            check(card.read_bytes() == installed and file_size(DRIVE, name) == 4,
                  'duplicate executable error kept the mount and prior bytes')

            command(REWRITE_EXEC, rewrite, name, patch, 4, 2, status=INVALID_PARAMETER)
            check(card.read_bytes() == installed and file_size(DRIVE, name) == 4,
                  'invalid block range kept the mount and prior bytes')
            handle = open_file(str(card), 0x80000000, 1, None, 3, 0x80, None)
            check(handle not in (None, P(-1).value), 'Windows reader denied replacing the existing executable')
            try:
                command(REWRITE_EXEC, rewrite, name, patch, 1, 2, status=WRITE_ERROR, staged=True)
                check(card.read_bytes() == installed and not list(root.glob('.vmu-*.tmp')),
                      'failed multi-block rewrite kept the entire card and removed staging')
            finally:
                check(close_handle(handle), 'released rewrite blocker')
            command(1, remount)
            verify_load(original, 'remount recovered the previous executable')
            command(REWRITE_EXEC, rewrite, name, patch, 1, 2, staged=True)
            contents = original[:512] + rewritten + original[1536:]
            check(card.read_bytes() == installed[:512] + rewritten + installed[1536:],
                  'successful rewrite committed just the two desired blocks')
            verify_load(contents, 'SDK read the rewritten executable back')

            command(7, remove, name)
            deleted = card.read_bytes()
            handle = open_file(str(card), 0x80000000, 1, None, 3, 0x80, None)
            check(handle not in (None, P(-1).value), 'Windows reader denied new executable installation')
            try:
                command(SAVE_EXEC, save_exec, name, payload, 4, C.byref(timestamp), VERIFY_FLAG,
                        status=WRITE_ERROR, staged=True)
                check(card.read_bytes() == deleted and not list(root.glob('.vmu-*.tmp')),
                      'failed executable installation kept the previous directory, FAT and data')
            finally:
                check(close_handle(handle), 'released installation blocker')
            command(1, remount)
            check(file_size(DRIVE, name) < 0, 'remount found no executable after rejected installation')
            command(SAVE_EXEC, save_exec, name, payload, 4, C.byref(timestamp), VERIFY_FLAG, staged=True)
            verify_load(original, 'retried installation returned the full executable')
        finally:
            if sdk_live:
                check(exit_fs() == 0, 'SDK filesystem closed')
            check(store['shutdown']() == 0, 'synthetic card storage closed')

    return dict(checks=checks, dll_sha256=sha(dll), build_manifest_sha256=sha(manifest),
                retail_inputs_used=False, playable_game=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build', type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.build.resolve()), indent=2))
