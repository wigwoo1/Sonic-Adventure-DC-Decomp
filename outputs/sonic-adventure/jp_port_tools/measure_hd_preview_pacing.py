"""Compare preview pacing using the preserved Python baseline and current code."""

import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys

from PIL import Image

from hd_texture_catalog import TextureCatalog
from host_display_panel import Settings, SettingsStore
from supir_texture_bridge import read_job


def sha(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def main(output):
    workspace = Path.cwd()
    work = workspace / 'work/sonic-adventure'
    project = workspace / 'outputs/sonic-adventure/jp_port_tools'
    baseline = work / 'hd-texture-identity-cache-source-baseline'
    settings_dll = work / 'jp-host-display-runtime-proof-v1/host_display_runtime_settings.dll'
    renderer = work / 'jp-native-window-waitable-v1'
    scene = work / 'jp-native-simple-catalog-capture-v2'
    job, = (work / 'catalog-action-texture-proof-v2/exported-jobs').iterdir()
    identity, _, _ = read_job(job)
    reviewed = TextureCatalog(work / 'catalog-hierarchy-supir-proof-v1/render/catalog')
    source_width, source_height, rgba = reviewed.load(identity)
    image = Image.frombytes('RGBA', (source_width, source_height), rgba)
    output.mkdir()
    catalog = TextureCatalog(output / 'catalog')
    size = 1024
    catalog.install(identity, size, size, image.resize((size, size), Image.Resampling.NEAREST).tobytes())
    settings = output / 'settings.bin'
    store = SettingsStore(settings_dll, settings)
    guard = (
        "from pathlib import Path; import importlib.util, os, runpy; "
        "assert all(Path(importlib.util.find_spec(n).origin).parent == "
        "Path(os.environ['SA_BENCHMARK_SOURCE']) for n in "
        "('host_display_preview','hd_texture_catalog')); "
        "runpy.run_module('host_display_preview', run_name='__main__')"
    )
    command = [sys.executable, '-B', '-c', guard, '--build', str(renderer),
               '--settings-dll', str(settings_dll), '--settings', str(settings),
               '--catalog', str(catalog.directory), '--catalog-action-build', str(scene),
               '--interpolate-motion', '--present-mode', 'buffered', '--seconds', '2']
    sources = {'baseline': baseline, 'current': project}
    cases = []
    configs = ((1920, 1080, 100, 60), (1920, 1080, 100, 120), (1920, 1080, 100, 240),
               (7680, 4320, 25, 240), (7680, 4320, 100, 240))
    for width, height, scale, target in configs:
        assert store.save(Settings(width, height, scale, target, 0, 0, 100, 1)) == 0
        samples = {version: [] for version in sources}
        for index, version in enumerate(('baseline', 'current', 'current', 'baseline')):
            source = sources[version]
            env = dict(os.environ, SA_BENCHMARK_SOURCE=str(source), PYTHONPATH=os.pathsep.join(
                str(path) for path in (source, project, work / 'supir-bridge-deps')))
            process = subprocess.run(command, env=env, capture_output=True, text=True, timeout=40)
            label = f'{width}x{height}-{scale}-{target}-{index + 1}-{version}'
            (output / (label + '.log')).write_text(process.stdout + process.stderr, encoding='utf-8')
            if process.returncode:
                raise RuntimeError(f'{label}: {process.stderr}')
            report = json.loads(process.stdout)
            elapsed = report['elapsed_ns']
            assert report['settings']['output'] == [width, height]
            assert report['settings']['fps'] == target and report['settings']['hd_enabled']
            assert report['simulation_steps'] == elapsed * 60 // 1_000_000_000
            assert report['presentation_intervals'] == elapsed * target // 1_000_000_000
            assert report['render_size'] == [width * scale // 100, height * scale // 100]
            assert report['catalog_action_scene'] and report['all_native_frames_released']
            assert report['texture_bindings'] == report['sampler_bindings'] == report['hd_uploads'] == 1
            assert report['uploaded_texels'] == (size * size * 4 - 1) // 3 and not report['fallbacks']
            assert report['presents'] > 0 and report['motion_frames_captured'] > 1
            if version == 'current':
                cache = report['hd_texture_identities']
                assert cache['hashes'] == cache['entries'] == 1 and cache['hits'] > 1
            else:
                assert 'hd_texture_identities' not in report
            samples[version].append(dict(report, accepted_presents_per_second=round(
                report['presents'] * 1_000_000_000 / elapsed, 2)))
            print(label, samples[version][-1]['accepted_presents_per_second'], flush=True)
        cases.append(dict(output=[width, height], render_percent=scale, target=target,
                          median_accepted_presents_per_second={
                              version: statistics.median(item['accepted_presents_per_second']
                                                         for item in reports)
                              for version, reports in samples.items()},
                          samples=samples))
    proof = dict(overall_completion_percent=10, playable=False, retail_assets_used=False,
                 monitor_scanout_measured=False, system=platform.platform(),
                 sample_seconds=2, sample_order=['baseline', 'current', 'current', 'baseline'],
                 texture=dict(kind='nearest-neighbor enlargement of reviewed authored SUPIR result',
                              original_replacement=[source_width, source_height],
                              benchmark_replacement=[size, size], identity=identity.sha256,
                              catalog_sha256=sha(catalog.path(identity)),
                              reviewed_catalog_sha256=sha(reviewed.path(identity))),
                 source_sha256={version: {name: sha(root / name) for name in (
                     'host_display_preview.py', 'hd_texture_catalog.py')}
                     for version, root in sources.items()},
                 renderer_manifest_sha256=sha(renderer / 'build_verification.json'),
                 scene_manifest_sha256=sha(scene / 'build_verification.json'),
                 settings_dll_sha256=sha(settings_dll), benchmark_sha256=sha(Path(__file__)),
                 cases=cases)
    (output / 'verification.json').write_text(json.dumps(proof, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve())
