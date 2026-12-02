"""Open a local VMU card in the widget and export selected files after return."""

import argparse
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time

from native_packet_test_support import bind


I, U, P = C.c_int32, C.c_uint32, C.c_void_p
DRIVE_A1, BLOCK_BYTES, CARD_BLOCKS = 0, 512, 256
SDK_WORK_BYTES = 8 * 7712
WRITE, AUDIO, WIDGET = 1, 2, 8
WINDOW, READY, MOUNT_FAILED, READ_READY, READ_FAILED = 1, 4, 5, 9, 10


class HandoffInfo(C.Structure):
    _fields_ = [(name, U) for name in ('phase', 'pid', 'launch_error', 'child_exit', 'storage_status')]
    _fields_.append(('filesystem_status', I))


class CardSession:
    def __init__(self, dll):
        self.lib = C.CDLL(str(dll))
        self.initialize = bind(self.lib, 'jp_vmu_handoff_initialize', I, C.c_wchar_p)
        self.shutdown = bind(self.lib, 'jp_vmu_handoff_shutdown', I)
        self.open_card = bind(self.lib, 'jp_vmu_store_open', I, U)
        self.start_sdk = bind(self.lib, 'buInit', I, I, I, P, P)
        self.stop_sdk = bind(self.lib, 'buExit', I)
        self.server = bind(self.lib, 'buExecServer', None)
        self.status = bind(self.lib, 'buStat', I, I)
        self.ready = bind(self.lib, 'buIsReady', I, I)
        self.size = bind(self.lib, 'buGetFileSize', I, I, C.c_char_p)
        self.start_window = bind(self.lib, 'jp_vmu_handoff_start', I, C.c_wchar_p, U)
        self.poll = bind(self.lib, 'jp_vmu_handoff_poll', I, C.POINTER(HandoffInfo))
        self.readback = bind(self.lib, 'jp_vmu_handoff_readback', I, C.c_char_p, P, U)
        self.work = C.create_string_buffer(SDK_WORK_BYTES)

    @staticmethod
    def checked(code, action):
        if code:
            raise RuntimeError(f'{action} failed ({code}).')

    def wait_for_sdk(self, action):
        deadline = time.monotonic() + 10
        while self.status(DRIVE_A1) != 0:
            if time.monotonic() >= deadline:
                raise RuntimeError(f'{action} did not finish.')

    def mount(self, directory, *, create=False):
        self.checked(self.initialize(str(directory)), 'Initializing local VMU storage')
        try:
            if create:
                create_card = bind(self.lib, 'jp_vmu_store_create', I, U)
                self.checked(create_card(DRIVE_A1), 'Creating a fresh A1 card')
            self.checked(self.open_card(DRIVE_A1), 'Opening the A1 card')
            self.checked(self.start_sdk(15, 1, self.work, None), 'Starting the VMU filesystem')
        except BaseException:
            self.shutdown()
            raise
        try:
            self.server()
            self.wait_for_sdk('VMU mount')
            if not create and not self.ready(DRIVE_A1):
                raise RuntimeError('The existing A1 card could not be mounted.')
        except BaseException:
            self.close()
            raise

    def state(self):
        info = HandoffInfo()
        self.checked(self.poll(C.byref(info)), 'Polling VMU handoff')
        return info

    def close(self):
        self.checked(self.stop_sdk(), 'Closing the VMU filesystem')
        self.checked(self.shutdown(), 'Releasing local VMU storage')


