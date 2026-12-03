"""Qualify the pinned original story enable/disable/query owner privately."""

import argparse
import ctypes as C
import hashlib
import json
from pathlib import Path
import re
import subprocess

from build_native_texture_runtime import function
from native_movie_plan import PIN


def build(upstream, compiler, output, workspace):
    output = output.resolve()
    if output.exists() or not output.is_relative_to((workspace / 'work/sonic-adventure').resolve()):
        raise ValueError('Choose a new private work directory.')
    relative = 'src/progress/progress.c'
    raw = (upstream / relative).read_bytes()
    assert raw == subprocess.check_output(['git', '-C', str(upstream), 'show', PIN + ':' + relative])
    declaration, = re.findall(rb'^static Bool story_enabled = TRUE;', raw, re.M)
    names = ('story_enable', 'story_disable', 'story_is_enabled')
    bodies = {name: function(raw, name) for name in names}
    source = b'typedef int Bool;\n#define TRUE 1\n#define FALSE 0\n' + declaration + b'\n'
    source += b'\n'.join(b'__declspec(dllexport) ' + body for body in bodies.values())
    output.mkdir(parents=True)
    external = output / 'external_story_switch.c'
    external.write_bytes(source)
    obj, dll = output / 'story_switch.obj', output / 'story_switch.dll'
    command = [str(compiler), '--target=x86_64-pc-windows-msvc', '-std=c17', '-O2',
               '-Wall', '-Wextra', '-Werror', '-c', str(external), '-o', str(obj)]
    link = [str(compiler.with_name('lld-link.exe')), '/dll', '/noentry', '/nodefaultlib',
            '/out:' + str(dll), str(obj)]
    subprocess.run(command, check=True)
    subprocess.run(link, check=True)
    library = C.CDLL(str(dll))
    for name in names:
        getattr(library, name).argtypes = []
        getattr(library, name).restype = C.c_int if name == 'story_is_enabled' else None
    observations = [library.story_is_enabled()]
    for name in ('story_disable', 'story_disable', 'story_enable', 'story_enable', 'story_disable'):
        getattr(library, name)()
        observations.append(library.story_is_enabled())
    assert observations == [1, 0, 0, 1, 1, 0]
    sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    return dict(upstream_commit=PIN, source_sha256=hashlib.sha256(raw).hexdigest(),
                original_body_sha256={name: hashlib.sha256(body).hexdigest() for name, body in bodies.items()},
                original_bodies_unchanged_except_export_annotation=True,
                one_original_private_flag=True, observations=observations, checks=6,
                compile_command=command, link_command=link, dll_sha256=sha(dll),
                builder_sha256=sha(Path(__file__)), runtime_verified=True,
                game_runtime_integrated=False, private_only=True, playable=False,
                overall_completion_percent=10,
                integration_requirement='All future story routines must use this same flag owner; do not compile duplicate private flags.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('upstream', 'compiler', 'output', 'workspace', 'report'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    result = build(args.upstream, args.compiler, args.output, args.workspace)
    with args.report.open('x') as stream:
        json.dump(result, stream, indent=2)
        stream.write('\n')
    print('Original story switch: initial enabled state, disable/enable and repeated calls verified.')
