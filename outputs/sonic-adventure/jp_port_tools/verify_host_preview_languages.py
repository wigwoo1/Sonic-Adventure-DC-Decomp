"""Verify language selection using authored English/Japanese captions and PCM."""

import argparse
import ctypes as C
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import tkinter as tk
from unittest.mock import patch

from PIL import Image

from build_native_aspect_window import sha
from host_display_panel import DisplayPanel, Settings, SettingsStore, preview_command
from host_subtitles import language_preference_file, read_language_preference, select_subtitle_track
from verify_host_display_panel import capture as capture_panel
from verify_host_preview_voices import write_fixture
from verify_native_audio import fnv


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def verify_panel(build, settings_dll, audio_dll, settings, font, library, expected, output):
    C.WinDLL('user32').SetProcessDPIAware()
    original_settings = sha(settings)
    command = preview_command(settings_dll, settings, build, output / 'catalog',
                              subtitle_library=library, subtitle_font=font, audio_dll=audio_dll)
    command += ['--mute-audio', '--seconds', '1']
    window = tk.Tk()
    window.geometry('+24+24')
    panel = DisplayPanel(window, SettingsStore(settings_dll, settings), command, library)
    language = panel.controls['language']
    launch = subprocess.Popen
    selected = []
    try:
        assert language.get() == 'Japanese (ja)'
        for code in ('en', 'ja'):
            label = panel.LANGUAGE_LABELS[code]
            language.current(language['values'].index(label))
            language.event_generate('<<ComboboxSelected>>')
            window.update()
            if code == 'en':
                capture_panel(window, output / 'language-selection-panel.png')
            with patch('host_display_panel.subprocess.Popen',
                       side_effect=lambda args: launch(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                                       text=True)) as start:
                panel.preview_button.invoke()
                process = panel.preview_process
                assert start.call_count == 1 and process is not None and language.instate(['readonly', '!disabled'])
            try:
                stdout, stderr = process.communicate(timeout=25)
                assert process.returncode == 0, stderr
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
            result = json.loads(stdout)
            assert result['subtitles']['language'] == result['subtitles']['requested_language'] == code
            assert result['audio']['pcm_hash'] == f'{fnv(expected[code]):016x}'
            selected.append(code)
            deadline = time.monotonic() + 3
            while panel.preview_process is not None and time.monotonic() < deadline:
                window.update()
                time.sleep(.025)
            assert panel.preview_process is None and language.instate(['readonly', '!disabled'])
        language.current(language['values'].index(panel.LANGUAGE_LABELS['en']))
        language.event_generate('<<ComboboxSelected>>')
        window.update()
        assert panel.status.get() == 'Preview language saved.'
    finally:
        window.destroy()
    assert sha(settings) == original_settings
    assert read_language_preference(settings) == 'en'
    locale_hash = sha(language_preference_file(settings))
    reopened = tk.Tk()
    try:
        restored = DisplayPanel(reopened, SettingsStore(settings_dll, settings), command, library)
        assert restored.controls['language'].get() == 'English (en)'
    finally:
        reopened.destroy()

    for options, code in (([], 'en'), (['--subtitle-language', 'ja'], 'ja')):
        run = subprocess.run([*command, *options], capture_output=True, text=True, timeout=30)
        assert run.returncode == 0, run.stderr
        reported = json.loads(run.stdout)
        assert reported['subtitles']['language'] == code
        assert reported['audio']['pcm_hash'] == f'{fnv(expected[code]):016x}'
        assert sha(language_preference_file(settings)) == locale_hash
    malformed = language_preference_file(output / 'malformed-settings.bin')
    malformed.write_bytes(b'{torn write')
    assert read_language_preference(output / 'malformed-settings.bin') is None
    assert malformed.read_bytes() == b'{torn write'
    return dict(selected_languages=selected, saved_resolution_unchanged=True,
                language_restored_on_panel_reopen=True, direct_launch_uses_saved_selection=True,
                explicit_override_preserves_saved_selection=True, malformed_preference_preserved=True,
                saved_language_sha256=locale_hash,
                panel_sha256=sha(Path(__file__).with_name('host_display_panel.py')),
                screenshot_sha256=sha(output / 'language-selection-panel.png'))


