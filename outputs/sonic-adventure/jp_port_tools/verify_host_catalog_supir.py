"""Verify a reviewed local SUPIR result on the animated catalog scene."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

from PIL import Image

from hd_texture_catalog import TextureCatalog
from host_display_panel import Settings, SettingsStore
from supir_texture_bridge import approved_entries, install_reviewed_batch, read_job
from verify_host_catalog_action_textures import BACKGROUND, MATERIAL, colors
from verify_native_gpu import sha


def verify(build, scene_build, settings_dll, jobs, result, review, output):
    entry, = approved_entries(review)
    identity, size, original = read_job(jobs / entry['identity'], entry['job_sha256'])
    result_dir = result / identity.sha256
    receipt_path, history_path = result_dir / 'run.json', result_dir / 'history.json'
    receipt = json.loads(receipt_path.read_bytes())
    history = json.loads(history_path.read_bytes())
    assert receipt['engine'] == 'comfyui-supir' and history['status']['status_str'] == 'success'
    assert receipt['prompt_sha256'] == sha(result_dir / 'prompt.json')
    assert receipt['output_sha256'] == entry['png_sha256']
    output.mkdir()
    catalog = TextureCatalog(output / 'catalog')
    installed, = install_reviewed_batch(jobs, result, review, catalog)
    assert installed['status'] == 'installed' and installed['identity'] == identity.sha256
    width, height, rgba = catalog.load(identity)
    assert (width, height) == size == (16, 16)
    replacement = Image.frombytes('RGBA', (width, height), rgba)
    nearest = original.resize(size, Image.Resampling.NEAREST)
    assert replacement.tobytes() != nearest.tobytes()
    assert replacement.getchannel('A').tobytes() == nearest.getchannel('A').tobytes()
    nearest_rgba = nearest.tobytes()
    reference = {tuple(rgba[i:i+4]) for i in range(0, len(rgba), 4)}
    dominant_agreement = sum((rgba[i] >= rgba[i+2]) == (nearest_rgba[i] >= nearest_rgba[i+2])
                             for i in range(0, len(rgba), 4))
    settings = output / 'settings.bin'
    store = SettingsStore(settings_dll, settings)
    launcher = Path(__file__).with_name('host_display_preview.py')
    command = [sys.executable, '-B', str(launcher), '--build', str(build),
               '--settings-dll', str(settings_dll), '--settings', str(settings),
               '--catalog', str(catalog.directory), '--catalog-action-build', str(scene_build),
               '--present-mode', 'buffered', '--interpolate-motion', '--seconds', '1']
    cases = {}
    swatches = {}
    for label, percent, hd in (('original', 100, 0), ('supir', 100, 1), ('texture-off', 0, 1)):
        assert store.save(Settings(320, 240, 100, 120, 0, 0, percent, hd)) == 0
        capture = output / f'{label}.png'
        process = subprocess.run([*command, '--capture', str(capture)], capture_output=True,
                                 text=True, timeout=25)
        assert process.returncode == 0, process.stderr
        report = json.loads(process.stdout)
        assert report['catalog_action_scene'] and report['all_native_frames_released']
        assert report['simulation_steps'] == report['elapsed_ns'] * 60 // 1_000_000_000
        assert report['presents'] > 0 and not report['fallbacks']
        assert report['motion_frames_captured'] > 1
        palette = colors(capture)
        assert BACKGROUND in palette
        swatches[label] = palette - {BACKGROUND}
        cases[label] = dict(report, screenshot_sha256=sha(capture), nonbackground_colors=len(swatches[label]))
    original_colors = {(0, 0, 255, 255), (255, 0, 0, 255)}
    assert swatches['original'] == original_colors
    assert len(swatches['supir']) > 2 and swatches['supir'] <= reference
    assert cases['original']['uploaded_texels'] == 85 and cases['original']['hd_uploads'] == 0
    assert cases['supir']['uploaded_texels'] == 341 and cases['supir']['hd_uploads'] == 1
    identity_stats = cases['supir']['hd_texture_identities']
    assert identity_stats['hashes'] == identity_stats['entries'] == 1 and identity_stats['hits'] > 1
    assert swatches['texture-off'] == {MATERIAL}
    assert not any(cases['texture-off'][key] for key in
                   ('hd_uploads', 'uploaded_texels', 'texture_bindings', 'sampler_bindings'))
    assert 'hd_texture_identities' not in cases['texture-off']
    proof = dict(overall_completion_percent=10, playable=False, retail_assets_used=False,
                 genuine_supir_inference=True, texture_identity=identity.sha256,
                 size=[width, height], dominant_red_blue_agreement=dominant_agreement,
                 source_alpha_preserved=True, source_job_sha256=entry['job_sha256'],
                 output_sha256=entry['png_sha256'], receipt_sha256=sha(receipt_path),
                 history_sha256=sha(history_path), review_sha256=sha(review),
                 catalog_sha256=sha(catalog.path(identity)), steps=receipt['steps'],
                 restore_cfg=receipt['restore_cfg'], working_side=receipt['side'],
                 backend_commit=receipt['backend_commit'], wrapper_commit=receipt['wrapper_commit'],
                 cases=cases, verifier_sha256=sha(Path(__file__)), launcher_sha256=sha(launcher))
    (output / 'verification.json').write_text(json.dumps(proof, indent=2) + '\n', encoding='utf-8')
    print(f'Reviewed SUPIR replacement rendered on the animated scene. '
          f'Dominant red/blue agreement: {dominant_agreement}/{width*height}.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('build', 'scene-build', 'settings-dll', 'jobs', 'result', 'review', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    verify(*(path.resolve() for path in (args.build, args.scene_build, args.settings_dll,
                                       args.jobs, args.result, args.review, args.output)))
