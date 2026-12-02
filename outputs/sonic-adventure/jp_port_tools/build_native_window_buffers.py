"""Build the optional three-buffer swapchain."""

import argparse
import json
from pathlib import Path
import subprocess

from build_native_aspect_window import sha


def configure(source):
    changes = (
        ('int tearing,int waitable,struct jp_window **out,',
         'int tearing,int waitable,unsigned buffers,struct jp_window **out,'),
        ('desc.BufferCount=2;', 'desc.BufferCount=buffers;'),
        ('window_open_mode(g, width, height, visible, 0, 0, out, failure)',
         'window_open_mode(g, width, height, visible, 0, 0, 2, out, failure)'),
        ('window_open_mode(g, width, height, visible, 1, 0, out, failure)',
         'window_open_mode(g, width, height, visible, 1, 0, 2, out, failure)'),
        ('window_open_mode(g, width, height, visible, 0, 1, out, failure)',
         'window_open_mode(g, width, height, visible, 0, 1, 2, out, failure)'),
        ('IDXGISwapChain_ResizeBuffers(w->swap,2,width,height,',
         'IDXGISwapChain_ResizeBuffers(w->swap,0,width,height,'),
    )
    for old, new in changes:
        assert source.count(old) == 1, old
        source = source.replace(old, new, 1)
    return source


def build(workspace, baseline, output):
    work = workspace / 'work/sonic-adventure'
    assert output.is_relative_to(work) and not output.is_relative_to(work / 'build')
    manifest = baseline / 'build_verification.json'
    proof = json.loads(manifest.read_bytes())
    assert 'window_waitable_base_sha256' in proof
    previous = baseline / 'authored_GPU_window_waitable.c'
    assert sha(previous) == proof['generated_authored_source_sha256']
    assert sha(Path(proof['frames_DLL'])) == proof['frames_DLL_sha256']
    hashes = dict(proof['authored_source_sha256'])
    for name, checksum in hashes.items():
        assert sha(workspace / name) == checksum, name
    for name, checksum in proof['existing_objects_sha256'].items():
        assert sha(Path(name)) == checksum, name

    native = workspace / 'outputs/sonic-adventure/native'
    addition = native / 'jp_native_window_buffers_extension.c'
    output.mkdir()
    source = output / 'authored_GPU_window_buffers.c'
    base = configure(previous.read_text(encoding='utf-8'))
    extension = addition.read_text(encoding='utf-8')
    source.write_text(base + '\n' + extension, encoding='utf-8', newline='\n')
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

    for path in (addition, native / 'jp_native_window_buffers.h', Path(__file__).resolve()):
        hashes[path.relative_to(workspace).as_posix()] = sha(path)
    result = dict(proof, commands=commands, DLL=str(dll), DLL_sha256=sha(dll),
                  authored_source_sha256=hashes, generated_authored_source_sha256=sha(source),
                  production_object_sha256=sha(obj), window_buffers_base_sha256=sha(manifest))
    (output / 'build_verification.json').write_text(json.dumps(result, indent=2) + '\n')
    print('Optional three-buffer swapchain compiled')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'baseline', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    build(args.workspace.resolve(), args.baseline.resolve(), args.output.resolve())
