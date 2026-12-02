"""Stage a relocatable, private Windows preview from existing qualified binaries."""

import argparse
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from host_preview_build import preview_libraries, read_manifest, sha256


def qualified_library(manifest_path):
    manifest = read_manifest(manifest_path)
    return Path(manifest['DLL']), manifest['DLL_sha256']


def build_bundle(build, settings, output, input_build=None, audio_build=None):
    native = read_manifest(build / 'build_verification.json')
    renderer, frames, _ = preview_libraries(build)
    parent = read_manifest(frames.parent / 'build_verification.json')
    settings_dll = settings / 'host_display_runtime_settings.dll'
    settings_proof = read_manifest(settings / 'verification.json')
    if native['frames_DLL_sha256'] != parent['DLL_sha256']:
        raise ValueError('The renderer and its retained-frame proof disagree.')
    libs = {
        'renderer': (renderer, native['DLL_sha256']),
        'frames': (frames, native['frames_DLL_sha256']),
        'settings': (settings_dll, settings_proof['settings_dll_sha256']),
    }
    for role, directory in (('input', input_build), ('audio', audio_build)):
        if directory is not None:
            libs[role] = qualified_library(directory / 'build_verification.json')
    if output.exists() or not output.parent.is_dir():
        raise ValueError('Choose a new bundle directory with an existing parent.')

    with TemporaryDirectory(prefix='.preview-bundle-', dir=output.parent) as scratch:
        stage = Path(scratch) / 'preview'
        stage.mkdir()
        files = {}
        for role, (source, expected) in libs.items():
            if source.suffix.lower() != '.dll' or sha256(source) != expected:
                raise ValueError(f'The recorded {role} library hash does not match the local file.')
            target = stage / source.name
            if target.exists():
                raise ValueError(f'Repeated library filename {target.name}')
            shutil.copyfile(source, target)
            files[role] = dict(name=source.name, sha256=expected)
        report = dict(private_preview_bundle_version=1, private_only=True, playable=False,
                      includes_external_sdk_code=bool(parent['game_source_in_DLL']),
                      window_waitable_base_sha256=native['window_waitable_base_sha256'],
                      renderer_proof_sha256=sha256(build / 'build_verification.json'),
                      frames_proof_sha256=sha256(frames.parent / 'build_verification.json'),
                      settings_proof_sha256=sha256(settings / 'verification.json'), files=files)
        if 'window_client_limit_base_sha256' in native:
            report['window_client_limit_base_sha256'] = native['window_client_limit_base_sha256']
        (stage / 'build_verification.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        preview_libraries(stage)
        stage.rename(output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('build', 'settings-build', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    for name in ('input-build', 'audio-build'):
        parser.add_argument('--' + name, type=Path)
    args = parser.parse_args()
    try:
        report = build_bundle(args.build.resolve(), args.settings_build.resolve(), args.output.resolve(),
                              args.input_build, args.audio_build)
    except (KeyError, OSError, ValueError) as error:
        parser.exit(1, f'Could not stage the private preview. {error}\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
