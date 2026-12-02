"""Exercise the Windows preview's public command in separate processes."""

import argparse
import json
import math
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
from threading import Thread

from PIL import Image, ImageChops

from build_native_aspect_window import sha
from hd_texture_catalog import TextureCatalog
from host_display_panel import Settings, SettingsStore
from supir_texture_bridge import read_job


def verify_live_reload(command, store, settings, catalog, identity, width, height, output):
    screenshot = output / 'live-reload.png'
    assert store.save(Settings(320, 240, 50, 60, 16, 9, 75, 1)) == 0
    # Pass the same launch arguments with a longer Present limit.
    args = command[:-1] + ['300', '--watch', '--capture', str(screenshot)]
    notices = Queue()

    def wait_for(text):
        try:
            notice = notices.get(timeout=15)
        except Empty as error:
            raise AssertionError(f'Preview timed out waiting for {text}') from error
        assert notice.startswith(text), notice

    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
        def read_notices():
            for line in process.stderr:
                notices.put(line.rstrip())
            notices.put('Preview exited')

        reader = Thread(target=read_notices, daemon=True)
        reader.start()
        try:
            wait_for('Preview is watching')
            settings.write_bytes(b'invalid settings during preview')
            rejected_hash = sha(settings)
            wait_for('Display settings reload deferred.')
            assert process.poll() is None and sha(settings) == rejected_hash

            orange = (241, 119, 35, 255)
            catalog.install(identity, width, height, bytes(orange) * width * height)
            assert store.save(Settings(321, 180, 75, 120, 4, 3, 50, 1)) == 0
            expected_hash = sha(settings)
            wait_for('Display settings and HD catalog reloaded.')
            assert process.wait(timeout=15) == 0
            report = json.loads(process.stdout.read())
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
            reader.join(timeout=5)

    assert report['settings_reloads'] == 1 and report['presents'] == 300
    assert report['settings'] == dict(output=[321, 180], fps=120, texture_percent=50, hd_enabled=True)
    assert report['content'] == [40, 0, 240, 180] and report['render_size'] == [180, 135]
    assert report['hd_uploads'] == 2 and report['uploaded_texels'] == 275
    assert not report['fallbacks'] and sha(settings) == expected_hash
    with Image.open(screenshot) as image:
        assert image.size == (321, 180)
        colors = {color for _, color in image.convert('RGBA').getcolors(image.width * image.height)}
    assert colors == {orange, (0, 0, 0, 255)}
    return dict(report, malformed_save_preserved=True, screenshot_sha256=sha(screenshot))


def verify_8k_output(command, store, settings, catalog_path, output):
    results = {}
    catalog_hash = sha(catalog_path)
    width, height = 7680, 4320
    black = (0, 0, 0, 255)
    purple = (146, 99, 219, 255)
    green = (0, 255, 0, 255)
    cases = (
        ('8k-native-hd', Settings(width, height, 100, 60, 16, 9, 100, 1),
         [0, 0, width, height], [width, height], {purple: width * height}),
        ('8k-scaled-off', Settings(width, height, 25, 240, 4, 3, 0, 1),
         [960, 0, 5760, height], [1440, 1080], {green: 5760 * height, black: 1920 * height}),
    )
    for name, values, content, render_size, expected_pixels in cases:
        assert store.save(values) == 0
        settings_hash = sha(settings)
        screenshot = output / (name + '.png')
        run = subprocess.run([*command, '--capture', str(screenshot)],
                             capture_output=True, text=True, timeout=60)
        assert run.returncode == 0, run.stderr
        report = json.loads(run.stdout)
        assert report['presents'] == 3 and report['settings']['output'] == [width, height]
        assert report['settings']['fps'] == values.fps and report['content'] == content
        assert report['render_size'] == render_size and not report['fallbacks']
        if values.texture_percent:
            assert report['hd_uploads'] == report['texture_bindings'] == report['sampler_bindings'] == 1
            assert report['uploaded_texels'] == 341
        else:
            assert not any(report[key] for key in ('hd_uploads', 'uploaded_texels',
                                                   'texture_bindings', 'sampler_bindings'))
        with Image.open(screenshot) as image:
            assert image.mode == 'RGBA' and image.size == (width, height)
            colors = image.getcolors(len(expected_pixels))
            assert colors and {color: count for count, color in colors} == expected_pixels
            left, top, span, _ = content
            scene = purple if values.texture_percent else green
            assert image.getpixel((left, top)) == image.getpixel((left + span - 1, height - 1)) == scene
            if left:
                assert image.getpixel((left - 1, top)) == image.getpixel((left + span, top)) == black
        assert sha(settings) == settings_hash
        report.update(pixels_checked=width * height, screenshot_sha256=sha(screenshot))
        results[name] = report
    assert sha(catalog_path) == catalog_hash
    return results