def verify_live_switch(build, settings_dll, audio_dll, settings, font, output):
    expected = {}
    library = output / 'live-library.json'
    tracks = {}
    for code, text, count, channels in (
            ('en', 'English cue in progress', 96000, 1), ('ja', '日本語を表示中', 112000, 2)):
        folder = output / f'live-{code}'
        folder.mkdir()
        expected[code] = write_fixture(folder / 'cue.wav', count, channels)
        track = folder / 'track.json'
        write_json(track, dict(version=1, language=code, cues=[
            dict(start_tick=0, end_tick=150, text=text, voice='cue.wav')]))
        tracks[code] = track.relative_to(output).as_posix()
    write_json(library, dict(version=1, default_language='en', tracks=tracks))
    command = preview_command(settings_dll, settings, build, output / 'catalog',
                              subtitle_library=library, subtitle_font=font, audio_dll=audio_dll)
    image = output / 'live-switch-ja.png'
    command += ['--mute-audio', '--seconds', '2', '--capture', str(image)]
    window = tk.Tk()
    panel = DisplayPanel(window, SettingsStore(settings_dll, settings), command, library)
    language = panel.controls['language']
    stdout, stderr = output / 'live-switch.json', output / 'live-switch.log'
    process = None
    launch = subprocess.Popen
    try:
        assert language.get() == 'English (en)'
        with stdout.open('wb') as reports, stderr.open('wb') as notices:
            with patch('host_display_panel.subprocess.Popen',
                       side_effect=lambda args: launch(args, stdout=reports, stderr=notices)) as starter:
                panel.preview_button.invoke()
                process = panel.preview_process
                deadline = time.monotonic() + 15
                while 'Preview is watching for language changes.' not in stderr.read_text(encoding='utf-8'):
                    assert process.poll() is None and time.monotonic() < deadline
                    window.update()
                    time.sleep(.02)
                assert language.instate(['readonly', '!disabled'])
                language.current(language['values'].index('Japanese (ja)'))
                language.event_generate('<<ComboboxSelected>>')
                window.update()
                assert starter.call_count == 1 and panel.preview_process is process
                assert process.wait(timeout=25) == 0, stderr.read_text(encoding='utf-8')
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait(timeout=5)
        window.destroy()
    result = json.loads(stdout.read_bytes())
    subtitles = result['subtitles']
    change, = subtitles['language_changes']
    assert change['language'] == subtitles['language'] == 'ja'
    assert subtitles['active_bounds'] == [0, 150]
    audio = result['audio']
    initial, switched = audio['voice_cues']
    assert audio['worker_closed'] and audio['muted'] and audio['queued_frames'] == 0
    assert initial['frames'] == 96000 and 0 < audio['discarded_frames'] < initial['frames']
    assert switched['submitted_tick'] == change['tick'] > 0
    assert switched['skipped_frames'] == change['tick'] * 800
    played = expected['en'][:8 * (initial['frames'] - audio['discarded_frames'])]
    played += expected['ja'][8 * switched['skipped_frames']:]
    assert audio['consumed_frames'] == len(played) // 8
    assert audio['submitted_frames'] - audio['discarded_frames'] == audio['consumed_frames']
    assert audio['pcm_hash'] == f'{fnv(played):016x}'
    return dict(same_process=True, switch_tick=change['tick'], discarded_frames=audio['discarded_frames'],
                audio_hash=audio['pcm_hash'], selected_language=subtitles['language'],
                screenshot_sha256=sha(image), exact_combined_muted_PCM_verified=True)


