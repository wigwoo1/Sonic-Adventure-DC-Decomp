"""Compile the optional Win32 client limit over the verified preview renderer."""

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
    assert 'window_waitable_base_sha256' in proof
    previous = baseline / 'authored_GPU_window_waitable.c'
    assert sha(previous) == proof['generated_authored_source_sha256']
    assert sha(Path(proof['DLL'])) == proof['DLL_sha256']
    assert sha(Path(proof['frames_DLL'])) == proof['frames_DLL_sha256']
    hashes = dict(proof['authored_source_sha256'])
    for name, expected in hashes.items():
        assert sha(workspace / name) == expected, name
    for name, expected in proof['existing_objects_sha256'].items():
        assert sha(Path(name)) == expected, name
    extension = workspace / 'outputs/sonic-adventure/native/jp_native_window_client_limit.inc'
    old = previous.read_text(encoding='utf-8')
    for before, after in (
        ('HANDLE frame_wait;\n};', 'HANDLE frame_wait;\n    unsigned max_client_width, max_client_height;\n};'),
        ('int jp_window_resize(struct jp_window *w', f'#include "{extension.name}"\n\nint jp_window_resize(struct jp_window *w'),
        ('    RECT r={0,0,(LONG)width,(LONG)height};AdjustWindowRect(&r,WS_OVERLAPPEDWINDOW,FALSE);\n'
         '    if(!SetWindowPos(w->handle,NULL,0,0,r.right-r.left,r.bottom-r.top,SWP_NOMOVE|SWP_NOZORDER|SWP_NOACTIVATE))',
         '    if(!resize_client(w,width,height,w->max_client_width,w->max_client_height))'),
    ):
        assert old.count(before) == 1, before
        old = old.replace(before, after)

    output.mkdir()
    source = output / 'authored_GPU_window_client_limit.c'
    source.write_text(old, encoding='utf-8', newline='\n')
    obj = output / 'gpu_window.obj'
    dll = output / 'jp_native_window.dll'
    replacements = {str(previous): str(source), str(baseline / obj.name): str(obj), proof['DLL']: str(dll)}
    commands = [[replacements.get(arg, arg) for arg in command] for command in proof['commands']]
    assert str(source) in commands[0] and str(obj) in commands[1] and str(dll) in commands[1]
    for index, command in enumerate(commands):
        assert sha(Path(command[0])) == proof['compiler_sha256']
        result = subprocess.run(command, cwd=workspace, capture_output=True)
        log = result.stdout + result.stderr
        (output / f'build_{index}.txt').write_bytes(log)
        if result.returncode or log:
            raise RuntimeError(log.decode(errors='replace'))
    for path in (extension, Path(__file__).resolve()):
        hashes[path.relative_to(workspace).as_posix()] = sha(path)
    result = dict(proof, commands=commands, DLL=str(dll), DLL_sha256=sha(dll),
                  authored_source_sha256=hashes, generated_authored_source_sha256=sha(source),
                  production_object_sha256=sha(obj), window_client_limit_base_sha256=sha(manifest))
    (output / 'build_verification.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print('Optional Windows client limit compiled and linked.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'baseline', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    build(args.workspace.resolve(), args.baseline.resolve(), args.output.resolve())
