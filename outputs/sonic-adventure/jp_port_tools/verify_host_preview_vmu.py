"""Verify that a Windows preview owns and polls a real VMU widget handoff."""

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
from host_preview_input_map import BUTTONS, PAD_START
from host_windows_input import Sample, Source
from verify_host_vmu_guest_save import EXPECTED_PAGE, PAGE, SIZE
from verify_host_vmu_round_trip import widget_messages
from verify_native_vmu_handoff_launch import WM_CLOSE, WM_KEYDOWN, WM_KEYUP, bounded


def run_worker(build, settings_dll, input_dll, output, *, repeat_visits=False, remap_vmu=False):
    polls = 0
    second_visit = False
    start_button = BUTTONS['dpad_up'] if remap_vmu else PAD_START

    @Source
    def pad(_context, samples):
        nonlocal polls, second_visit
        polls += 1
        start = start_button if 4 <= polls <= 8 or polls == 14 else 0
        if repeat_visits and not second_visit and polls > 60 and (output / 'returned/return.json').is_file():
            start = start_button
            second_visit = True
        samples[0] = Sample(1, start, 127, 0, 0, 0, 0, 0)
        return 1

    report = run_preview(build, settings_dll, output / 'settings.bin', output / 'catalog',
                         motion=True, input_dll=input_dll, input_source=pad, seconds=3 if repeat_visits else 2,
                         vmu_config=output / 'vmu.json',
                         input_map=output / 'input-map.json' if remap_vmu else None)
    assert polls == report['simulation_steps'] == report['input']['polls']
    print(json.dumps(report))


