"""Exercise an executable/companion export as one native VMU card transaction."""

import argparse
import ctypes as C
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from build_native_aspect_window import sha
from native_packet_test_support import bind
from verify_native_vmu_checkpoint import BUSY
from verify_native_vmu_fs import COMPLETE, INIT, PROGRESS, I, P, U, Time
from verify_native_vmu_store import binding

EXEC_NAME = b'SAVE-LAMP'
DATA_NAME = b'COMPANION'
KEEP_NAME = b'KEEP'
SAVE_EXEC = 13
DISK_FULL = -252
WRITE_ERROR = -192
SDK_BUSY = -1
VERIFY = 0x80000000


class Filesystem:
    def __init__(self, dll, root, marker=None, initialize_store=None):
        lib, self.store = binding(dll)
        self.card = root / 'VMU_A1.VMU'
        self.events = []
        self.progress = []
        self.marker = marker
        self.work = C.create_string_buffer(8 * 7712)
        self.date = Time(2026, 12, 2, 9, 0, 0, 3)
        self.init = bind(lib, 'buInit', I, I, I, P, INIT)
        self.exit = bind(lib, 'buExit', I)
        self.server = bind(lib, 'buExecServer', None)
        self.stat = bind(lib, 'buStat', I, I)
        self.last_error = bind(lib, 'buGetLastError', I, I)
        self.remount = bind(lib, 'buRemount', I, I)
        self.format = bind(lib, 'buFormatDisk', I, I, P, I, C.POINTER(Time), U)
        self.save = bind(lib, 'buSaveFile', I, I, C.c_char_p, P, U, C.POINTER(Time), U)
        self.load = bind(lib, 'buLoadFile', I, I, C.c_char_p, P, U)
        self.size = bind(lib, 'buGetFileSize', I, I, C.c_char_p)
        self.export = bind(lib, 'jp_vmu_queue_card_export', I, I, C.c_char_p, P, U,
                           C.c_char_p, P, U, C.POINTER(Time))
        set_complete = bind(lib, 'buSetCompleteCallback', None, COMPLETE)
        set_progress = bind(lib, 'buSetProgressCallback', None, PROGRESS)

        @COMPLETE
        def complete(drive, operation, status, _param):
            self.events.append((drive, operation, status, self.last_error(drive), sha(self.card)))
            return 0

        @PROGRESS
        def progress(drive, operation, count, _total):
            if operation != SAVE_EXEC:
                return 0
            digest = sha(self.card)
            self.progress.append(digest)
            if drive == 0 and count >= 2 and self.marker:
                self.marker.write_text(digest, encoding='ascii')
                time.sleep(30)
            return 0

        @INIT
        def setup():
            set_complete(complete)
            set_progress(progress)

        self.callbacks = (complete, progress, setup)
        initialize = initialize_store or self.store['initialize']
        assert initialize(str(root)) == 0

    def mount(self, create=False):
        if create:
            assert self.store['create'](0) == 0
        assert self.store['open'](0) == 0
        assert self.init(15, 1, self.work, self.callbacks[-1]) == 0
        self.server()
        self.settle(1, 0)

    def settle(self, operation, event_index, result=0):
        for _ in range(10000):
            if self.stat(0) == 0:
                break
        else:
            raise AssertionError('SDK command timed out')
        actual = self.events[event_index:]
        if len(actual) != 1 or actual[0][:4] != (0, operation, result, result):
            raise AssertionError(f'operation {operation}: expected {result}; observed {actual}')
        assert actual[0][-1] == sha(self.card)

    def command(self, operation, function, *args):
        marker = len(self.events)
        assert function(0, *args) == 0
        self.settle(operation, marker)

    def read(self, name, blocks):
        data = C.create_string_buffer(blocks * 512)
        self.command(11, self.load, name, data, blocks)
        return data.raw

    def close(self):
        assert self.exit() == self.store['shutdown']() == 0


def crash_child(dll, root, source, marker):
    sdk = Filesystem(dll, root, marker)
    sdk.mount()
    image = C.create_string_buffer(source.read_bytes()[:1536])
    data = C.create_string_buffer(bytes(512))
    before = len(sdk.events)
    assert sdk.export(0, EXEC_NAME, image, 3, DATA_NAME, data, 1, C.byref(sdk.date)) == 0
    sdk.settle(SAVE_EXEC, before)
    raise AssertionError('Crash test did not stop at the progress callback')