def verify_fixed_step_motion(command, store, settings, output, interpolate=False):
    results = []
    mode = 'interpolated' if interpolate else 'motion'
    extra = ('--interpolate-motion', '--present-mode', 'buffered') if interpolate else ()
    for fps in (60, 120, 240):
        assert store.save(Settings(320, 320, 100, fps, 0, 0, 0, 0)) == 0
        settings_hash = sha(settings)
        screenshot = output / f'{mode}-{fps}.png'
        run = subprocess.run([*command[:-2], '--motion', *extra, '--seconds', '1', '--capture', str(screenshot)],
                             capture_output=True, text=True, timeout=30)
        assert run.returncode == 0, run.stderr
        report = json.loads(run.stdout)
        elapsed, ticks = report['elapsed_ns'], report['simulation_steps']
        assert elapsed >= 1_000_000_000 and ticks == elapsed * 60 // 1_000_000_000
        assert report['presentation_intervals'] == elapsed * fps // 1_000_000_000
        assert 0 < report['presents'] <= report['presentation_intervals']
        pacing = report['presentation_pacing']
        assert pacing['due_batches'] + pacing['coalesced_intervals'] == report['presentation_intervals']
        assert pacing['due_batches'] == (report['presents'] + pacing['swapchain_busy'] +
                                         pacing['window_occluded'] + pacing['queue_not_ready'])
        assert 0 < report['motion_frames_captured']
        if interpolate:
            pose_step = report['capture_pose_step']
            assert ticks - 1 <= pose_step < ticks
            if fps > 60:
                assert report['interpolated_substep_frames'] > 2
        else:
            pose_step = ticks
            assert report['motion_frames_captured'] <= ticks + 1
        assert report['capture_simulation_step'] == ticks and report['all_native_frames_released']
        assert report['render_size'] == [320, 320] and report['settings']['fps'] == fps
        assert not any(report[key] for key in ('uploaded_texels', 'texture_bindings', 'sampler_bindings'))
        with Image.open(screenshot) as image:
            rgb = image.convert('RGB')
            bounds = ImageChops.difference(rgb, Image.new('RGB', rgb.size, rgb.getpixel((0, 0)))).getbbox()
        assert bounds is not None
        remaining_shift = 40 * math.sin(pose_step * math.pi / 90)
        expected_bounds = (50 + remaining_shift, 50, 270 + remaining_shift, 245)
        assert all(abs(value - expected) <= 3 for value, expected in zip(bounds, expected_bounds)), bounds
        assert sha(settings) == settings_hash
        report.update(triangle_bounds=bounds, screenshot_sha256=sha(screenshot))
        results.append(report)
    if not interpolate:
        by_tick = {}
        for row in results:
            tick = row['simulation_steps']
            assert by_tick.setdefault(tick, row['screenshot_sha256']) == row['screenshot_sha256']
    return results


