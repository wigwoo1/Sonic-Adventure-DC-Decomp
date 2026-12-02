"""Build opt-in D3D11 device frame-queue controls."""

import argparse
import json
from pathlib import Path
import subprocess

from build_native_aspect_window import sha


def build(workspace, baseline, output):
    work = workspace / 'work/sonic-adventure'
    assert output.is_relative_to(work) and not output.is_relative_to(work / 'build')
    manifest = baseline / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    assert 'window_tearing_base_sha256' in proof
    previous = baseline / 'authored_GPU_window_tearing.c'
    assert sha(previous) == proof['generated_authored_source_sha256']
    assert sha(Path(proof['frames_DLL'])) == proof['frames_DLL_sha256']
    hashes = dict(proof['authored_source_sha256'])
    for name, checksum in hashes.items():
        assert sha(workspace / name) == checksum, name
    for name, checksum in proof['existing_objects_sha256'].items():
        assert sha(Path(name)) == checksum, name

    native = workspace / 'outputs/sonic-adventure/native'
    addition = native / 'jp_native_window_queue_extension.c'
    output.mkdir()
    source = output / 'authored_GPU_window_queue.c'
    source.write_bytes(previous.read_bytes() + b'\n' + addition.read_bytes())
    obj, dll = output / 'gpu_window.obj', output / 'jp_native_window.dll'
    mapping = {str(previous): str(source), str(baseline / obj.name): str(obj), proof['DLL']: str(dll)}
    commands = [[mapping.get(arg, arg) for arg in cmd] for cmd in proof['commands']]
    assert str(source) in commands[0] and str(obj) in commands[1] and str(dll) in commands[1]
    for index, command in enumerate(commands):
        assert sha(Path(command[0])) == proof['compiler_sha256']
        result = subprocess.run(command, cwd=workspace, capture_output=True)
        log = result.stdout + result.stderr
        (output / f'build_{index}.txt').write_bytes(log)
        assert result.returncode == 0 and not log, log.decode(errors='replace')

    for path in (addition, native / 'jp_native_window_queue.h', Path(__file__).resolve()):
        hashes[path.relative_to(workspace).as_posix()] = sha(path)
    result = dict(proof, commands=commands, DLL=str(dll), DLL_sha256=sha(dll),
                  authored_source_sha256=hashes, generated_authored_source_sha256=sha(source),
                  production_object_sha256=sha(obj), window_queue_base_sha256=sha(manifest))
    (output / 'build_verification.json').write_text(json.dumps(result, indent=2) + '\n')
    print('Optional frame queue controls compiled')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'baseline', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    build(args.workspace.resolve(), args.baseline.resolve(), args.output.resolve())
