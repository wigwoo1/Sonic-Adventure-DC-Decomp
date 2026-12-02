"""Build the optional waitable DXGI swapchain."""

import argparse
import json
from pathlib import Path
import subprocess

from build_native_aspect_window import sha


ENTRY_POINTS = """
int jp_window_open_waitable(struct jp_gpu *g, unsigned width, unsigned height, int visible,
                            struct jp_window **out, struct jp_gpu_failure *failure)
{
    return window_open_mode(g, width, height, visible, 0, 1, out, failure);
}

int jp_window_try_begin_frame(struct jp_window *window, struct jp_gpu_failure *failure)
{
    if (!valid_window(window) || !window->frame_wait)
        return fail(failure, JP_GPU_ARGUMENT, 0, E_INVALIDARG);
    DWORD status = WaitForSingleObject(window->frame_wait, 0);
    if (status == WAIT_OBJECT_0) return fail(failure, JP_GPU_OK, 0, S_OK);
    if (status == WAIT_TIMEOUT) return fail(failure, JP_WINDOW_WAITABLE_NOT_READY, 0, S_FALSE);
    return fail(failure, JP_GPU_API, 0, HRESULT_FROM_WIN32(GetLastError()));
}
"""


def configure(source):
    changes = (
        ('UINT swap_flags;\n};', 'UINT swap_flags;HANDLE frame_wait;\n};'),
        ('#include "jp_native_window_tearing.inc"',
         '#include "jp_native_window_tearing.inc"\n#include "jp_native_window_waitable.inc"'),
        ('int visible,int tearing,struct jp_window **out,',
         'int visible,int tearing,int waitable,struct jp_window **out,'),
        ('w->swap_flags = desc.Flags;',
         'if (waitable) desc.Flags |= DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT;\n'
         '    w->swap_flags = desc.Flags;'),
        ('w->width=width;w->height=height;++g->window_refs;',
         'if (waitable) { hr = open_frame_wait_handle(w); if (FAILED(hr)) goto done; }\n'
         '    w->width=width;w->height=height;++g->window_refs;'),
        ('window_open_mode(g, width, height, visible, 0, out, failure)',
         'window_open_mode(g, width, height, visible, 0, 0, out, failure)'),
        ('window_open_mode(g, width, height, visible, 1, out, failure)',
         'window_open_mode(g, width, height, visible, 1, 0, out, failure)'),
        ('void jp_window_close(struct jp_window *w)', ENTRY_POINTS + '\nvoid jp_window_close(struct jp_window *w)'),
        ('struct jp_gpu *g=w->gpu;if(w->swap)',
         'struct jp_gpu *g=w->gpu;if(w->frame_wait)CloseHandle(w->frame_wait);if(w->swap)'),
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
    assert 'window_statistics_base_sha256' in proof
    previous = baseline / 'authored_GPU_window_statistics.c'
    assert sha(previous) == proof['generated_authored_source_sha256']
    assert sha(Path(proof['frames_DLL'])) == proof['frames_DLL_sha256']
    hashes = dict(proof['authored_source_sha256'])
    for name, checksum in hashes.items():
        assert sha(workspace / name) == checksum, name
    for name, checksum in proof['existing_objects_sha256'].items():
        assert sha(Path(name)) == checksum, name

    native = workspace / 'outputs/sonic-adventure/native'
    addition = native / 'jp_native_window_waitable.inc'
    output.mkdir()
    source = output / 'authored_GPU_window_waitable.c'
    source.write_text(configure(previous.read_text(encoding='utf-8')), encoding='utf-8', newline='\n')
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

    for path in (addition, native / 'jp_native_window_waitable.h', Path(__file__).resolve()):
        hashes[path.relative_to(workspace).as_posix()] = sha(path)
    result = dict(proof, commands=commands, DLL=str(dll), DLL_sha256=sha(dll),
                  authored_source_sha256=hashes, generated_authored_source_sha256=sha(source),
                  production_object_sha256=sha(obj), window_waitable_base_sha256=sha(manifest))
    (output / 'build_verification.json').write_text(json.dumps(result, indent=2) + '\n')
    print('Optional waitable swapchain compiled')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'baseline', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    build(args.workspace.resolve(), args.baseline.resolve(), args.output.resolve())
