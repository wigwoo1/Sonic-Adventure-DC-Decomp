"""Launch and reclaim the real VMU window through the native SDK adapter."""

import argparse
import ctypes as C
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from build_native_aspect_window import sha
from native_packet_test_support import bind
from verify_host_vmu_guest_save import EXPECTED_PAGE, PAGE, SIZE
from verify_native_vmu_checkpoint import BUSY, checkpoint_api
from verify_native_vmu_fs import I, P, U, Time
from verify_native_vmu_transfer import DATA_NAME, DISK_FULL, EXEC_NAME, SAVE_EXEC, Filesystem

WINDOW_PHASE, RECLAIM_PHASE, READY_PHASE = 1, 2, 4
EXPORT_FAILED = 7
WM_CLOSE, WM_KEYDOWN, WM_KEYUP = 0x10, 0x100, 0x101
VK_F5 = 0x74


class Handoff(C.Structure):
    _fields_ = [(name, U) for name in ('phase', 'pid', 'launch_error', 'child_exit', 'storage_status')]
    _fields_.append(('filesystem_status', I))


def bounded(fn, seconds=12):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = fn()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError('Timed out waiting for the VMU window or card')


def verify(build, window, seeder, automatic=False):
    dll = build / 'jp_native_vmu_fs.dll'
    manifest = build / 'build_verification.json'
    assert sha(dll) == json.loads(manifest.read_bytes())['DLL_sha256']
    lib = C.CDLL(str(dll))
    initialize = bind(lib, 'jp_vmu_handoff_initialize', I, C.c_wchar_p)
    start = bind(lib, 'jp_vmu_handoff_start', I, C.c_wchar_p, U)
    poll = bind(lib, 'jp_vmu_handoff_poll', I, C.POINTER(Handoff))
    shutdown = bind(lib, 'jp_vmu_handoff_shutdown', I)
    user = C.WinDLL('user32', use_last_error=True)
    kernel = C.WinDLL('kernel32', use_last_error=True)
    enum_callback = C.WINFUNCTYPE(I, P, P)
    enum_windows = bind(user, 'EnumWindows', I, enum_callback, P)
    window_pid = bind(user, 'GetWindowThreadProcessId', U, P, C.POINTER(U))
    window_class = bind(user, 'GetClassNameW', I, P, C.c_wchar_p, I)
    post = bind(user, 'PostMessageW', I, P, U, C.c_size_t, C.c_ssize_t)
    open_process = bind(kernel, 'OpenProcess', P, U, I, U)
    wait = bind(kernel, 'WaitForSingleObject', U, P, U)
    close_handle = bind(kernel, 'CloseHandle', I, P)
    checks = []

    def check(condition, label):
        if not condition:
            raise AssertionError(label)
        checks.append(label)

    def state():
        out = Handoff()
        assert poll(C.byref(out)) == 0
        return out

    def ready():
        result = state()
        return result if result.phase == READY_PHASE else None

    def find_window(pid):
        result = None

        @enum_callback
        def find(handle, _):
            nonlocal result
            value = U()
            window_pid(handle, C.byref(value))
            name = C.create_unicode_buffer(64)
            if value.value == pid and window_class(handle, name, len(name)) and name.value == 'HostVmuLcdDiagnostic':
                result = handle
                return 0
            return 1

        enum_windows(find, None)
        return result

    with tempfile.TemporaryDirectory(prefix='vmu-launch-') as directory:
        root = Path(directory)
        fixture = root / 'fixture'
        media = root / 'SDK card café'
        local = root / 'VMU window with spaces'
        for folder in fixture, media, local:
            folder.mkdir()
        for name in window.name, 'jp_native_vmu_store.dll', 'jp_native_audio.dll':
            shutil.copy2(window.parent / name, local / name)
        exe = local / window.name
        subprocess.run([str(seeder), '--seed', str(fixture)], check=True, capture_output=True, timeout=15)
        program = (fixture / 'VMU_A1.VMU').read_bytes()[:1536]
        companion = bytes(range(256)) * 2
        sdk = Filesystem(dll, media, initialize_store=initialize)
        sdk.mount(create=True)
        active = None
        try:
            sdk.command(3, sdk.format, C.create_string_buffer(b'HANDOFF'.ljust(32, b'\0')),
                        0, C.byref(sdk.date), 0)
            first = C.create_string_buffer(program)
            second = C.create_string_buffer(companion)
            prior = len(sdk.events)
            if automatic:
                export = bind(lib, 'jp_vmu_handoff_export', I, C.c_wchar_p, U, C.c_char_p,
                              P, U, C.c_char_p, P, U, C.POINTER(Time))
                original = sdk.card.read_bytes()
                too_large = C.create_string_buffer(200 * 512)
                check(export(str(exe), 5, EXEC_NAME, first, 3, DATA_NAME, too_large,
                             200, C.byref(sdk.date)) == 0, 'queued a paired export that exceeds card capacity')

                def export_terminal():
                    value = state()
                    return value if value.phase in (WINDOW_PHASE, EXPORT_FAILED) else None

                result = bounded(export_terminal)
                check(result.phase == EXPORT_FAILED and not result.pid and result.filesystem_status == DISK_FULL,
                      'failed export reports disk full without launching a process')
                check(sdk.card.read_bytes() == original and
                      [event[:3] for event in sdk.events[prior:]] == [(0, SAVE_EXEC, DISK_FULL)],
                      'failed export preserved the card with no removal event')
                sdk.command(1, sdk.remount)
                prior = len(sdk.events)
                location = C.create_unicode_buffer(str(exe))
                check(export(location, 5, EXEC_NAME, first, 3, DATA_NAME, second, 1,
                             C.byref(sdk.date)) == 0, 'queued the export and window launch together')
                location.value = 'changed after queuing'
                check(start(str(exe), 5) == BUSY and shutdown() == BUSY,
                      'manual launch and shutdown cannot interrupt an active export')
                result = bounded(export_terminal)
                check(result.phase == WINDOW_PHASE and sdk.events[prior][:3] == (0, SAVE_EXEC, 0),
                      'polling launched the copied path after delivering export completion')
                prior += 1
                before = sdk.card.read_bytes()
            else:
                check(sdk.export(0, EXEC_NAME, first, 3, DATA_NAME, second, 1, C.byref(sdk.date)) == 0,
                      'SDK queued the executable and companion')
                check(start(str(exe), 5) == BUSY, 'launch refused to release the card before export completed')
                sdk.settle(SAVE_EXEC, prior)
                before = sdk.card.read_bytes()
                prior = len(sdk.events)
                check(start(str(exe), 5) == 0, 'native adapter launched the separate writable window')
                result = state()
            check(result.phase == WINDOW_PHASE and result.pid and not result.launch_error,
                  'adapter reports a live window process')
            check(shutdown() == BUSY, 'adapter refused storage shutdown during a handoff')
            check(sdk.events[prior:] == [(0, 2, 0, 0, sha(sdk.card))], 'SDK delivered card removal before launch')
            active = bounded(lambda: find_window(result.pid))
            process = open_process(0x00100000, 0, result.pid)
            assert process
            competitor = checkpoint_api(window.parent / 'jp_native_vmu_store.dll')
            assert competitor['initialize'](str(media)) == 0
            try:
                check(competitor['open'](0) == BUSY, 'real VMU window owns the card lease')
                competitor['clear_error']()
                check(post(active, WM_KEYDOWN, ord('Z'), 0), 'delivered A press to the real window')
                expected = before[:PAGE] + EXPECTED_PAGE + before[PAGE + SIZE:]

                def save_visible():
                    # Keep A held until the guest has executed its firmware write.
                    if sdk.card.read_bytes() == expected:
                        return True
                    assert post(active, WM_KEYDOWN, VK_F5, 0)
                    return False

                bounded(save_visible)
                assert post(active, WM_KEYUP, ord('Z'), 0)
                check(True, 'window checkpoint reached the original SDK image byte-for-byte')
                assert post(active, WM_CLOSE, 0, 0)
                check(wait(process, 5000) == 0, 'actual window closed and released its lease')
                active = None
                check(competitor['open'](0) == 0, 'another owner acquired the card immediately after close')
                try:
                    blocked = state()
                    check(blocked.phase == RECLAIM_PHASE and blocked.storage_status == BUSY,
                          'native reclaim waits while another owner holds the card')
                finally:
                    assert competitor['close'](0) == 0
                done = bounded(ready)
                check(done.child_exit == 0 and not done.launch_error and not done.filesystem_status,
                      'adapter remounted the card after the competitor released it')
            finally:
                assert competitor['shutdown']() == 0
                close_handle(process)
            saved = program[:PAGE] + EXPECTED_PAGE + program[PAGE + SIZE:]
            check(sdk.read(EXEC_NAME, 3) == saved and sdk.read(DATA_NAME, 1) == companion,
                  'SDK read returned guest data and the unaffected companion')

            check(start(str(local / 'missing-window.exe'), 4) == 0,
                  'started recovery for a Windows launch failure')
            done = bounded(ready)
            check(done.launch_error != 0 and not done.pid and sdk.card.read_bytes() == expected,
                  'launch failure reported separately and restored the unchanged SDK card')
            check(sdk.read(EXEC_NAME, 3) == saved, 'SDK could reopen the executable after launch failure')

            remove = bind(lib, 'buDeleteFile', I, I, C.c_char_p)
            sdk.command(7, remove, EXEC_NAME)
            rejected_image = sdk.card.read_bytes()
            check(start(str(exe), 4) == 0, 'launched the window on a card without an executable')
            rejected = bounded(ready)
            check(rejected.pid and rejected.child_exit == 21 and not rejected.launch_error,
                  'reported the child boot error separately from a Windows launch failure')
            check(sdk.card.read_bytes() == rejected_image and sdk.read(DATA_NAME, 1) == companion,
                  'SDK recovered the unchanged card after the child rejected it')
        finally:
            if active:
                post(active, WM_CLOSE, 0, 0)
                bounded(ready)
            assert sdk.exit() == 0
            check(shutdown() == 0, 'closed SDK storage and handoff owner')

    return dict(checks=checks, dll_sha256=sha(dll), manifest_sha256=sha(manifest),
                window_sha256=sha(window),
                retail_inputs_used=False, playable_game=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('build', 'window', 'seeder'):
        parser.add_argument(field, type=Path)
    parser.add_argument('--automatic', action='store_true')
    args = parser.parse_args()
    print(json.dumps(verify(*(getattr(args, field).resolve() for field in
                             ('build', 'window', 'seeder')), automatic=args.automatic), indent=2))
