"""Measure accepted Presents and fixed simulation ticks at 1080p and 8K."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

from PIL import Image

from build_native_aspect_window import sha
from host_display_panel import Settings, SettingsStore


def benchmark(build, settings_dll, output, seconds, present_mode='waitable'):
    output.mkdir()
    script = Path(__file__).with_name('host_display_preview.py')
    settings = output / 'settings.bin'
    store = SettingsStore(settings_dll, settings)
    command = [sys.executable, '-B', str(script), '--build', str(build), '--settings-dll', str(settings_dll),
               '--settings', str(settings), '--catalog', str(output / 'catalog'),
               '--motion', '--seconds', str(seconds), '--present-mode', present_mode]
    samples = []
    # Alternate settings by FPS so each target samples the same workload set.
    for fps in (60, 120, 240):
        for width, height, percent in ((1920, 1080, 100), (7680, 4320, 100), (7680, 4320, 25)):
            assert store.save(Settings(width, height, percent, fps, 16, 9, 0, 0)) == 0
            settings_sha = sha(settings)
            capture = output / '8k-25percent-240target.png' if (width, percent, fps) == (7680, 25, 240) else None
            args = command if capture is None else [*command, '--capture', str(capture)]
            run = subprocess.run(args, capture_output=True, text=True, timeout=seconds + 60)
            assert run.returncode == 0, run.stderr
            sample = json.loads(run.stdout)
            elapsed = sample['elapsed_ns']
            assert sample['present_mode'] == present_mode
            assert elapsed >= seconds * 1_000_000_000
            assert sample['simulation_steps'] == elapsed * 60 // 1_000_000_000
            assert sample['presentation_intervals'] == elapsed * fps // 1_000_000_000
            assert 0 < sample['presents'] <= sample['presentation_intervals']
            assert sample['settings']['output'] == [width, height] and sample['settings']['fps'] == fps
            assert sample['content'] == [0, 0, width, height]
            assert sample['render_size'] == [width * percent // 100, height * percent // 100]
            assert all(sample[key] == 0 for key in ('texture_bindings', 'sampler_bindings', 'uploaded_texels'))
            assert sample['all_native_frames_released'] and sha(settings) == settings_sha
            if capture is not None:
                with Image.open(capture) as image:
                    assert image.size == (width, height)
                    # Sample the scene center and a corner to check framing.
                    assert image.getpixel((width // 2, height // 2)) != image.getpixel((0, 0))
                assert sample['capture_simulation_step'] == sample['simulation_steps']
                sample['screenshot_sha256'] = sha(capture)
            sample['render_percent'] = percent
            sample['accepted_presents_per_second'] = round(sample['presents'] * 1_000_000_000 / elapsed, 2)
            samples.append(sample)
            print(f'{width}x{height}, {percent}% render, {fps} target: '
                  f'{sample["accepted_presents_per_second"]} accepted Presents/s', flush=True)
    report = dict(overall_completion_percent=10, playable=False, retail_assets_used=False,
                  hardware_scanout_verified=False, retail_gameplay_performance_verified=False,
                  duration_requested_seconds=seconds, launcher_sha256=sha(script),
                  renderer_manifest_sha256=sha(build / 'build_verification.json'),
                  settings_library_sha256=sha(settings_dll), verifier_sha256=sha(Path(__file__)), samples=samples)
    (output / 'verification.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('build', 'settings-dll', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--seconds', type=int, default=4)
    parser.add_argument('--present-mode', choices=('waitable', 'buffered'), default='waitable')
    args = parser.parse_args()
    if args.seconds < 1:
        parser.error('--seconds must be at least 1')
    benchmark(args.build.resolve(), args.settings_dll.resolve(), args.output.resolve(), args.seconds, args.present_mode)
