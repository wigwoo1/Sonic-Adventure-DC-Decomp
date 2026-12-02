"""Compile timestamp queries into the preserved authored renderer."""

import argparse
import json
from pathlib import Path
import subprocess

from build_native_aspect_window import sha


def build(workspace, baseline, output):
    work = workspace / 'work/sonic-adventure'
    assert output.is_relative_to(work) and not output.is_relative_to(work / 'build')
    native = workspace / 'outputs/sonic-adventure/native'
    manifest = baseline / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    assert 'texture_cache_base_sha256' in proof
    previous = baseline / 'authored_GPU_texture_cache.c'
    assert sha(previous) == proof['generated_authored_source_sha256']
    assert sha(Path(proof['frames_DLL'])) == proof['frames_DLL_sha256']
    for name, checksum in proof['authored_source_sha256'].items():
        assert sha(workspace / name) == checksum, name
    for name, checksum in proof['existing_objects_sha256'].items():
        assert sha(Path(name)) == checksum, name
    for command in proof['commands']:
        assert sha(Path(command[0])) == proof['compiler_sha256']

    extension = native / 'jp_native_frame_profiler_extension.c'
    output.mkdir()
    combined = output / 'authored_GPU_profiled_window.c'
    combined.write_bytes(previous.read_bytes() + b'\n' + extension.read_bytes())
    obj, dll = output / 'gpu_window.obj', output / 'jp_native_window.dll'
    replacements = {str(previous): str(combined), str(baseline / obj.name): str(obj), proof['DLL']: str(dll)}
    commands = [[replacements.get(arg, arg) for arg in command] for command in proof['commands']]
    assert str(combined) in commands[0] and str(obj) in commands[1] and str(dll) in commands[1]
    for index, command in enumerate(commands):
        result = subprocess.run(command, capture_output=True)
        log = result.stdout + result.stderr
        (output / f'build_{index}.txt').write_bytes(log)
        assert result.returncode == 0 and not log, log.decode(errors='replace')

    hashes = dict(proof['authored_source_sha256'])
    for path in (extension, native / 'jp_native_frame_profiler.h', Path(__file__).resolve()):
        hashes[path.relative_to(workspace).as_posix()] = sha(path)
    result = dict(proof, commands=commands, DLL=str(dll), DLL_sha256=sha(dll),
                  authored_source_sha256=hashes, generated_authored_source_sha256=sha(combined),
                  production_object_sha256=sha(obj), profiler_base_sha256=sha(manifest))
    (output / 'build_verification.json').write_text(json.dumps(result, indent=2) + '\n')
    print('Frame profiler renderer compiled')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'baseline', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    build(args.workspace.resolve(), args.baseline.resolve(), args.output.resolve())
