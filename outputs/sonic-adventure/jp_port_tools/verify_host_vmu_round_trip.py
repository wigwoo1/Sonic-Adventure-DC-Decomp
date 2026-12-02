"""Exercise the local VMU command with a temporary authored card and a real widget."""

import argparse
import ctypes as C
import json
from pathlib import Path
from queue import Queue
import re
import subprocess
import sys
from threading import Thread
import time

from build_native_aspect_window import sha
from native_packet_test_support import bind
from verify_host_vmu_guest_save import EXPECTED_PAGE, PAGE, SIZE
from verify_native_vmu_handoff_launch import GUEST_SETTLE_SECONDS, WM_CLOSE, WM_KEYDOWN, WM_KEYUP, bounded
from verify_native_vmu_transfer import DATA_NAME, EXEC_NAME


I, P, U = C.c_int, C.c_void_p, C.c_uint32


def widget_messages():
    user = C.WinDLL('user32', use_last_error=True)
    callback = C.WINFUNCTYPE(I, P, P)
    enumerate_windows = bind(user, 'EnumWindows', I, callback, P)
    window_pid = bind(user, 'GetWindowThreadProcessId', U, P, C.POINTER(U))
    window_class = bind(user, 'GetClassNameW', I, P, C.c_wchar_p, I)
    send = bind(user, 'SendMessageTimeoutW', C.c_ssize_t, P, U, C.c_size_t,
                C.c_ssize_t, U, U, C.POINTER(C.c_size_t))
    post = bind(user, 'PostMessageW', I, P, U, C.c_size_t, C.c_ssize_t)

    def find(pid):
        match = None

        @callback
        def collect(handle, _param):
            nonlocal match
            process = U()
            window_pid(handle, C.byref(process))
            name = C.create_unicode_buffer(64)
            if process.value == pid and window_class(handle, name, len(name)) and name.value == 'HostVmuLcdDiagnostic':
                match = handle
                return 0
            return 1

        enumerate_windows(collect, None)
        return match

    def message(handle, event, key):
        result = C.c_size_t()
        assert send(handle, event, key, 0, 2, 1000, C.byref(result)), C.get_last_error()

    return find, message, post


