"""Compile reusable scene targets into the preserved authored renderer."""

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
    assert 'profiler_base_sha256' in proof
    previous = baseline / 'authored_GPU_profiled_window.c'
    assert sha(previous) == proof['generated_authored_source_sha256']
    assert sha(Path(proof['frames_DLL'])) == proof['frames_DLL_sha256']
    for name, checksum in proof['authored_source_sha256'].items():
        assert sha(workspace / name) == checksum, name
    for name, checksum in proof['existing_objects_sha256'].items():
        assert sha(Path(name)) == checksum, name
    for command in proof['commands']:
        assert sha(Path(command[0])) == proof['compiler_sha256']

    raw = previous.read_text(encoding='utf-8')
    changes = {
        '#include "jp_native_gpu.h"': '#include "jp_native_gpu.h"\n#include "jp_native_target_pool.h"',
        'struct jp_gpu {': 'struct target_pool;\nstruct jp_gpu {\n    struct target_pool *target_pool;',
        'static void close_texture_cache(struct jp_gpu *gpu);':
            'static void close_texture_cache(struct jp_gpu *gpu);\nstatic void close_target_pool(struct jp_gpu *gpu);',
        '    close_texture_cache(g);': '    close_texture_cache(g);\n    close_target_pool(g);',
        'static HRESULT texture(': '#include "jp_native_target_pool.inc"\nstatic HRESULT texture(',
        'ID3D11Device_CreateTexture2D(g->device,&desc,NULL,&zbuffer)':
            'acquire_target(g,TARGET_DEPTH,&desc,&zbuffer)',
        'ID3D11Device_CreateTexture2D(gpu->device, &desc, NULL, &target)':
            'acquire_target(gpu, TARGET_COLOR, &desc, &target)',
    }
    for old, new in changes.items():
        assert raw.count(old) == 1, old
        raw = raw.replace(old, new)

    output.mkdir()
    extension = native / 'jp_native_target_pool_extension.c'
    combined = output / 'authored_GPU_target_pool.c'
    combined.write_text(raw + '\n' + extension.read_text(encoding='utf-8'), encoding='utf-8')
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
    for path in (extension, native / 'jp_native_target_pool.h', native / 'jp_native_target_pool.inc',
                 Path(__file__).resolve()):
        hashes[path.relative_to(workspace).as_posix()] = sha(path)
    qualified = dict(proof, commands=commands, DLL=str(dll), DLL_sha256=sha(dll),
                     authored_source_sha256=hashes, generated_authored_source_sha256=sha(combined),
                     production_object_sha256=sha(obj), target_pool_base_sha256=sha(manifest))
    (output / 'build_verification.json').write_text(json.dumps(qualified, indent=2) + '\n')
    print('Target pool renderer compiled')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'baseline', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    build(args.workspace.resolve(), args.baseline.resolve(), args.output.resolve())