def verify(build, settings_dll, audio_dll, output, panel=False):
    output.mkdir()
    library = output / 'local-language-library.json'
    english = output / 'en'
    japanese = output / 'ja'
    expected = {}
    inputs = [library]
    for code, folder, text, length in (
            ('en', english, 'The English test is ready.', 4800),
            ('ja', japanese, '表示テストの準備完了', 8000)):
        folder.mkdir()
        voice = folder / 'cue.wav'
        track = folder / 'track.json'
        expected[code] = write_fixture(voice, length, 1)
        write_json(track, dict(version=1, language=code, cues=[
            dict(start_tick=0, end_tick=90, text=text, voice=voice.name)]))
        inputs.extend((voice, track))
    packet = dict(version=1, default_language='ja', tracks={
        'en': 'en/track.json', 'ja': 'ja/track.json'})
    write_json(library, packet)
    original = {path: sha(path) for path in inputs}
    invalid = output / 'invalid-library.json'
    for bad_map, expected_message in (
            (dict(en='../outside.json', ja='ja/track.json'), 'inside the library folder'),
            (dict(en='ja/track.json', ja='ja/track.json'), 'points to a track for ja'),
            (dict(en='en/track.json', EN='en/track.json', ja='ja/track.json'), 'repeated subtitle track')):
        write_json(invalid, dict(packet, tracks=bad_map))
        try:
            select_subtitle_track(invalid, 'en')
        except ValueError as error:
            assert expected_message in str(error), str(error)
        else:
            raise AssertionError('Preview accepted an invalid subtitle library')

    settings = output / 'settings.bin'
    assert SettingsStore(settings_dll, settings).save(Settings(320, 320, 100, 120, 0, 0, 0, 0)) == 0
    font = Path(os.environ['SystemRoot']) / 'Fonts' / 'YuGothM.ttc'
    script = Path(__file__).with_name('host_display_preview.py')
    command = [sys.executable, '-B', str(script), '--build', str(build), '--settings-dll', str(settings_dll),
               '--settings', str(settings), '--catalog', str(output / 'catalog'), '--motion',
               '--subtitle-library', str(library), '--subtitle-font', str(font), '--audio-dll', str(audio_dll),
               '--mute-audio', '--seconds', '1']
    captions = {}
    runs = []
    for requested, selected in (('en', 'en'), ('en-US', 'en'), ('ja', 'ja'), ('de', 'ja'), (None, 'ja')):
        capture = output / f'caption-{requested or "default"}.png'
        args = command if requested is None else [*command, '--subtitle-language', requested]
        run = subprocess.run([*args, '--capture', str(capture)], capture_output=True, text=True, timeout=30)
        assert run.returncode == 0, run.stderr
        result = json.loads(run.stdout)
        assert result['subtitles'] == dict(language=selected, active_bounds=[0, 90], requested_language=requested)
        audio, frames = result['audio'], len(expected[selected]) // 8
        assert audio['submitted_frames'] == audio['consumed_frames'] == frames
        assert audio['dropped_voice_cues'] == audio['queued_frames'] == 0
        assert audio['pcm_hash'] == f'{fnv(expected[selected]):016x}'
        assert audio['muted'] and audio['worker_closed']
        assert result['texture_bindings'] == result['sampler_bindings'] == 0
        with Image.open(capture) as image:
            panel = image.crop((10, 262, 310, 314))
            colors = dict((color, count) for count, color in panel.getcolors(4))
            assert colors[(255, 255, 255, 255)] > 100
            pixels = panel.tobytes()
        assert captions.setdefault(selected, pixels) == pixels
        runs.append(dict(requested=requested, selected=selected, muted_pcm_frames=frames,
                         pcm_hash=audio['pcm_hash'], screenshot_sha256=sha(capture)))
    assert captions['en'] != captions['ja']
    assert all(sha(path) == value for path, value in original.items())
    result = dict(overall_completion_percent=10, playable=False, retail_assets_used=False,
                  speaker_output_verified=False, retail_language_binding_verified=False,
                  input_tracks_unchanged=True, malformed_library_cases_rejected=3, routes=runs,
                  library_sha256=sha(library), launcher_sha256=sha(script),
                  subtitle_loader_sha256=sha(script.with_name('host_subtitles.py')),
                  verifier_sha256=sha(Path(__file__)))
    if panel:
        result['settings_panel'] = verify_panel(build, settings_dll, audio_dll, settings, font, library,
                                                expected, output)
        result['live_panel_switch'] = verify_live_switch(build, settings_dll, audio_dll, settings, font, output)
    (output / 'verification.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print('Verified five language requests, matching caption pixels and exact muted WASAPI payloads.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('build', 'settings-dll', 'audio-dll', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--panel', action='store_true', help='also select captions and voices through the settings panel')
    args = parser.parse_args()
    verify(args.build.resolve(), args.settings_dll.resolve(), args.audio_dll.resolve(), args.output.resolve(),
           args.panel)