def verify(build, settings_dll, input_dll, dll, window, seeder, output, *,
           return_after_preview=False, repeat_visits=False, remap_vmu=False, restart_preview=False):
    output.mkdir()
    fixture = output / 'authored-seed'
    fixture.mkdir()
    subprocess.run([str(seeder), '--seed', str(fixture)], check=True, capture_output=True, timeout=15)
    program = (fixture / 'VMU_A1.VMU').read_bytes()[:1536]
    companion = bytes(range(256)) * 2
    program_path, companion_path = output / 'program.bin', output / 'companion.bin'
    program_path.write_bytes(program)
    companion_path.write_bytes(companion)
    prepare = Path(__file__).with_name('host_vmu_prepare_card.py')
    card_dir = output / 'card'
    card = card_dir / 'VMU_A1.VMU'
    subprocess.run([sys.executable, '-B', str(prepare), '--dll', str(dll), '--program', str(program_path),
                    '--program-name', 'SAVE-LAMP', '--companion', str(companion_path),
                    '--companion-name', 'COMPANION', '--output', str(card_dir)],
                   check=True, capture_output=True, timeout=15)
    initial = card.read_bytes()
    assert SettingsStore(settings_dll, output / 'settings.bin').save(Settings(320, 320, 100, 120, 0, 0, 0, 0)) == 0
    returned = output / 'returned'
    next_return = output / 'returned-003'
    occupied = output / 'returned-002'
    sentinel = b'previous export directory\n'
    if repeat_visits:
        occupied.mkdir()
        (occupied / 'keep.txt').write_bytes(sentinel)
    (output / 'vmu.json').write_text(json.dumps(dict(
        dll=str(dll), window=str(window), card_directory='card',
        read=['SAVE-LAMP', 'COMPANION'], output='returned')), encoding='utf-8')
    command = [sys.executable, '-B', str(Path(__file__).resolve()), '--worker',
               '--build', str(build), '--settings-dll', str(settings_dll), '--input-dll', str(input_dll),
               '--output', str(output)]
    if repeat_visits:
        command.append('--repeat-visits')
    if remap_vmu:
        (output / 'input-map.json').write_text('{"version": 1, "bindings": {"vmu": "dpad_up"}}\n', encoding='utf-8')
        command.append('--remap-vmu')
    find, message, post = widget_messages()
    notices = Queue()
    handle = None
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
        reader = Thread(target=lambda: notices.put(process.stderr.readline()), daemon=True)
        reader.start()
        try:
            notice = notices.get(timeout=15)
            pid = re.search(r'VMU widget launched \(PID (\d+)\)', notice)
            assert pid, notice
            handle = bounded(lambda: find(int(pid[1])))
            assert not returned.exists() and card.read_bytes() == initial
            message(handle, WM_KEYDOWN, ord('Z'))
            time.sleep(0.25)
            message(handle, WM_KEYUP, ord('Z'))
            time.sleep(0.05)
            assert not returned.exists()
            if return_after_preview:
                reader.join(timeout=5)
                reader = Thread(target=lambda: notices.put(process.stderr.readline()), daemon=True)
                reader.start()
                notice = notices.get(timeout=15)
                assert notice.startswith('Waiting for the VMU widget'), notice
                assert process.poll() is None and not returned.exists()
            message(handle, WM_KEYDOWN, 0x77)
            original_return = None
            if repeat_visits:
                reader.join(timeout=5)
                reader = Thread(target=lambda: notices.put(process.stderr.readline()), daemon=True)
                reader.start()
                notice = notices.get(timeout=15)
                second_pid = re.search(r'VMU widget launched \(PID (\d+)\)', notice)
                assert second_pid and second_pid[1] != pid[1], notice
                handle = bounded(lambda: find(int(second_pid[1])))
                original_return = (returned / 'return.json').read_bytes()
                assert not next_return.exists()
                assert card.read_bytes() == initial[:PAGE] + EXPECTED_PAGE + initial[PAGE + SIZE:]
                assert post(handle, WM_CLOSE, 0, 0)
            stdout, stderr = process.communicate(timeout=20)
            assert process.returncode == 0, stderr
            assert not stderr.count('VMU widget launched')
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
    preview = json.loads(stdout)
    assert preview['presents'] > 0 and preview['simulation_steps'] >= 120
    minimum_active_steps = 100 if return_after_preview else 12
    assert preview['vmu']['simulation_steps_during_handoff'] >= minimum_active_steps
    visits = preview['vmu']['visits']
    assert len(visits) == (2 if repeat_visits else 1)
    result = visits[0]['report']
    assert visits[0]['output'] == returned.name
    assert result['card_changed'] and result == json.loads((returned / 'return.json').read_bytes())
    assert card.read_bytes() == initial[:PAGE] + EXPECTED_PAGE + initial[PAGE + SIZE:]
    saved = program[:PAGE] + EXPECTED_PAGE + program[PAGE + SIZE:]
    for row, expected in zip(result['files'], (saved, companion), strict=True):
        assert (returned / row['file']).read_bytes() == expected
    if repeat_visits:
        assert (returned / 'return.json').read_bytes() == original_return
        assert (occupied / 'keep.txt').read_bytes() == sentinel
        second = json.loads((next_return / 'return.json').read_bytes())
        assert visits[1] == dict(output=next_return.name, report=second)
        assert not second['card_changed'] and second['initial_card_sha256'] == result['returned_card_sha256']
        for row, expected in zip(second['files'], (saved, companion), strict=True):
            assert (next_return / row['file']).read_bytes() == expected
    assert preview['all_native_frames_released']
    proof = dict(preview=preview, renderer_manifest_sha256=sha(build / 'build_verification.json'),
                 window_sha256=sha(window), sdk_dll_sha256=sha(dll), input_dll_sha256=sha(input_dll),
                 verifier_sha256=sha(Path(__file__)), retail_inputs_used=False,
                 returned_after_preview_closed=return_after_preview, repeat_visits_verified=repeat_visits,
                 playable=False, overall_completion_percent=10)
    if remap_vmu:
        proof.update(remapped_vmu_button='dpad_up', input_map_sha256=sha(output / 'input-map.json'))
    if restart_preview:
        before = {path: sha(path) for folder in (returned, occupied, next_return) for path in folder.iterdir()}
        card_before = sha(card)
        restart = [arg for arg in command if arg != '--repeat-visits']
        with subprocess.Popen(restart, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
            messages = Queue()
            reader = Thread(target=lambda: messages.put(process.stderr.readline()), daemon=True)
            reader.start()
            handle = None
            try:
                notice = messages.get(timeout=15)
                pid = re.search(r'VMU widget launched \(PID (\d+)\)', notice)
                assert pid, notice
                handle = bounded(lambda: find(int(pid[1])))
                # Let the worker's second Start edge pass while this widget owns the card.
                time.sleep(0.35)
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
        restarted = json.loads(stdout)
        third, = restarted['vmu']['visits']
        last_return = output / 'returned-004'
        assert third['output'] == last_return.name
        assert third['report'] == json.loads((last_return / 'return.json').read_bytes())
        for row, expected in zip(third['report']['files'], (saved, companion), strict=True):
            assert (last_return / row['file']).read_bytes() == expected
        assert all(sha(path) == expected for path, expected in before.items())
        assert sha(card) == card_before
        proof['restarted_preview'] = restarted
        proof['prior_return_files_preserved'] = len(before)
    evidence = json.dumps(proof, indent=2) + '\n'
    (output / 'verification.json').write_text(evidence, encoding='utf-8')
    print(evidence, end='')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('build', 'settings-dll', 'input-dll', 'output'):
        parser.add_argument('--' + option, type=Path, required=True)
    for option in ('dll', 'window', 'seeder'):
        parser.add_argument('--' + option, type=Path)
    parser.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--remap-vmu', action='store_true', help='open the widget from the mapped D-pad Up action')
    scenario = parser.add_mutually_exclusive_group()
    scenario.add_argument('--return-after-preview', action='store_true',
                          help='return the VMU after the preview window has closed')
    scenario.add_argument('--repeat-visits', action='store_true', help='transfer the same card twice in one preview')
    parser.add_argument('--restart-preview', action='store_true', help='verify another return after restarting')
    args = parser.parse_args()
    common = args.build.resolve(), args.settings_dll.resolve(), args.input_dll.resolve()
    if args.worker:
        run_worker(*common, args.output.resolve(), repeat_visits=args.repeat_visits, remap_vmu=args.remap_vmu)
    else:
        if not all((args.dll, args.window, args.seeder)):
            parser.error('--dll, --window and --seeder are required')
        if args.restart_preview and not args.repeat_visits:
            parser.error('--restart-preview requires --repeat-visits')
        verify(*common, args.dll.resolve(), args.window.resolve(), args.seeder.resolve(), args.output.resolve(),
               return_after_preview=args.return_after_preview, repeat_visits=args.repeat_visits,
               remap_vmu=args.remap_vmu, restart_preview=args.restart_preview)
