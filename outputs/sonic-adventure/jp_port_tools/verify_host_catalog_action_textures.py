"""Verify animated model textures, HD replacement and live Texture Off."""

import argparse
import json
from pathlib import Path
from queue import Queue
import subprocess
import sys
from threading import Thread

from PIL import Image

from hd_texture_catalog import TextureCatalog
from host_display_panel import Settings, SettingsStore
from supir_texture_bridge import read_job
from verify_native_gpu import sha
from verify_native_texture_quality import expected_checkerboard


BACKGROUND = (0, 0, 0, 0)
MATERIAL = (158, 87, 235, 255)
REPLACEMENT = (34, 196, 112, 255)


def colors(path):
    with Image.open(path) as image:
        assert image.size == (320, 240)
        return {color for _, color in image.convert('RGBA').getcolors(320 * 240)}


def verify_live(command, store, output):
    assert store.save(Settings(320, 240, 100, 120, 0, 0, 75, 1)) == 0
    screenshot = output / 'live-texture-off.png'
    notices = Queue()
    args = [*command, '--watch', '--seconds', '3', '--capture', str(screenshot)]
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
        def send_notices():
            for line in process.stderr:
                notices.put(line.rstrip())
            notices.put('Preview process exited')

        reader = Thread(target=send_notices, daemon=True)
        reader.start()
        try:
            first = notices.get(timeout=15)
            assert first.startswith('Preview is watching'), first
            assert store.save(Settings(320, 240, 100, 120, 0, 0, 0, 1)) == 0
            saved = notices.get(timeout=15)
            assert saved.startswith('Display settings and HD catalog reloaded'), saved
            assert process.wait(timeout=15) == 0
            report = json.loads(process.stdout.read())
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
            reader.join(timeout=5)
    assert report['settings_reloads'] == 1 and report['settings']['texture_percent'] == 0
    assert report['hd_uploads'] >= 1 and report['uploaded_texels'] >= 190
    assert report['texture_bindings'] == report['sampler_bindings'] == 0
    assert report['catalog_action_scene'] and report['all_native_frames_released']
    assert colors(screenshot) == {BACKGROUND, MATERIAL}
    return dict(report, screenshot_sha256=sha(screenshot))


def verify(build, scene_build, settings_dll, output):
    output.mkdir()
    settings = output / 'settings.bin'
    store = SettingsStore(settings_dll, settings)
    catalog = TextureCatalog(output / 'texture-catalog')
    jobs = output / 'exported-jobs'
    launcher = Path(__file__).with_name('host_display_preview.py')
    command = [sys.executable, '-B', str(launcher), '--build', str(build),
               '--settings-dll', str(settings_dll), '--settings', str(settings),
               '--catalog', str(catalog.directory), '--catalog-action-build', str(scene_build),
               '--present-mode', 'buffered', '--interpolate-motion']
    results = {}

    def sample(label, percent, hd, *args):
        assert store.save(Settings(320, 240, 100, 120, 0, 0, percent, hd)) == 0
        capture = output / f'{label}.png'
        result = subprocess.run([*command, '--seconds', '1', '--capture', str(capture), *args],
                                capture_output=True, text=True, timeout=20)
        assert result.returncode == 0, result.stderr
        report = json.loads(result.stdout)
        assert report['catalog_action_scene'] and report['all_native_frames_released']
        assert report['simulation_steps'] == report['elapsed_ns'] * 60 // 1_000_000_000
        assert report['presents'] > 0 and report['motion_frames_captured'] > 1
        results[label] = dict(report, screenshot_sha256=sha(capture))
        return report, colors(capture)

    for percent, side, texels in ((100, 8, 85), (75, 6, 46), (50, 4, 21), (25, 2, 5)):
        export = ('--export-jobs', str(jobs)) if percent == 100 else ()
        report, visible = sample(f'original-{percent}', percent, False, *export)
        assert report['hd_uploads'] == 0 and report['uploaded_texels'] == texels
        assert report['texture_bindings'] == report['sampler_bindings'] == 1
        assert BACKGROUND in visible and len(visible) > 1
        assert visible - {BACKGROUND} <= set(expected_checkerboard(side)), (percent, visible)

    exported, = tuple(jobs.iterdir())
    identity, size, source = read_job(exported)
    assert source.size == (8, 8) and size == (16, 16)
    missing, visible = sample('hd-missing', 75, True)
    assert missing['fallbacks'] == ['missing'] and missing['uploaded_texels'] == 46
    assert visible - {BACKGROUND} <= set(expected_checkerboard(6))
    width, height = size
    catalog.install(identity, width, height, bytes(REPLACEMENT) * width * height)
    replacement_hash = sha(catalog.path(identity))
    hd, visible = sample('hd-replaced', 75, True)
    assert hd['hd_uploads'] == 1 and hd['uploaded_texels'] == 190 and not hd['fallbacks']
    assert visible == {BACKGROUND, REPLACEMENT}, visible
    off, visible = sample('texture-off', 0, True)
    assert not any(off[key] for key in ('hd_uploads', 'uploaded_texels', 'texture_bindings', 'sampler_bindings'))
    assert visible == {BACKGROUND, MATERIAL}, visible
    live = verify_live(command, store, output)
    assert sha(catalog.path(identity)) == replacement_hash
    proof = dict(overall_completion_percent=10, playable=False, retail_assets_used=False,
                 synthetic_hd_replacement=True, executed_supir_inference=False,
                 artist_texture_identity=identity.sha256, source_size=list(source.size),
                 replacement_size=list(size), replacement_sha256=replacement_hash,
                 cases=results, live_texture_off=live,
                 scene_manifest_sha256=sha(scene_build / 'build_verification.json'),
                 source_sha256={name: sha(launcher.with_name(name)) for name in (
                     launcher.name, 'host_catalog_action_preview.py', 'verify_native_texture_quality.py',
                     Path(__file__).name)})
    (output / 'verification.json').write_text(json.dumps(proof, indent=2) + '\n', encoding='utf-8')
    print('Animated native texture presets, exported identity, HD replacement, and a live switch to Off passed.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('build', 'scene-build', 'settings-dll', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    verify(*(path.resolve() for path in (args.build, args.scene_build, args.settings_dll, args.output)))
