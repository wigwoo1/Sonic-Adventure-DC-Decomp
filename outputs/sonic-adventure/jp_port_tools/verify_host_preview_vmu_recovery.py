"""Recover a real widget handoff after a busy card and an occupied return folder."""

import argparse
import json
from pathlib import Path
from queue import Queue
import re
import subprocess
import sys
from threading import Thread
import time

from build_native_aspect_window import sha
from host_display_panel import Settings, SettingsStore
from host_display_preview import run_preview
from host_preview_input_map import PAD_START
from host_vmu_prepare_card import prepare_card
from host_vmu_round_trip import HandoffLock
from host_windows_input import Sample, Source
from verify_host_vmu_guest_save import EXPECTED_PAGE, PAGE, SIZE
from verify_host_vmu_round_trip import widget_messages
from verify_native_vmu_handoff_launch import WM_CLOSE, WM_KEYDOWN, WM_KEYUP, bounded


def worker(args):
    output = args.output
    attempts = iter(('begin', 'released', 'retry'))
    next_attempt = next(attempts)
    released_tick = True

    @Source
    def pad(_context, samples):
        nonlocal next_attempt, released_tick
        start = released_tick and next_attempt is not None and (output / next_attempt).exists()
        if start:
            next_attempt = next(attempts, None)
        released_tick = not start
        samples[0] = Sample(1, PAD_START if start else 0, 0, 0, 0, 0, 0, 0)
        return 1

    report = run_preview(args.build, args.settings_dll, output / 'settings.bin', output / 'catalog',
                         motion=True, input_dll=args.input_dll, input_source=pad, seconds=8,
                         vmu_config=output / 'vmu.json')
    print(json.dumps(report))


def verify(args):
    output = args.output
    output.mkdir()
    fixture = output / 'seed'
    fixture.mkdir()
    subprocess.run([str(args.seeder), '--seed', str(fixture)], check=True, capture_output=True, timeout=15)
    program = (fixture / 'VMU_A1.VMU').read_bytes()[:1536]
    companion = bytes(range(256)) * 2
    program_file, companion_file = output / 'program.bin', output / 'companion.bin'
    program_file.write_bytes(program)
    companion_file.write_bytes(companion)
    card_dir, returned = output / 'card', output / 'returned'
    prepare_card(args.dll, program_file, 'SAVE-LAMP', companion_file, 'COMPANION', card_dir)
    card = card_dir / 'VMU_A1.VMU'
    initial = card.read_bytes()
    assert SettingsStore(args.settings_dll, output / 'settings.bin').save(
        Settings(320, 320, 100, 120, 0, 0, 0, 0)) == 0
    (output / 'vmu.json').write_text(json.dumps(dict(
        dll=str(args.dll), window=str(args.window), card_directory='card',
        read=['SAVE-LAMP', 'COMPANION'], output='returned')), encoding='utf-8')
    command = [sys.executable, '-B', str(Path(__file__).resolve()), '--worker']
    for name in ('build', 'settings_dll', 'input_dll', 'output'):
        command.extend(['--' + name.replace('_', '-'), str(getattr(args, name))])
    find, message, post = widget_messages()
    notices = Queue()
    handle = None
    lock = HandoffLock(card_dir)
    (output / 'begin').touch()
    occupied = returned
    successful = output / 'returned-002'
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as child:
        def read_notices():
            for line in child.stderr:
                notices.put(line.strip())

        reader = Thread(target=read_notices, daemon=True)
        reader.start()

        def widget():
            launch = notices.get(timeout=10)
            match = re.search(r'VMU widget launched \(PID (\d+)\)', launch)
            assert match, launch
            return bounded(lambda: find(int(match[1])))

        try:
            busy = notices.get(timeout=10)
            assert 'VMU start failed.' in busy and 'already in use' in busy, busy
            assert child.poll() is None and card.read_bytes() == initial
            lock.close()
            lock = None
            (output / 'released').touch()
            handle = widget()
            returned.mkdir()
            sentinel = b'Keep this existing return data.\n'
            (returned / 'keep.txt').write_bytes(sentinel)
            message(handle, WM_KEYDOWN, ord('Z'))
            time.sleep(0.25)
            message(handle, WM_KEYUP, ord('Z'))
            message(handle, WM_KEYDOWN, 0x77)
            error = notices.get(timeout=10)
            assert error.startswith('VMU return failed.'), error
            assert child.poll() is None and (returned / 'keep.txt').read_bytes() == sentinel
            assert not (returned / 'return.json').exists()
            assert card.read_bytes() == initial[:PAGE] + EXPECTED_PAGE + initial[PAGE + SIZE:]
            (output / 'retry').touch()
            handle = widget()
            assert post(handle, WM_CLOSE, 0, 0)
            assert child.wait(timeout=12) == 0, list(notices.queue)
            stdout = child.stdout.read()
        finally:
            if lock is not None:
                lock.close()
            if child.poll() is None:
                if handle is not None:
                    post(handle, WM_CLOSE, 0, 0)
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)
            reader.join(timeout=2)

    preview = json.loads(stdout)
    report = preview['vmu']
    assert [row['stage'] for row in report['errors']] == ['start', 'return']
    assert preview['simulation_steps'] >= 480 and preview['input']['polls'] == preview['simulation_steps']
    assert preview['presents'] > 0 and preview['all_native_frames_released']
    visit, = report['visits']
    exported = json.loads((successful / 'return.json').read_bytes())
    assert visit['output'] == successful.name and visit['report'] == exported and report['returned'] == exported
    assert (occupied / 'keep.txt').read_bytes() == sentinel
    saved = program[:PAGE] + EXPECTED_PAGE + program[PAGE + SIZE:]
    for row, expected in zip(exported['files'], (saved, companion), strict=True):
        assert (successful / row['file']).read_bytes() == expected
    sources = Path(__file__).parent
    proof = dict(overall_completion_percent=10, playable=False, retail_assets_used=False, preview=preview,
                 saved_page_preserved_after_error=True, occupied_return_preserved=True,
                 widget_sha256=sha(args.window), sdk_sha256=sha(args.dll),
                 source_sha256={name: sha(sources / name) for name in (
                     'host_display_preview.py', 'host_vmu_round_trip.py', Path(__file__).name)})
    (output / 'verification.json').write_text(json.dumps(proof, indent=2) + '\n', encoding='utf-8')
    print('The preview recovered from both handoff failures and exported the saved files.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('build', 'settings-dll', 'input-dll', 'output'):
        parser.add_argument('--' + name, type=lambda value: Path(value).resolve(), required=True)
    for name in ('window', 'dll', 'seeder'):
        parser.add_argument('--' + name, type=lambda value: Path(value).resolve())
    parser.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        worker(args)
    else:
        if not all((args.window, args.dll, args.seeder)):
            parser.error('--window, --dll and --seeder are required')
        verify(args)
