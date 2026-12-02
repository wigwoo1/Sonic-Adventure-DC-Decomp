"""Build adapter diagnostics into the verified nonblocking renderer."""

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
    assert 'try_present_base_sha256' in proof
    previous_source = baseline / 'authored_GPU_try_present.c'
    assert sha(previous_source) == proof['generated_authored_source_sha256']
    assert sha(Path(proof['frames_DLL'])) == proof['frames_DLL_sha256']
    for name, checksum in proof['authored_source_sha256'].items():
        assert sha(workspace / name) == checksum, name
    for name, checksum in proof['existing_objects_sha256'].items():
        assert sha(workspace / name) == checksum, name

    native = workspace / 'outputs/sonic-adventure/native'
    extension = native / 'jp_native_window_route_extension.c'
    output.mkdir()
    source = output / 'authored_GPU_window_route.c'
    source.write_bytes(previous_source.read_bytes() + b'\n' + extension.read_bytes())
    obj = output / 'gpu_window.obj'
    dll = output / 'jp_native_window.dll'
    replacements = {str(previous_source): str(source), str(baseline / obj.name): str(obj),
                    proof['DLL']: str(dll)}
    commands = [[replacements.get(arg, arg) for arg in cmd] for cmd in proof['commands']]
    assert str(source) in commands[0] and str(obj) in commands[1] and str(dll) in commands[1]
    for index, command in enumerate(commands):
        assert sha(Path(command[0])) == proof['compiler_sha256']
        completed = subprocess.run(command, cwd=workspace, capture_output=True)
        diagnostics = completed.stdout + completed.stderr
        (output / f'build_{index}.txt').write_bytes(diagnostics)
        assert completed.returncode == 0 and not diagnostics, diagnostics.decode(errors='replace')

    hashes = dict(proof['authored_source_sha256'])
    for path in (extension, native / 'jp_native_window_route.h', Path(__file__).resolve()):
        hashes[path.relative_to(workspace).as_posix()] = sha(path)
    result = dict(proof, commands=commands, DLL=str(dll), DLL_sha256=sha(dll),
                  authored_source_sha256=hashes, generated_authored_source_sha256=sha(source),
                  production_object_sha256=sha(obj), window_route_base_sha256=sha(manifest))
    (output / 'build_verification.json').write_text(json.dumps(result, indent=2) + '\n')
    print('Window route diagnostics compiled')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'baseline', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    build(args.workspace.resolve(), args.baseline.resolve(), args.output.resolve())
