"""Compile the authored VMU store with whole-image compare-and-swap commits."""

import argparse
import json
from pathlib import Path
import subprocess

from build_native_aspect_window import sha


def build(workspace, baseline, output):
    work = workspace / 'work/sonic-adventure'
    assert output.is_relative_to(work) and not output.is_relative_to(work / 'build')
    manifest = baseline / 'verification.json'
    proof = json.loads(manifest.read_bytes())
    assert proof['actual_second_process_lock_and_handoff_verified']
    assert sha(Path(proof['DLL'])) == proof['DLL_sha256']
    hashes = dict(proof['authored_source_sha256'])
    for name, checksum in hashes.items():
        assert sha(workspace / name) == checksum, name

    native = workspace / 'outputs/sonic-adventure/native'
    store = native / 'jp_native_vmu_store.c'
    extension = native / 'jp_native_vmu_checkpoint_extension.c'
    output.mkdir()
    source = output / 'authored_vmu_checkpoint.c'
    source.write_bytes(store.read_bytes() + b'\n' + extension.read_bytes())
    obj, dll = output / 'vmu_store.obj', output / 'jp_native_vmu_store.dll'
    mapping = {str(store): str(source), str(baseline / obj.name): str(obj), proof['DLL']: str(dll)}
    commands = [[mapping.get(arg, arg) for arg in entry['command']] for entry in proof['commands']]
    assert str(source) in commands[0] and str(obj) in commands[1] and str(dll) in commands[1]
    commands[0][1:1] = ['-I', str(native)]
    for index, command in enumerate(commands):
        result = subprocess.run(command, cwd=workspace, capture_output=True)
        log = result.stdout + result.stderr
        (output / f'build_{index}.txt').write_bytes(log)
        assert result.returncode == 0 and not log, log.decode(errors='replace')

    for path in (extension, native / 'jp_native_vmu_checkpoint.h', Path(__file__).resolve()):
        hashes[path.relative_to(workspace).as_posix()] = sha(path)
    result = dict(commands=commands, DLL=str(dll), DLL_sha256=sha(dll), object_sha256=sha(obj),
                  authored_source_sha256=hashes, generated_authored_source_sha256=sha(source),
                  compiler_sha256=sha(Path(commands[0][0])), vmu_store_baseline_sha256=sha(manifest))
    (output / 'build_verification.json').write_text(json.dumps(result, indent=2) + '\n')
    print('Whole-card VMU checkpoints compiled')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'baseline', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    build(args.workspace.resolve(), args.baseline.resolve(), args.output.resolve())
