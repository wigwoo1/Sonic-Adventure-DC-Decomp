"""Verify a local Unicode caption track through the native Windows preview."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

from PIL import Image

from build_native_aspect_window import sha
from host_display_panel import Settings, SettingsStore
from host_subtitles import SubtitleTrack


def verify(build, settings_dll, output):
    output.mkdir()
    script = Path(__file__).with_name('host_display_preview.py')
    settings = output / 'settings.bin'
    store = SettingsStore(settings_dll, settings)
    track_path = output / 'captions.json'
    authored = dict(version=1, language='en', cues=[
        dict(start_tick=0, end_tick=20, text='Preparing the preview'),
        dict(start_tick=40, end_tick=90, text='Café du matin\nThe test scene is ready.'),
        dict(start_tick=150, end_tick=180, text='The preview is closing.'),
    ])
    track_path.write_text(json.dumps(authored, ensure_ascii=False), encoding='utf-8-sig')
    source_hash = sha(track_path)
    track = SubtitleTrack(track_path)
    assert track.cue_at(39) is None and track.cue_at(40).text.startswith('Café')
    assert track.cue_at(89) == track.cue_at(40) and track.cue_at(90) is None
    invalid_path = output / 'overlap.json'
    invalid_path.write_text(json.dumps(dict(authored, cues=[
        dict(start_tick=0, end_tick=10, text='First'),
        dict(start_tick=9, end_tick=12, text='Second'),
    ])), encoding='utf-8')
    try:
        SubtitleTrack(invalid_path)
    except ValueError as error:
        assert 'overlapping tick bounds' in str(error)
    else:
        raise AssertionError('The local caption track accepted overlapping cues')

    command = [sys.executable, '-B', str(script), '--build', str(build), '--settings-dll', str(settings_dll),
               '--settings', str(settings), '--catalog', str(output / 'catalog'),
               '--motion', '--subtitle-track', str(track_path)]
    foreground = (255, 255, 255, 255)
    backing = (24, 33, 45, 255)
    samples = []
    for fps, duration in ((60, 1), (120, 1), (240, 1), (120, 2)):
        assert store.save(Settings(320, 320, 100, fps, 0, 0, 0, 0)) == 0
        capture = output / f'caption-{fps}-{duration}s.png'
        run = subprocess.run([*command, '--seconds', str(duration), '--capture', str(capture)],
                             capture_output=True, text=True, timeout=30)
        assert run.returncode == 0, run.stderr
        report = json.loads(run.stdout)
        tick = report['capture_simulation_step']
        assert tick == report['simulation_steps'] and tick == report['elapsed_ns'] * 60 // 1_000_000_000
        assert report['presentation_intervals'] == report['elapsed_ns'] * fps // 1_000_000_000
        assert report['uploaded_texels'] == report['texture_bindings'] == report['sampler_bindings'] == 0
        assert report['all_native_frames_released']
        with Image.open(capture) as image:
            assert image.mode == 'RGBA' and image.size == (320, 320)
            background = image.getpixel((0, 0))
            panel = image.crop((10, 262, 310, 314))
            histogram = {pixel: count for count, pixel in panel.getcolors(4)}
        if duration == 1:
            assert report['subtitles'] == dict(language='en', active_bounds=[40, 90])
            assert histogram.keys() == {foreground, backing} and histogram[foreground] > 100, histogram
        else:
            assert report['subtitles'] == dict(language='en', active_bounds=None)
            assert histogram == {background: 300 * 52}
        assert sha(track_path) == source_hash
        report.update(capture_sha256=sha(capture), caption_pixels=histogram.get(foreground, 0))
        samples.append(report)
    assert len({row['caption_pixels'] for row in samples[:3]}) == 1
    result = dict(samples=samples, cue_boundaries_verified=True, overlapping_cue_rejected=True,
                  local_track_preserved=True, original_authored_caption_text=True,
                  launcher_sha256=sha(script), verifier_sha256=sha(Path(__file__)), track_sha256=source_hash,
                  renderer_manifest_sha256=sha(build / 'build_verification.json'),
                  retail_assets_used=False, playable=False, overall_completion_percent=10)
    evidence = json.dumps(result, indent=2) + '\n'
    (output / 'verification.json').write_text(evidence, encoding='utf-8')
    print(evidence, end='')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('build', 'settings-dll', 'output'):
        parser.add_argument('--' + option, type=Path, required=True)
    args = parser.parse_args()
    verify(args.build.resolve(), args.settings_dll.resolve(), args.output.resolve())