def verify(build, settings_dll, output, *, verify_8k=False, verify_motion=False, verify_interpolation=False):
    output.mkdir()
    script = Path(__file__).with_name('host_display_preview.py')
    settings = output / 'display-settings.bin'
    catalog = TextureCatalog(output / 'local-catalog')
    jobs = output / 'texture-jobs'
    store = SettingsStore(settings_dll, settings)
    command = [sys.executable, '-B', str(script), '--build', str(build),
               '--settings-dll', str(settings_dll), '--settings', str(settings),
               '--catalog', str(catalog.directory), '--presents', '3']
    results = {}

    def launch(name, values, *options):
        assert store.save(values) == 0
        settings_hash = sha(settings)
        screenshot = output / (name + '.png')
        run = subprocess.run([*command, '--capture', str(screenshot), *options],
                             check=True, capture_output=True, text=True, timeout=30)
        report = json.loads(run.stdout)
        assert report['presents'] == 3 and sha(settings) == settings_hash
        with Image.open(screenshot) as image:
            assert list(image.size) == report['settings']['output']
            colors = {color for _, color in image.convert('RGBA').getcolors(image.width * image.height)}
        report['screenshot_sha256'] = sha(screenshot)
        results[name] = report
        return report, colors

    hd_settings = Settings(320, 240, 50, 120, 16, 9, 75, 1)
    missing, colors = launch('original', hd_settings, '--export-jobs', str(jobs))
    assert missing['content'] == [0, 30, 320, 180] and missing['render_size'] == [160, 90]
    assert missing['settings']['fps'] == 120 and missing['settings']['texture_percent'] == 75
    assert missing['hd_uploads'] == 0 and missing['fallbacks'] == ['missing']
    assert any(red != blue for red, green, blue, alpha in colors)

    identity, (width, height), _ = read_job(next(jobs.iterdir()))
    purple = (146, 99, 219, 255)
    black = (0, 0, 0, 255)
    catalog.install(identity, width, height, bytes(purple) * width * height)
    catalog_hash = sha(catalog.path(identity))
    hd, colors = launch('hd', hd_settings)
    assert hd['hd_uploads'] == 1 and hd['uploaded_texels'] == 190 and not hd['fallbacks']
    assert colors == {purple, black}

    off, colors = launch('off', Settings(321, 180, 75, 240, 4, 3, 0, 1))
    assert off['settings']['fps'] == 240 and off['settings']['hd_enabled']
    assert off['content'] == [40, 0, 240, 180] and off['render_size'] == [180, 135]
    assert not any(off[key] for key in ('hd_uploads', 'uploaded_texels', 'texture_bindings',
                                       'sampler_bindings', 'fallbacks'))
    assert colors == {black, (0, 255, 0, 255)}
    assert sha(catalog.path(identity)) == catalog_hash

    settings.write_bytes(b'invalid settings')
    settings_hash = sha(settings)
    rejected = subprocess.run(command, capture_output=True, text=True, timeout=30)
    assert rejected.returncode == 1 and 'settings file could not be loaded' in rejected.stderr
    assert sha(settings) == settings_hash

    live = verify_live_reload(command, store, settings, catalog, identity, width, height, output)
    evidence = dict(results=results, invalid_settings_preserved=True, catalog_preserved=True,
                    live_reload=live,
                    playable=False, retail_assets_used=False, overall_completion_percent=10,
                    launcher_sha256=sha(script), verifier_sha256=sha(Path(__file__)),
                    settings_dll_sha256=sha(settings_dll),
                    renderer_manifest_sha256=sha(build / 'build_verification.json'))
    if verify_8k:
        catalog.install(identity, width, height, bytes(purple) * width * height)
        evidence['output_8k'] = verify_8k_output(command, store, settings, catalog.path(identity), output)
    if verify_motion:
        evidence['fixed_step_motion'] = verify_fixed_step_motion(command, store, settings, output)
    if verify_interpolation:
        evidence['interpolated_motion'] = verify_fixed_step_motion(command, store, settings, output,
                                                                    interpolate=True)
    report = json.dumps(evidence, indent=2) + '\n'
    (output / 'verification.json').write_text(report, encoding='utf-8')
    print(report, end='')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('build', 'settings-dll', 'output'):
        parser.add_argument('--' + option, type=Path, required=True)
    parser.add_argument('--verify-8k', action='store_true', help='also verify full 8K backbuffer captures')
    parser.add_argument('--verify-motion', action='store_true', help='also verify motion at 60, 120 and 240 FPS targets')
    parser.add_argument('--verify-interpolation', action='store_true', help='verify optional sub-tick poses')
    args = parser.parse_args()
    verify(args.build.resolve(), args.settings_dll.resolve(), args.output.resolve(),
           verify_8k=args.verify_8k, verify_motion=args.verify_motion,
           verify_interpolation=args.verify_interpolation)
