"""Build a native provider-backed original movie entry; all combined DLLs stay private."""

import argparse
import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

from build_native_texture_runtime import function
from native_movie_plan import PIN


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def build(r, u, base, d):
    r, u, base, d = [p.resolve() for p in (r, u, base, d)]
    assert not d.exists() and d.is_relative_to(r / 'work/sonic-adventure')
    b = json.loads((base / 'build_verification.json').read_text())
    p = r / 'outputs/sonic-adventure'
    inputs = {}

    def original(relative):
        raw = (u / relative).read_bytes()
        assert raw == subprocess.check_output(['git', '-C', str(u), 'show', PIN + ':' + relative])
        inputs[relative] = hashlib.sha256(raw).hexdigest()
        return raw

    movie = original('src/progress/movie.c')
    body = function(movie, 'movie_play')
    adapted = body.replace(b'int movie_play(int list)', b'int jp_movie_shell(int list)')
    old = (b'    loader_read_file("MOVIE.BIN", MOVIE_LOAD);\n'
           b'    syCacheICI();\n    result = movie_entry(list);\n    cache_ram_restore();')
    assert adapted.count(old) == 1
    adapted = adapted.replace(old, b'    result = jp_movie_invoke(list);')
    assert adapted.count(b'njWaitVSync();') == 1
    adapted = adapted.replace(b'njWaitVSync();', b'frame_wait();')
    poll = function(original('src/system/loader.c'), 'loader_poll_drive')
    d.mkdir()
    include = d / 'include'
    for relative, old_decl, new_decl in (
        ('main.h', b'extern Bool loader_error_flag;', b'extern __declspec(dllimport) Bool loader_error_flag;'),
        ('save/card.h', b'extern int card_saving;', b'extern __declspec(dllimport) int card_saving;'),
        ('progress/movie.h', b'extern int movie_request;', b'extern __declspec(dllimport) int movie_request;')):
        raw = original('src/' + relative)
        assert raw.count(old_decl) == 1
        target = include / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw.replace(old_decl, new_decl))
    source = d / 'external_movie_entry.c'
    prefix = b'''#include <ninja.h>
#include <shinobi.h>
#include "main.h"
#include "save/card.h"
#include "progress/movie.h"
#include "sound/stream.h"
#include "draw/model.h"
#include "system/frame.h"
#include "system/loader.h"
#include "system/sbinit.h"
int jp_movie_invoke(int list);
'''
    source.write_bytes(prefix + poll + adapted)
    compiler = p / 'analysis/jp_native_game_mode_link_frontier.json'
    prior = json.loads(compiler.read_text())
    common = prior['compile_command'][:prior['compile_command'].index('-c')]
    common = [v for v in common if v != '-Wno-return-mismatch']
    common.insert(1, '-I' + str(include))
    common.insert(1, '-I' + str(p / 'native'))
    log = []

    def run(command):
        response = d / ('command-' + str(len(log)) + '.rsp')
        response.write_text('\n'.join(json.dumps(arg) for arg in command[1:]), encoding='utf-8')
        result = subprocess.run([command[0], '@' + str(response)], capture_output=True)
        (d / ('command-' + str(len(log)) + '.log')).write_bytes(result.stdout + result.stderr)
        log.append(dict(command=command, exit_code=result.returncode))
        if result.returncode:
            raise RuntimeError((result.stdout + result.stderr).decode(errors='replace'))

    obj = d / 'external_movie_entry.obj'
    run(common + ['-c', str(source), '-o', str(obj)])
    native = d / 'movie_owner.obj'
    run(common + ['-c', str(p / 'native/jp_native_movie.c'), '-o', str(native)])
    libraries = []
    for key in ('frames_DLL', 'game_sound_DLL', 'present_DLL', 'System_DLL',
                'GDFS_DLL', 'authored_exit_DLL', 'game_init_DLL'):
        path = Path(b[key])
        assert sha(path) == b[key + '_sha256']
        origin = Path(b['stage_owner_repair']['runtime_bundle'][path.name]['source'])
        library = origin.with_suffix('.lib')
        assert library.is_file(), library
        libraries.append(str(library))
    dll = d / 'jp_native_movie.dll'
    run([common[0], '-shared', '-fuse-ld=lld', str(obj), str(native), *libraries,
         '-Wl,kernel32.lib', '-Wl,/export:loader_poll_drive', '-o', str(dll)])
    bundle = d / 'runtime-bundle'
    shutil.copytree(Path(b['frames_DLL']).parent, bundle)
    shutil.copyfile(dll, bundle / dll.name)
    out = copy.deepcopy(b)
    for key, value in b.items():
        if (key == 'DLL' or key.endswith('_DLL')) and isinstance(value, str) and value.endswith('.dll'):
            target = bundle / Path(value).name
            assert sha(target) == b[key + '_sha256'], key
            out[key] = str(target)
    out['movie_DLL'], out['movie_DLL_sha256'] = str(bundle / dll.name), sha(dll)
    report = dict(original_source_sha256=inputs,
                  original_movie_body_sha256=hashlib.sha256(body).hexdigest(),
                  adapted_movie_body_sha256=hashlib.sha256(adapted).hexdigest(),
                  original_drive_poll_body_unchanged=True,
                  authored_source_sha256={n: sha(p / n) for n in
                                          ('native/jp_native_movie.c', 'native/jp_native_movie.h',
                                           'jp_port_tools/build_native_movie_entry.py')},
                  commands=log, movie_DLL_sha256=sha(dll), runtime_verified=False,
                  private_only=True, playable=False, overall_completion_percent=10,
                  adaptations=['SH-4 overlay/cache operations replaced by checked host callback.',
                               'Original njWaitVSync call uses native frame_wait.',
                               'Movie request, loader error and card-saving fields import existing owners.'])
    out['movie_entry_build'] = report
    (d / 'build_verification.json').write_text(json.dumps(out, indent=2) + '\n')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'upstream', 'baseline', 'output', 'report'):
        parser.add_argument('--' + name, type=Path, required=True)
    a = parser.parse_args()
    report = build(a.workspace, a.upstream, a.baseline, a.output)
    with a.report.open('x') as stream:
        json.dump(report, stream, indent=2)
        stream.write('\n')
    print('Native movie entry and original drive polling linked; runtime checks pending.')
