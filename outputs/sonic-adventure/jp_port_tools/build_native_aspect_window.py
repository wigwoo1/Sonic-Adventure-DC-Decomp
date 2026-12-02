"""Append the authored aspect compositor to the preserved direct renderer."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'baseline', 'compiler', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    root, baseline, compiler, output = (
        args.workspace.resolve(), args.baseline.resolve(), args.compiler.resolve(), args.output.resolve())
    project = root / 'outputs/sonic-adventure'
    source = project / 'native'
    work = root / 'work/sonic-adventure'
    assert output.is_relative_to(work) and not output.is_relative_to(work / 'build')
    manifest = baseline / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    assert proof['exit_code'] == proof['diagnostic_bytes'] == 0
    assert proof['compiler_sha256'] == sha(compiler)
    for name, checksum in proof['authored_source_sha256'].items():
        assert sha(root / name) == checksum, name
    for name, checksum in proof['existing_objects_sha256'].items():
        assert sha(Path(name)) == checksum, name
    frames = Path(proof['frames_DLL'])
    assert sha(frames) == proof['frames_DLL_sha256']
    previous = baseline / 'authored_GPU_direct_window.c'
    assert sha(previous) == proof['generated_authored_source_sha256']
    extension = source / 'jp_native_aspect_window_extension.c'

    output.mkdir()
    combined = output / 'authored_GPU_aspect_window.c'
    combined.write_bytes(previous.read_bytes() + b'\n' + extension.read_bytes())
    obj = output / 'gpu_window.obj'
    dll = output / 'jp_native_window.dll'
    commands = [
        [str(compiler), '-std=c17', '-O2', '-ffp-contract=off', '-Wall', '-Wextra', '-Werror',
         '-I' + str(source), '-c', str(combined), '-o', str(obj)],
        [str(compiler), '-shared', '-fuse-ld=lld', str(obj), *proof['existing_objects_sha256'],
         str(frames.with_suffix('.lib')), *('-Wl,' + lib for lib in (
             'd3d11.lib', 'd3dcompiler.lib', 'dxguid.lib', 'user32.lib')), '-o', str(dll)],
    ]
    for index, command in enumerate(commands):
        result = subprocess.run(command, capture_output=True)
        log = result.stdout + result.stderr
        (output / f'build_{index}.txt').write_bytes(log)
        assert result.returncode == 0 and not log, log.decode(errors='replace')

    hashes = dict(proof['authored_source_sha256'])
    for path in (extension, source / 'jp_native_aspect_window.h', Path(__file__).resolve()):
        hashes[path.relative_to(root).as_posix()] = sha(path)
    report = dict(proof, status='aspect_compositor_compiled', commands=commands,
                  DLL=str(dll), DLL_sha256=sha(dll), authored_source_sha256=hashes,
                  generated_authored_source_sha256=sha(combined), production_object_sha256=sha(obj),
                  aspect_base_manifest_sha256=sha(manifest))
    (output / 'build_verification.json').write_text(json.dumps(report, indent=2) + '\n')
    print(report['status'])


if __name__ == '__main__':
    main()