def verify(sdk_build, seed_probe):
    dll = sdk_build / 'jp_native_vmu_fs.dll'
    manifest = sdk_build / 'build_verification.json'
    assert sha(dll) == json.loads(manifest.read_bytes())['DLL_sha256']
    checks = []

    def check(condition, label):
        if not condition:
            raise AssertionError(label)
        checks.append(label)

    with tempfile.TemporaryDirectory(prefix='vmu-paired-transfer-') as directory:
        root = Path(directory)
        source = root / 'fixture'
        destination = root / 'card'
        source.mkdir()
        destination.mkdir()
        subprocess.run([str(seed_probe), '--seed', str(source)], check=True,
                       capture_output=True, timeout=15)
        fixture = source / 'VMU_A1.VMU'
        executable = fixture.read_bytes()[:1536]
        exec_buffer = C.create_string_buffer(executable)
        keep = bytes(range(256)) * 2
        companion = bytes(range(255, -1, -1)) * 8
        data_buffer = C.create_string_buffer(companion)

        sdk = Filesystem(dll, destination)
        sdk.mount(create=True)
        sdk.command(3, sdk.format, C.create_string_buffer(b'TRANSFER TEST'.ljust(32, b'\0')),
                    0, C.byref(sdk.date), 0)
        sdk.command(12, sdk.save, KEEP_NAME, C.create_string_buffer(keep), 1, C.byref(sdk.date), VERIFY)
        original = sdk.card.read_bytes()
        sdk.close()

        marker = root / 'mid-transfer'
        crash_cmd = [sys.executable, '-B', str(Path(__file__).resolve()), '--child',
                     str(dll), str(destination), str(fixture), str(marker)]
        with subprocess.Popen(crash_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as child:
            try:
                deadline = time.monotonic() + 12
                while not marker.exists() and child.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.02)
                check(marker.exists() and child.poll() is None, 'native SDK worker reached live transfer progress')
                check(marker.read_text(encoding='ascii') == sha(sdk.card) and sdk.card.read_bytes() == original,
                      'disk still held the previous card during the transfer')
            finally:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=10)
        check(sdk.card.read_bytes() == original, 'terminating the transfer process preserved every disk byte')

        sdk = Filesystem(dll, destination)
        sdk.mount()
        try:
            check(sdk.size(0, EXEC_NAME) < 0 and sdk.size(0, DATA_NAME) < 0,
                  'next owner mounted and found neither staged file')
            check(sdk.read(KEEP_NAME, 1) == keep, 'previous file remained readable after termination')

            def paired(data, blocks, expected, mutate=False):
                before = len(sdk.events)
                sdk.progress.clear()
                first_name = C.create_string_buffer(EXEC_NAME)
                second_name = C.create_string_buffer(DATA_NAME)
                args = (0, first_name, exec_buffer, 3, second_name, data, blocks, C.byref(sdk.date))
                previous = sha(sdk.card)
                check(sdk.export(*args) == 0 and len(sdk.events) == before,
                      'paired export queued as one asynchronous SDK command')
                check(sdk.export(*args) == SDK_BUSY, 'second request could not replace the queued pair')
                if mutate:
                    first_name.value = b'CHANGED'
                    second_name.value = b'CHANGED'
                sdk.settle(SAVE_EXEC, before, expected)
                check(bool(sdk.progress) and all(item == previous for item in sdk.progress),
                      'each progress callback saw the pre-transfer image')
                checks.append(f'one final SDK completion reported {expected} and its callback saw the settled image')

            oversized = C.create_string_buffer(200 * 512)
            paired(oversized, 200, DISK_FULL)
            check(sdk.card.read_bytes() == original, 'failed companion discarded the staged executable')
            sdk.command(1, sdk.remount)
            check(sdk.size(0, EXEC_NAME) < 0 and sdk.size(0, DATA_NAME) < 0,
                  'remount found neither file after the companion failed')

            kernel = C.WinDLL('kernel32', use_last_error=True)
            open_file = bind(kernel, 'CreateFileW', P, C.c_wchar_p, U, U, P, U, U, P)
            close_handle = bind(kernel, 'CloseHandle', I, P)
            handle = open_file(str(sdk.card), 0x80000000, 1, None, 3, 0x80, None)
            check(handle not in (None, P(-1).value), 'Windows reader blocked the final image replacement')
            try:
                paired(data_buffer, 4, WRITE_ERROR)
                check(sdk.card.read_bytes() == original and not list(destination.glob('.vmu-*.tmp')),
                      'failed final commit kept the prior image and removed staging')
            finally:
                check(close_handle(handle) != 0, 'released Windows reader')
            sdk.command(1, sdk.remount)

            paired(data_buffer, 4, 0, mutate=True)
            check(sdk.read(EXEC_NAME, 3) == executable and sdk.read(DATA_NAME, 4) == companion,
                  'successful retry installed both files using the original queued names')
            check(sdk.read(KEEP_NAME, 1) == keep, 'independent file preserved across all paired exports')
        finally:
            sdk.close()

        before_boot = sha(sdk.card)
        guest = subprocess.run([str(seed_probe), '--read', str(destination)], capture_output=True,
                               text=True, timeout=20, check=True)
        check('first=00; saved indicator=0' in guest.stdout and sha(sdk.card) == before_boot,
              'actual guest booted the SDK-installed program after the handoff')

    return dict(checks=checks, dll_sha256=sha(dll), build_manifest_sha256=sha(manifest),
                fixture_probe_sha256=sha(seed_probe), retail_inputs_used=False, playable_game=False)


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--child':
        crash_child(*map(Path, sys.argv[2:]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument('sdk_build', type=Path)
        parser.add_argument('fixture_probe', type=Path)
        args = parser.parse_args()
        print(json.dumps(verify(args.sdk_build.resolve(), args.fixture_probe.resolve()), indent=2))
