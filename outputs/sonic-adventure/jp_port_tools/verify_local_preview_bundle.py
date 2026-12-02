"""Verify copied preview libraries after relocation on Windows."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

from PIL import Image

from host_preview_build import preview_libraries, read_manifest, sha256
from verify_host_preview_input import verify as verify_input


def verify(bundle, output):
    output.mkdir()
    original = read_manifest(bundle / 'build_verification.json')
    for role in ('input', 'audio'):
        if role not in original['files']:
            raise ValueError(f'Add the {role} library to the test bundle.')
    provisional, relocated = (output / name for name in ('initial-copy', 'relocated preview'))
    shutil.copytree(bundle, provisional)
    assert all(path.resolve().is_relative_to(output.resolve()) for path in (provisional, relocated))
    provisional.rename(relocated)
    libraries = preview_libraries(relocated)
    assert not provisional.exists() and all(path.parent == relocated for path in libraries)
    renderer, frames, settings_dll = libraries
    script = Path(__file__).with_name('host_display_preview.py')
    capture = output / 'relocated-checkerboard.png'
    command = [sys.executable, '-B', str(script), '--build', str(relocated),
               '--settings', str(output / 'new-settings.bin'), '--catalog', str(output / 'empty-catalog'),
               '--presents', '3', '--capture', str(capture)]
    run = subprocess.run(command, cwd=output, capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr
    preview = json.loads(run.stdout)
    assert preview['texture_bindings'] == 1 and preview['presents'] == 3
    with Image.open(capture) as image:
        colors = {color for _, color in image.convert('RGBA').getcolors(image.width * image.height)}
    assert {(255, 0, 0, 255), (0, 0, 255, 255)} <= colors
    input_dll = relocated / original['files']['input']['name']
    audio_dll = relocated / original['files']['audio']['name']
    verify_input(relocated, settings_dll, input_dll, output / 'input-and-audio', audio_dll=audio_dll)
    input_report = output / 'input-and-audio/verification.json'
    assert read_manifest(input_report)['actual_WASAPI_pcm_consumed']

    tampered = output / 'tampered fixture'
    shutil.copytree(relocated, tampered)
    with (tampered / frames.name).open('ab') as stream:
        stream.write(b'changed fixture')
    refused = subprocess.run([*command[:4], str(tampered), *command[5:-2]],
                             cwd=output, capture_output=True, text=True, timeout=20)
    assert refused.returncode == 1 and 'failed verification for frames' in refused.stderr
    for entry in original['files'].values():
        assert sha256(bundle / entry['name']) == sha256(relocated / entry['name']) == entry['sha256']
    evidence = dict(overall_completion_percent=10, playable=False, retail_assets_used=False,
                    private_only=True, contains_external_sdk_code=original['includes_external_sdk_code'],
                    relocation_verified=True, settings_library_discovered=True,
                    tampered_library_refused_before_launch=True, original_libraries_unchanged=True,
                    bundle_manifest_sha256=sha256(relocated / 'build_verification.json'),
                    launcher_sha256=sha256(script), verifier_sha256=sha256(Path(__file__)),
                    builder_sha256=sha256(Path(__file__).with_name('build_local_preview_bundle.py')),
                    loader_sha256=sha256(Path(__file__).with_name('host_preview_build.py')),
                    screenshot_sha256=sha256(capture), input_audio_report_sha256=sha256(input_report),
                    library_count=len(original['files']))
    (output / 'verification.json').write_text(json.dumps(evidence, indent=2) + '\n', encoding='utf-8')
    print('Relocated native preview, input and muted audio passed. A changed DLL was rejected.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    verify(args.bundle.resolve(), args.output.resolve())
