"""Build an opt-in tearing-capable DXGI window without changing the default."""

import argparse
import json
from pathlib import Path
import subprocess

from build_native_aspect_window import sha


WRAPPERS = """
int jp_window_open(struct jp_gpu *g,unsigned width,unsigned height,int visible,
                   struct jp_window **out,struct jp_gpu_failure *failure)
{
    return window_open_mode(g, width, height, visible, 0, out, failure);
}

int jp_window_open_tearing(struct jp_gpu *g,unsigned width,unsigned height,int visible,
                           struct jp_window **out,struct jp_gpu_failure *failure)
{
    return window_open_mode(g, width, height, visible, 1, out, failure);
}

int jp_window_tearing_enabled(struct jp_window *window)
{
    if (!valid_window(window)) return -1;
    return (window->swap_flags & DXGI_SWAP_CHAIN_FLAG_ALLOW_TEARING) != 0;
}
"""


def configure(source):
    changes = (
        ('unsigned width,height,closed;DWORD thread;uint64_t presented;\n};',
         'unsigned width,height,closed;DWORD thread;uint64_t presented;UINT swap_flags;\n};\n'
         '#include "jp_native_window_tearing.inc"'),
        ('int jp_window_open(struct jp_gpu *g,unsigned width,unsigned height,int visible,',
         'static int window_open_mode(struct jp_gpu *g,unsigned width,unsigned height,int visible,int tearing,'),
        ('hr=IDXGIFactory_CreateSwapChain(factory,(IUnknown *)g->device,&desc,&w->swap);',
         'desc.Flags = tearing ? supported_tearing_flag(factory) : 0;\n'
         '    w->swap_flags = desc.Flags;\n'
         '    hr=IDXGIFactory_CreateSwapChain(factory,(IUnknown *)g->device,&desc,&w->swap);'),
        ('void jp_window_close(struct jp_window *w)', WRAPPERS + '\nvoid jp_window_close(struct jp_window *w)'),
        ('IDXGISwapChain_ResizeBuffers(w->swap,2,width,height,DXGI_FORMAT_R8G8B8A8_UNORM,0)',
         'IDXGISwapChain_ResizeBuffers(w->swap,2,width,height,DXGI_FORMAT_R8G8B8A8_UNORM,w->swap_flags)'),
        ('IDXGISwapChain_Present(w->swap,interval,0)',
         'IDXGISwapChain_Present(w->swap,interval,tearing_present_flag(w, interval))'),
        ('IDXGISwapChain_Present(window->swap, 0, DXGI_PRESENT_DO_NOT_WAIT)',
         'IDXGISwapChain_Present(window->swap, 0, DXGI_PRESENT_DO_NOT_WAIT | tearing_present_flag(window, 0))'),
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
    assert 'window_route_base_sha256' in proof
    prior_source = baseline / 'authored_GPU_window_route.c'
    assert sha(prior_source) == proof['generated_authored_source_sha256']
    assert sha(Path(proof['frames_DLL'])) == proof['frames_DLL_sha256']
    hashes = dict(proof['authored_source_sha256'])
    for name, checksum in hashes.items():
        assert sha(workspace / name) == checksum, name
    for name, checksum in proof['existing_objects_sha256'].items():
        assert sha(Path(name)) == checksum, name

    output.mkdir()
    source = output / 'authored_GPU_window_tearing.c'
    source.write_text(configure(prior_source.read_text(encoding='utf-8')), encoding='utf-8', newline='\n')
    obj, dll = output / 'gpu_window.obj', output / 'jp_native_window.dll'
    replacements = {str(prior_source): str(source), str(baseline / obj.name): str(obj),
                    proof['DLL']: str(dll)}
    commands = [[replacements.get(arg, arg) for arg in cmd] for cmd in proof['commands']]
    assert str(source) in commands[0] and str(obj) in commands[1] and str(dll) in commands[1]
    for index, command in enumerate(commands):
        assert sha(Path(command[0])) == proof['compiler_sha256']
        result = subprocess.run(command, cwd=workspace, capture_output=True)
        log = result.stdout + result.stderr
        (output / f'build_{index}.txt').write_bytes(log)
        assert result.returncode == 0 and not log, log.decode(errors='replace')

    native = workspace / 'outputs/sonic-adventure/native'
    for path in (native / 'jp_native_window_tearing.inc', native / 'jp_native_window_tearing.h',
                 Path(__file__).resolve()):
        hashes[path.relative_to(workspace).as_posix()] = sha(path)
    result = dict(proof, commands=commands, DLL=str(dll), DLL_sha256=sha(dll),
                  authored_source_sha256=hashes, generated_authored_source_sha256=sha(source),
                  production_object_sha256=sha(obj), window_tearing_base_sha256=sha(manifest))
    (output / 'build_verification.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print('Optional tearing mode compiled')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'baseline', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    build(args.workspace.resolve(), args.baseline.resolve(), args.output.resolve())
