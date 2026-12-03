"""Extend existing fade/time owners with original dispatcher-tail routines.

Generated source, retail data slices and combined libraries remain private.
"""

import argparse
import copy
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess

from build_native_texture_runtime import function
from native_movie_plan import PIN


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def build(r, u, base, binary_path, d):
    r, u, base, binary_path, d = [x.resolve() for x in (r, u, base, binary_path, d)]
    assert not d.exists() and d.is_relative_to(r / 'work/sonic-adventure')
    p = r / 'outputs/sonic-adventure'
    b = json.loads((base / 'build_verification.json').read_text())
    proof = json.loads((r / 'work/sonic-adventure/japanese_v1007_full_matching_verification.json').read_text())
    expected = next(row['sha256'] for row in proof['images'] if row['image'] == '1st_read')
    assert sha(binary_path) == expected
    binary = binary_path.read_bytes()
    inputs = {}

    def original(relative):
        raw = (u / relative).read_bytes()
        assert raw == subprocess.check_output(['git', '-C', str(u), 'show', PIN + ':' + relative])
        inputs[relative] = hashlib.sha256(raw).hexdigest()
        return raw

    symbols = {n.decode(): int(a, 16) for a, n in re.findall(
        rb'^(0x[0-9a-fA-F]+)\s+(\S+)', original('config/1st_read/symbols.txt'), re.M)}

    def data(name, size):
        offset = symbols[name] - 0x8c010000
        assert 0 <= offset <= len(binary) - size
        return binary[offset:offset + size]

    points = struct.unpack('<8f', data('cover_points', 32))
    colors = struct.unpack('<4I', data('cover_colors', 16))
    quad = struct.unpack('<4I', data('cover_quad', 16))
    assert quad == (symbols['cover_points'], symbols['cover_colors'], 0, 4)
    fade = original('src/draw/fade.c')
    bodies = {n: function(fade, n) for n in ('fade_set_cover', 'fade_get_cover', 'fade_draw_cover')}
    time_body = function(original('src/hud/hud.c'), 'play_time_count')
    d.mkdir()
    source = d / 'external_cover.c'
    declarations = ('#include <ninja.h>\nstatic NJS_COLOR fade_cover;\n'
                    'static NJS_POINT2 cover_points[4] = {' +
                    ','.join('{' + repr(points[i]) + 'F,' + repr(points[i + 1]) + 'F}'
                             for i in range(0, 8, 2)) + '};\n'
                    'static NJS_COLOR cover_colors[4] = {' +
                    ','.join('{.color=' + hex(value) + 'U}' for value in colors) + '};\n'
                    'static NJS_POINT2COL cover_quad = {cover_points,cover_colors,0,4};\n')
    source.write_bytes(declarations.encode() + b'\n'.join(bodies.values()))
    time_source = d / 'external_play_time_count.c'
    time_source.write_bytes(b'#include <ninja.h>\n#include "stage/stage.h"\n'
                            b'#include "system/frame.h"\n' + time_body)
    prior = json.loads((p / 'analysis/jp_native_game_mode_link_frontier.json').read_text())
    common = prior['compile_command'][:prior['compile_command'].index('-c')]
    common = [x for x in common if x != '-Wno-return-mismatch']
    log = []

    def run(command):
        index = len(log)
        response = d / ('command-' + str(index) + '.rsp')
        response.write_text('\n'.join(json.dumps(word) for word in command[1:]), encoding='utf-8')
        result = subprocess.run([command[0], '@' + str(response)], capture_output=True)
        (d / ('command-' + str(index) + '.log')).write_bytes(result.stdout + result.stderr)
        log.append(dict(command=command, exit_code=result.returncode))
        if result.returncode:
            raise RuntimeError((result.stdout + result.stderr).decode(errors='replace'))

    cover_obj, time_obj = d / 'cover.obj', d / 'play_time_count.obj'
    run(common + ['-c', str(source), '-o', str(cover_obj)])
    run(common + ['-c', str(time_source), '-o', str(time_obj)])
    frame, logo = d / 'jp_native_frames.dll', d / 'jp_native_logo_start.dll'
    frame_link = list(b['stage_owner_repair']['commands'][-1]['command'])
    frame_link[frame_link.index('-o') + 1] = str(frame)
    frame_link += [str(time_obj), '-Wl,/export:play_time_count']
    run(frame_link)
    logo_link = next(list(row['command']) for row in b['commands'] if
                     '-shared' in row.get('command', []) and row['command'][-1].endswith('jp_native_logo_start.dll')
                     and Path(row['command'][-1]).is_file() and sha(row['command'][-1]) == sha(b['DLL']))
    old_cover = [i for i, word in enumerate(logo_link) if word.endswith('cover.obj')]
    assert len(old_cover) == 1
    logo_link[old_cover[0]] = str(cover_obj)
    logo_link[logo_link.index('-o') + 1] = str(logo)
    logo_link += [str(frame.with_suffix('.lib')), '-Wl,/export:fade_draw_cover']
    run(logo_link)
    bundle = d / 'runtime-bundle'
    shutil.copytree(Path(b['frames_DLL']).parent, bundle)
    shutil.copyfile(frame, bundle / frame.name)
    shutil.copyfile(logo, bundle / logo.name)
    out = copy.deepcopy(b)
    for key, value in b.items():
        if (key == 'DLL' or key.endswith('_DLL')) and isinstance(value, str) and value.endswith('.dll'):
            target = bundle / Path(value).name
            out[key], out[key + '_sha256'] = str(target), sha(target)
    report = dict(upstream_commit=PIN, source_sha256=inputs, binary_sha256=expected,
                  binary_data_sha256={n: hashlib.sha256(data(n, size)).hexdigest()
                                      for n, size in [('cover_points', 32), ('cover_colors', 16), ('cover_quad', 16)]},
                  original_body_sha256={n: hashlib.sha256(raw).hexdigest()
                                        for n, raw in dict(bodies, play_time_count=time_body).items()},
                  original_bodies_unchanged=True, quad_pointers_relocated_to_native_arrays=True,
                  commands=log, runtime_verified=False, private_only=True, playable=False,
                  overall_completion_percent=10, builder_sha256=sha(__file__),
                  generated_source_sha256={source.name: sha(source), time_source.name: sha(time_source)})
    out['dispatcher_tail_build'] = report
    (d / 'build_verification.json').write_text(json.dumps(out, indent=2) + '\n')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'upstream', 'baseline', 'binary', 'output', 'report'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    report = build(args.workspace, args.upstream, args.baseline, args.binary, args.output)
    with args.report.open('x') as stream:
        json.dump(report, stream, indent=2)
        stream.write('\n')
    print('Original fade-cover and play-time tail linked into existing owners.')