def verify(dll, window, seeder, output):
    output.mkdir()
    fixture = output / 'authored-seed'
    media = output / 'working card café'
    fixture.mkdir()
    subprocess.run([str(seeder), '--seed', str(fixture)], check=True, capture_output=True, timeout=15)
    program = (fixture / 'VMU_A1.VMU').read_bytes()[:1536]
    companion = bytes(range(256)) * 2
    program_path, companion_path = output / 'guest program.bin', output / 'companion data.bin'
    program_path.write_bytes(program)
    companion_path.write_bytes(companion)
    prepare = Path(__file__).with_name('host_vmu_prepare_card.py')
    prepare_command = [sys.executable, '-B', str(prepare), '--dll', str(dll), '--program', str(program_path),
                       '--program-name', EXEC_NAME.decode(), '--companion-name', DATA_NAME.decode()]
    created = subprocess.run([*prepare_command, '--companion', str(companion_path), '--output', str(media)],
                             capture_output=True, text=True, timeout=15)
    assert created.returncode == 0, created.stderr
    prepared = json.loads(created.stdout)
    assert json.loads((media / 'prepare.json').read_bytes()) == prepared
    card = media / 'VMU_A1.VMU'
    assert prepared['card_sha256'] == sha(card)
    assert [row['sha256'] for row in prepared['files']] == [sha(program_path), sha(companion_path)]
    initial = card.read_bytes()
    assert len(initial) == 128 * 1024
    retry = subprocess.run([*prepare_command, '--companion', str(companion_path), '--output', str(media)],
                           capture_output=True, text=True, timeout=15)
    assert retry.returncode == 1 and 'new card directory' in retry.stderr and card.read_bytes() == initial
    overfull_payload = output / 'overfull.bin'
    overfull_payload.write_bytes(bytes(200 * 512))
    overfull = output / 'overfull-card'
    rejected = subprocess.run([*prepare_command, '--companion', str(overfull_payload), '--output', str(overfull)],
                              capture_output=True, text=True, timeout=15)
    assert rejected.returncode == 1 and '(-252)' in rejected.stderr, rejected.stderr
    assert not overfull.exists() and not list(output.glob('.vmu-prepare-*'))
    partial_payload = output / 'partial.bin'
    partial_payload.write_bytes(companion[:-1])
    partial = output / 'partial-card'
    malformed = subprocess.run([*prepare_command, '--companion', str(partial_payload), '--output', str(partial)],
                               capture_output=True, text=True, timeout=15)
    assert malformed.returncode == 1 and 'whole 512-byte blocks' in malformed.stderr
    assert not partial.exists()
    script = Path(__file__).with_name('host_vmu_round_trip.py')
    command = [sys.executable, '-B', str(script), '--dll', str(dll), '--window', str(window),
               '--card-directory', str(media)]
    names = ['--read', EXEC_NAME.decode(), '--read', DATA_NAME.decode()]
    find, message, post = widget_messages()

    def launch(target, *, save):
        notices = Queue()
        handle = None
        with subprocess.Popen([*command, *names, '--output', str(target)], text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
            def read_notice():
                notices.put(process.stderr.readline())

            reader = Thread(target=read_notice, daemon=True)
            reader.start()
            try:
                notice = notices.get(timeout=15)
                pid = re.search(r'VMU widget launched \(PID (\d+)\)', notice)
                assert pid, notice
                handle = bounded(lambda: find(int(pid[1])))
                assert not target.exists()
                message(handle, WM_KEYDOWN, ord('Z'))
                time.sleep(GUEST_SETTLE_SECONDS)
                message(handle, WM_KEYUP, ord('Z'))
                time.sleep(GUEST_SETTLE_SECONDS)
                if save:
                    message(handle, WM_KEYDOWN, 0x77)
                else:
                    assert post(handle, WM_CLOSE, 0, 0)
                stdout, stderr = process.communicate(timeout=15)
                assert process.returncode == 0, stderr
            finally:
                if process.poll() is None:
                    if handle:
                        post(handle, WM_CLOSE, 0, 0)
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
                reader.join(timeout=5)
        report = json.loads(stdout)
        assert json.loads((target / 'return.json').read_bytes()) == report
        expected_guest = program[:PAGE] + EXPECTED_PAGE + program[PAGE + SIZE:] if save else program
        for expected, row in zip((expected_guest, companion), report['files'], strict=True):
            payload = target / row['file']
            assert payload.read_bytes() == expected and sha(payload) == row['sha256']
        assert report['card_changed'] is save
        expected_card = initial[:PAGE] + EXPECTED_PAGE + initial[PAGE + SIZE:] if save else initial
        assert card.read_bytes() == expected_card
        return report

    missing = output / 'missing-file-result'
    bad = subprocess.run([*command, *names, '--read', 'ABSENT', '--output', str(missing)],
                         capture_output=True, text=True, timeout=15)
    assert bad.returncode == 1 and 'ABSENT is missing' in bad.stderr
    assert not missing.exists() and card.read_bytes() == initial
    discard = launch(output / 'after-window-close', save=False)
    returned = output / 'after-f8'
    saved = launch(returned, save=True)
    original_manifest = (returned / 'return.json').read_bytes()
    collision = subprocess.run([*command, *names, '--output', str(returned)],
                               capture_output=True, text=True, timeout=15)
    assert collision.returncode == 1 and 'new output directory' in collision.stderr
    assert (returned / 'return.json').read_bytes() == original_manifest
    assert program_path.read_bytes() == program and companion_path.read_bytes() == companion
    result = dict(card_prepared=prepared, source_files_preserved=True, occupied_card_preserved=True,
                  full_card_failure_left_no_output=True, prepare_sha256=sha(prepare),
                  partial_block_rejected_before_card_creation=True,
                  window_close=discard, widget_f8=saved, missing_file_preserved_card=True,
                  occupied_destination_preserved=True, window_sha256=sha(window), sdk_dll_sha256=sha(dll),
                  launcher_sha256=sha(script), verifier_sha256=sha(Path(__file__)),
                  retail_inputs_used=False, playable_game=False, overall_completion_percent=10)
    evidence = json.dumps(result, indent=2) + '\n'
    (output / 'verification.json').write_text(evidence, encoding='utf-8')
    print(evidence, end='')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('dll', 'window', 'seeder', 'output'):
        parser.add_argument('--' + option, type=Path, required=True)
    args = parser.parse_args()
    verify(*(getattr(args, option).resolve() for option in ('dll', 'window', 'seeder', 'output')))
