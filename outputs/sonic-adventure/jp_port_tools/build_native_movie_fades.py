"""Build the pinned original movie fade calculations for isolated host qualification.

Generated external source and its DLL remain private. This is not a movie decoder.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

from build_native_texture_runtime import function
from native_movie_plan import read_plan


def build(upstream, compiler, output, workspace):
    output = output.resolve()
    if not output.is_relative_to((workspace / 'work/sonic-adventure').resolve()) or output.exists():
        raise ValueError('Choose a new private work directory.')
    plan = read_plan(upstream)
    raw = (upstream / 'modules/movie/movie.c').read_bytes()
    constants = []
    for name in ('FADE_OUT_ONLY', 'FADE_FULL', 'FADE_HALF', 'FADE_IN_TIME',
                 'FADE_OUT_FRAMES', 'SKIP_FRAMES', 'VOLUME_STEP', 'VOLUME_LEAST',
                 'LIST_OPENING', 'LIST_CAST', 'BRIGHT'):
        match, = re.findall(rb'^#define ' + name.encode() + rb'[^\r\n]*', raw, re.M)
        constants.append(match)
    state, = re.findall(rb'enum fade_state \{.*?\};', raw, re.S)
    bodies = {n: function(raw, n) for n in ('movie_fade_start', 'movie_fade_step')}
    shim = b'''
typedef int Bool;
#define TRUE 1
#define CAST_SOLID (-1)
struct movie { const char *file; int fade, fade_frame; };
static struct movie movies[1];
static int movie_current, movie_player, movie_ncount, movie_tscale;
static int movie_time, movie_frame, movie_fade_frame, movie_skipped, cast_fade;
static enum fade_state movie_fade_state;
static int brightness, volume;
static void mwPlySetBright(int player, int value) { (void)player; brightness=value; }
static void mwPlySetOutVol(int player, int value) { (void)player; volume=value; }
static void mwPlyGetTime(int player, int *count, int *scale)
{ (void)player; *count=movie_ncount; *scale=movie_tscale; }
'''
    wrapper = b'''
__declspec(dllexport) int jp_movie_fade_begin(int fade, int frame)
{
    if(fade<0 || fade>2 || frame<0) return -1;
    movies[0].fade=fade; movies[0].fade_frame=frame;
    movie_current=movie_player=movie_ncount=movie_frame=movie_fade_frame=0;
    movie_tscale=100; brightness=192; volume=0;
    movie_fade_start(); return 0;
}
__declspec(dllexport) int jp_movie_fade_tick(int list, int frame, int hundredths, int skip)
{
    if(list<0 || list>8 || frame<0 || hundredths<0) return -1;
    movie_frame=frame; movie_ncount=hundredths; movie_tscale=100;
    if(skip && list==LIST_OPENING) {
        if(movie_fade_state==FADE_IN) movie_skipped=TRUE;
        else if(movie_fade_state==FADE_DONE) return 1;
        else if(movie_fade_state==FADE_PLAY) movie_fade_state=FADE_SKIP;
    }
    return movie_fade_step(list);
}
__declspec(dllexport) int jp_movie_fade_brightness(void) { return brightness; }
__declspec(dllexport) int jp_movie_fade_volume(void) { return volume; }
__declspec(dllexport) int jp_movie_fade_state(void) { return movie_fade_state; }
__declspec(dllexport) int jp_movie_fade_cast(void) { return cast_fade; }
'''
    output.mkdir(parents=True)
    source = output / 'external_movie_fades.c'
    source.write_bytes(b'\n'.join(constants) + b'\n' + state + shim + b'\n'.join(bodies.values()) + wrapper)
    obj, dll = output / 'movie_fades.obj', output / 'movie_fades.dll'
    compile_command = [str(compiler), '--target=x86_64-pc-windows-msvc', '-std=c17',
                       '-O2', '-Wall', '-Wextra', '-Werror', '-Wno-switch',
                       '-c', str(source), '-o', str(obj)]
    subprocess.run(compile_command, check=True)
    link_command = [str(compiler.with_name('lld-link.exe')), '/dll', '/noentry',
                    '/nodefaultlib', '/out:' + str(dll), str(obj)]
    subprocess.run(link_command, check=True)
    sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    report = dict(upstream_commit=plan['upstream_commit'], source_sha256=plan['source_sha256'],
                  original_body_sha256={n: hashlib.sha256(b).hexdigest() for n, b in bodies.items()},
                  original_fade_bodies_unchanged=True, compile_command=compile_command,
                  link_command=link_command, dll_sha256=sha(dll), builder_sha256=sha(Path(__file__)),
                  warning_exception='Original FADE_DONE deliberately has no switch arm.',
                  private_only=True, playable=False, runtime_verified=False)
    (output / 'build_verification.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('upstream', 'compiler', 'output', 'workspace'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.upstream, args.compiler, args.output, args.workspace), indent=2))
