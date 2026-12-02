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
from verify_native_vmu_checkpoint import BUSY, STATE, checkpoint_api
from verify_native_vmu_fs import I, P, U, Time
from verify_native_vmu_transfer import DATA_NAME, DISK_FULL, EXEC_NAME, SAVE_EXEC, Filesystem

WINDOW_PHASE, RECLAIM_PHASE, READY_PHASE = 1, 2, 4
EXPORT_FAILED = 7
READ_READY, READ_FAILED = 9, 10
WM_CLOSE, WM_KEYDOWN, WM_KEYUP = 0x10, 0x100, 0x101
VK_F5, VK_F7, VK_F8 = 0x74, 0x76, 0x77
WAIT_TIMEOUT = 258
GENERIC_READ, FILE_SHARE_READ, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL = 0x80000000, 1, 3, 0x80
GWL_EXSTYLE, WS_EX_TOPMOST = -20, 0x8
HANDOFF_WRITE, HANDOFF_SOUND, HANDOFF_HIDDEN, HANDOFF_WIDGET = 1, 2, 4, 8
# The in-process fixture needs at most eight 4-ms guest quanta for its write.
GUEST_SETTLE_SECONDS = 0.05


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


def verify(build, window, seeder, automatic=False, widget=False, start_widget=False, readback=False, *,
           guest_return=False):
    if guest_return and not (automatic and readback and (widget or start_widget)):
        raise ValueError('F8 verification needs automatic export, widget mode and host readback')
    dll = build / 'jp_native_vmu_fs.dll'
    manifest = build / 'build_verification.json'
    assert sha(dll) == json.loads(manifest.read_bytes())['DLL_sha256']
    lib = C.CDLL(str(dll))
    initialize = bind(lib, 'jp_vmu_handoff_initialize', I, C.c_wchar_p)
    start = bind(lib, 'jp_vmu_handoff_start', I, C.c_wchar_p, U)
    poll = bind(lib, 'jp_vmu_handoff_poll', I, C.POINTER(Handoff))
    shutdown = bind(lib, 'jp_vmu_handoff_shutdown', I)
    if automatic:
        request_return = bind(lib, 'jp_vmu_handoff_request_return', I)
    if readback:
        read_file = bind(lib, 'jp_vmu_handoff_readback', I, C.c_char_p, P, U)
    user = C.WinDLL('user32', use_last_error=True)
    kernel = C.WinDLL('kernel32', use_last_error=True)
    enum_callback = C.WINFUNCTYPE(I, P, P)
    enum_windows = bind(user, 'EnumWindows', I, enum_callback, P)
    window_pid = bind(user, 'GetWindowThreadProcessId', U, P, C.POINTER(U))
    window_class = bind(user, 'GetClassNameW', I, P, C.c_wchar_p, I)
    window_style = bind(user, 'GetWindowLongPtrW', C.c_ssize_t, P, I)
    post = bind(user, 'PostMessageW', I, P, U, C.c_size_t, C.c_ssize_t)
    send = bind(user, 'SendMessageTimeoutW', C.c_ssize_t, P, U, C.c_size_t,
                C.c_ssize_t, U, U, C.POINTER(C.c_size_t))
    open_process = bind(kernel, 'OpenProcess', P, U, I, U)
    open_file = bind(kernel, 'CreateFileW', P, C.c_wchar_p, U, U, P, U, U, P)
    wait = bind(kernel, 'WaitForSingleObject', U, P, U)
    close_handle = bind(kernel, 'CloseHandle', I, P)
    checks = []
    flags = HANDOFF_WRITE | HANDOFF_HIDDEN
    if start_widget:
        flags |= HANDOFF_WIDGET | HANDOFF_SOUND

    def check(condition, label):
        if not condition:
            raise AssertionError(label)
        checks.append(label)

    def key_message(window, message, key):
        result = C.c_size_t()
        assert send(window, message, key, 0, 2, 1000, C.byref(result)), (
            f'VMU window did not process key {key}, Win32 error {C.get_last_error()}')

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
            if readback:
                check(read_file(DATA_NAME, second, 1) < 0, 'readback requires a completed handoff')
            prior = len(sdk.events)
            if automatic:
                check(request_return() == STATE, 'return request without a child leaves the SDK card mounted')
                export = bind(lib, 'jp_vmu_handoff_export', I, C.c_wchar_p, U, C.c_char_p,
                              P, U, C.c_char_p, P, U, C.POINTER(Time))
                original = sdk.card.read_bytes()
                too_large = C.create_string_buffer(200 * 512)
                check(export(str(exe), flags, EXEC_NAME, first, 3, DATA_NAME, too_large,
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
                check(export(location, flags, EXEC_NAME, first, 3, DATA_NAME, second, 1,
                             C.byref(sdk.date)) == 0, 'queued the export and window launch together')
                location.value = 'changed after queuing'
                check(start(str(exe), flags) == BUSY and shutdown() == BUSY,
                      'manual launch and shutdown cannot interrupt an active export')
                result = bounded(export_terminal)
                check(result.phase == WINDOW_PHASE and sdk.events[prior][:3] == (0, SAVE_EXEC, 0),
                      'polling launched the copied path after delivering export completion')
                prior += 1
                before = sdk.card.read_bytes()
            else:
                check(sdk.export(0, EXEC_NAME, first, 3, DATA_NAME, second, 1, C.byref(sdk.date)) == 0,
                      'SDK queued the executable and companion')
                check(start(str(exe), flags) == BUSY, 'launch refused to release the card before export completed')
                sdk.settle(SAVE_EXEC, prior)
                before = sdk.card.read_bytes()
                prior = len(sdk.events)
                check(start(str(exe), flags) == 0, 'native adapter launched the separate writable window')
                result = state()
            check(result.phase == WINDOW_PHASE and result.pid and not result.launch_error,
                  'adapter reports a live window process')
            if readback:
                check(read_file(DATA_NAME, second, 1) == -1, 'readback cannot start while the window owns the card')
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
                if widget:
                    key_message(active, WM_KEYDOWN, VK_F7)
                    check(window_style(active, GWL_EXSTYLE) & WS_EX_TOPMOST,
                          'card-backed window entered the topmost widget mode')
                if start_widget:
                    check(bounded(lambda: window_style(active, GWL_EXSTYLE) & WS_EX_TOPMOST),
                          'host started the card-backed window directly in widget mode')
                expected = before[:PAGE] + EXPECTED_PAGE + before[PAGE + SIZE:]

                def press_guest_a():
                    # The fixture repeats firmware writes while A is held.
                    # Release it and let the guest return to flash before saving.
                    key_message(active, WM_KEYDOWN, ord('Z'))
                    time.sleep(GUEST_SETTLE_SECONDS)
                    key_message(active, WM_KEYUP, ord('Z'))
                    time.sleep(GUEST_SETTLE_SECONDS)

                def save_button_cycle():
                    press_guest_a()
                    key_message(active, WM_KEYDOWN, VK_F5)
                    # Read only after the atomic replacement handler returns.
                    return sdk.card.read_bytes() == expected

                if guest_return:
                    press_guest_a()
                    reader = open_file(str(sdk.card), GENERIC_READ, FILE_SHARE_READ, None,
                                       OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, None)
                    check(reader not in (None, P(-1).value), 'Windows reader prevents card replacement')
                    try:
                        key_message(active, WM_KEYDOWN, VK_F8)
                        check(wait(process, 0) == WAIT_TIMEOUT and state().phase == WINDOW_PHASE,
                              'failed F8 left the real widget running with the card')
                        check(sdk.card.read_bytes() == before,
                              'failed F8 preserved the entire last committed card')
                        check(window_style(active, GWL_EXSTYLE) & WS_EX_TOPMOST,
                              'failed F8 left the widget pinned')
                        check(read_file(DATA_NAME, second, 1) < 0,
                              'host readback remains unavailable while the widget retains the card')
                    finally:
                        assert close_handle(reader)
                    key_message(active, WM_KEYDOWN, VK_F8)
                else:
                    try:
                        bounded(save_button_cycle)
                    except AssertionError as error:
                        actual = sdk.card.read_bytes()
                        raise AssertionError(
                            f'VMU checkpoint probe failed; saved prefix {actual[PAGE:PAGE+8].hex()}, '
                            f'expected {EXPECTED_PAGE[:8].hex()}, '
                            f'card bytes outside guest page changed: '
                            f'{actual[:PAGE] != before[:PAGE] or actual[PAGE+SIZE:] != before[PAGE+SIZE:]}'
                        ) from error
                    check(True, 'delivered an A press and release to the real window before F5')
                    check(True, 'window checkpoint reached the original SDK image byte-for-byte')
                    if widget or start_widget:
                        check(window_style(active, GWL_EXSTYLE) & WS_EX_TOPMOST,
                              'widget stayed pinned through its checkpoint')
                    if automatic:
                        check(request_return() == request_return() == 0,
                              'host can request return twice from an active VMU window')
                        assert state().phase == WINDOW_PHASE
                    else:
                        assert post(active, WM_CLOSE, 0, 0)
                check(wait(process, 5000) == 0, 'actual window closed and released its lease')
                active = None
                if guest_return:
                    check(sdk.card.read_bytes() == expected,
                          'F8 retry saved the guest page and preserved all surrounding card bytes')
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

            if readback:
                def read_terminal():
                    value = state()
                    return value if value.phase in (READ_READY, READ_FAILED) else None

                for name, blocks, label in (
                    (b'ABSENT', 1, 'missing file'),
                    (EXEC_NAME, 1, 'short destination'),
                    (DATA_NAME, 2, 'oversized destination'),
                ):
                    poison = bytes([0xA5]) * (blocks * 512)
                    destination = C.create_string_buffer(poison, len(poison))
                    check(read_file(name, destination, blocks) == 0, f'queued readback with {label}')
                    done = bounded(read_terminal)
                    check(done.phase == READ_FAILED and done.filesystem_status < 0 and
                          not done.child_exit and destination.raw == poison,
                          f'{label} left the destination and child result intact')

                data = C.create_string_buffer(1536)
                name = C.create_string_buffer(EXEC_NAME)
                prior = len(sdk.events)
                check(read_file(name, data, 3) == 0, 'queued complete guest file readback')
                name.value = b'CHANGED'
                check(read_file(DATA_NAME, second, 1) == -1 and shutdown() == BUSY,
                      'overlapping readback and shutdown refused while reading')
                done = bounded(read_terminal)
                check(done.phase == READ_READY and not done.filesystem_status and data.raw == saved and
                      [event[:3] for event in sdk.events[prior:]] == [(0, 11, 0)],
                      'polling returned all guest bytes and delivered the SDK completion')
                check(read_file(DATA_NAME, second, 1) == 0, 'queued companion readback')
                check(bounded(read_terminal).phase == READ_READY and second.raw[:512] == companion,
                      'companion readback returned its exact block')

            check(start(str(local / 'missing-window.exe'), 4) == 0,
                  'started recovery for a Windows launch failure')
            done = bounded(ready)
            check(done.launch_error != 0 and not done.pid and sdk.card.read_bytes() == expected,
                  'launch failure reported separately and restored the unchanged SDK card')
            if readback:
                check(read_file(DATA_NAME, second, 1) < 0, 'failed launch cannot be imported')
            check(sdk.read(EXEC_NAME, 3) == saved, 'SDK could reopen the executable after launch failure')

            if automatic:
                check(start(str(exe), flags) == request_return() == 0,
                      'host can queue return immediately after starting a child')
                done = bounded(ready)
                check(done.pid and not done.child_exit and not done.launch_error and
                      sdk.card.read_bytes() == expected,
                      'early return closed the new window and preserved the last committed card')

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
    parser.add_argument('--readback', action='store_true')
    parser.add_argument('--guest-return', action='store_true', help='use F8 with a blocked first save')
    view = parser.add_mutually_exclusive_group()
    view.add_argument('--widget', action='store_true')
    view.add_argument('--start-widget', action='store_true')
    args = parser.parse_args()
    if args.guest_return and not (args.automatic and args.readback and (args.widget or args.start_widget)):
        parser.error('--guest-return requires --automatic, --readback and a widget mode')
    print(json.dumps(verify(*(getattr(args, field).resolve() for field in
                             ('build', 'window', 'seeder')), automatic=args.automatic,
                            widget=args.widget, start_widget=args.start_widget,
                            readback=args.readback, guest_return=args.guest_return), indent=2))