def write_return(output, payloads, metadata):
    with tempfile.TemporaryDirectory(prefix='.vmu-return-', dir=output.parent) as temp:
        stage = Path(temp) / 'files'
        stage.mkdir()
        results = []
        for index, (name, payload) in enumerate(payloads, 1):
            filename = f'{index:02d}-{name}.bin'
            (stage / filename).write_bytes(payload)
            results.append(dict(vmu_name=name, file=filename, bytes=len(payload),
                                sha256=hashlib.sha256(payload).hexdigest()))
        report = dict(metadata, files=results)
        (stage / 'return.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        # On Windows rename requires the destination not to exist.
        os.rename(stage, output)
    return report


def validate_vmu_names(names):
    if not names or len(names) != len(set(names)) or len(names) > CARD_BLOCKS:
        raise ValueError('Choose a unique list of VMU filenames.')
    if any(not re.fullmatch(r'[A-Za-z0-9_-]{1,12}', name) for name in names):
        raise ValueError('VMU names must use 1–12 letters, digits, underscores or hyphens.')


class VmuRoundTrip:
    """Advance the host/VMU handoff from its SDK owner thread."""

    def __init__(self, dll, window, card_dir, names, output, *, sound=False):
        validate_vmu_names(names)
        if output.exists() or not output.parent.is_dir():
            raise ValueError('Choose a new output directory with an existing parent.')
        if not dll.is_file() or not window.is_file():
            raise ValueError('Choose an existing filesystem DLL and widget executable.')
        self.card = card_dir / 'VMU_A1.VMU'
        if not self.card.is_file():
            raise ValueError('The card folder must contain an existing VMU_A1.VMU image.')
        self.dll, self.window, self.card_dir, self.names = dll, window, card_dir, names
        self.output = output
        self.flags = WRITE | WIDGET | (AUDIO if sound else 0)
        self.session = None
        self.result = None
        self.returns = []
        self.next_suffix = 2

    @classmethod
    def from_config(cls, path):
        config = json.loads(path.read_bytes())
        paths = ('dll', 'window', 'card_directory', 'output')
        if (not isinstance(config, dict) or set(config) - {*paths, 'read', 'sound'} or
                not all(isinstance(config.get(name), str) and config[name] for name in paths) or
                not isinstance(config.get('read'), list) or
                not all(isinstance(name, str) for name in config['read']) or
                not isinstance(config.get('sound', False), bool)):
            raise ValueError('The VMU configuration needs dll, window, card_directory, read and output values.')
        dll, window, card, output = ((path.parent / config[name]).resolve() for name in paths)
        return cls(dll, window, card, config['read'], output, sound=config.get('sound', False))

    @property
    def active(self):
        return self.session is not None

    def _choose_output(self):
        if not self.returns:
            if self.output.exists():
                raise ValueError('The configured VMU return directory already exists.')
            return self.output
        while True:
            candidate = self.output.with_name(f'{self.output.name}-{self.next_suffix:03d}')
            self.next_suffix += 1
            if not candidate.exists():
                return candidate

    def start(self):
        if self.active:
            return
        self.current_output = self._choose_output()
        self.announced = False
        self.destination = None
        self.payloads = []
        session = CardSession(self.dll)
        session.mount(self.card_dir)
        try:
            requests = [(name, session.size(DRIVE_A1, name.encode('ascii'))) for name in self.names]
            for name, blocks in requests:
                if not 0 < blocks <= CARD_BLOCKS:
                    raise ValueError(f'VMU file {name} is missing or has an invalid block count.')
            self.requests = iter(requests)
            self.before = hashlib.sha256(self.card.read_bytes()).hexdigest()
            session.checked(session.start_window(str(self.window), self.flags),
                            'Starting the writable VMU widget')
        except BaseException:
            session.close()
            raise
        self.session = session

    def _close(self):
        self.session.close()
        self.session = None

    def _queue_next_read(self):
        request = next(self.requests, None)
        if request is None:
            after = hashlib.sha256(self.card.read_bytes()).hexdigest()
            self._close()
            self.result = write_return(self.current_output, self.payloads, dict(
                card_changed=self.before != after, initial_card_sha256=self.before,
                returned_card_sha256=after))
            self.returns.append(dict(output=self.current_output.name, report=self.result))
            return
        self.name, blocks = request
        self.destination = C.create_string_buffer(blocks * BLOCK_BYTES)
        code = self.session.readback(self.name.encode('ascii'), self.destination, blocks)
        if code:
            self._close()
            raise RuntimeError(f'Queueing {self.name} for readback failed ({code}).')
        self.read_deadline = time.monotonic() + 10

    def pump(self):
        if not self.active:
            return
        state = self.session.state()
        if self.destination is not None:
            if state.phase == READ_READY:
                self.payloads.append((self.name, self.destination.raw))
                self._queue_next_read()
            elif state.phase == READ_FAILED:
                self._close()
                raise RuntimeError(f'VMU readback failed for {self.name} ({state.filesystem_status}).')
            elif time.monotonic() >= self.read_deadline:
                raise RuntimeError(f'VMU readback timed out for {self.name}.')
        elif state.phase in (READY, MOUNT_FAILED):
            if state.launch_error or state.child_exit:
                self._close()
                raise RuntimeError(f'Widget launch or execution failed ({state.launch_error}, {state.child_exit}).')
            if state.phase == MOUNT_FAILED:
                self._close()
                raise RuntimeError(f'VMU remount failed ({state.storage_status}, {state.filesystem_status}).')
            self._queue_next_read()
        elif state.phase == WINDOW and not self.announced:
            print(f'VMU widget launched (PID {state.pid}). Use F8 to save and return.',
                  file=sys.stderr, flush=True)
            self.announced = True

    def wait(self):
        while self.active:
            self.pump()
            if self.active:
                time.sleep(0.002 if self.destination is not None else 0.02)
        return self.result


def round_trip(dll, window, card_dir, names, output, *, sound=False):
    transaction = VmuRoundTrip(dll, window, card_dir, names, output, sound=sound)
    transaction.start()
    return transaction.wait()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('dll', 'window', 'card-directory', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--read', action='append', required=True, help='VMU filename to export after return')
    parser.add_argument('--sound', action='store_true', help='enable widget audio')
    args = parser.parse_args()
    try:
        result = round_trip(args.dll.resolve(), args.window.resolve(), args.card_directory.resolve(),
                            args.read, args.output.resolve(), sound=args.sound)
    except KeyboardInterrupt:
        parser.exit(130, 'VMU host canceled. The widget can finish independently.\n')
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f'{error}\n')
    print(json.dumps(result, indent=2))
