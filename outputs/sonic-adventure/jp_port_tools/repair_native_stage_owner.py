"""Bind stage helpers to the existing frame-owned stage field; retain private builds."""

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


def build(workspace, upstream, baseline, output):
    r, u, base, d = [p.resolve() for p in (workspace, upstream, baseline, output)]
    if d.exists() or not d.is_relative_to(r / 'work/sonic-adventure'):
        raise ValueError('Choose a new private work directory.')
    b = json.loads((base / 'build_verification.json').read_text())
    assert sha(b['frames_DLL']) == b['frames_DLL_sha256']
    assert sha(b['game_sound_DLL']) == b['game_sound_DLL_sha256']
    commands = [row['command'] for row in b['commands']]
    sound_link = next(c for c in commands if '-shared' in c and
                      c[-1].endswith('jp_native_game_sound.dll') and Path(c[-1]).is_file()
                      and sha(c[-1]) == sha(b['game_sound_DLL']))
    objects = [Path(n) for n in sound_link if n.endswith('game_sdk.obj')]
    assert len(objects) == 1
    old_object = objects[0]
    compile_command = next(c for c in commands if '-c' in c and c[-1] == str(old_object))
    original_source = Path(compile_command[compile_command.index('-c') + 1])
    raw = original_source.read_bytes()
    declaration = b'Sint16 stage_current;'
    assert raw.count(declaration) == 1
    stage = (u / 'src/stage/stage.c').read_bytes()
    assert stage == subprocess.check_output(['git', '-C', str(u), 'show', PIN + ':src/stage/stage.c'])
    names = ['stage_keep_previous', 'stage_set_stage_act', 'stage_get_stage_act',
             'stage_get_previous_stage_act', 'stage_set_next_stage_act', 'stage_get_next_stage_act']
    for name in names:
        assert function(raw, name) == function(stage, name), name
    header = (u / 'src/stage/stage.h').read_bytes()
    assert header == subprocess.check_output(['git', '-C', str(u), 'show', PIN + ':src/stage/stage.h'])
    assert header.count(b'extern Sint16 stage_current;') == 1
    d.mkdir()
    include = d / 'include/stage'
    include.mkdir(parents=True)
    (include / 'stage.h').write_bytes(header.replace(b'extern Sint16 stage_current;',
                                                    b'extern __declspec(dllimport) Sint16 stage_current;'))
    source = d / 'external_game_sound_shared_stage.c'
    source.write_bytes(raw.replace(declaration, b'extern __declspec(dllimport) Sint16 stage_current;'))
    log = []

    def run(command):
        response = d / ('command-' + str(len(log)) + '.rsp')
        response.write_text('\n'.join(json.dumps(arg) for arg in command[1:]), encoding='utf-8')
        result = subprocess.run([command[0], '@' + str(response)], capture_output=True)
        (d / ('command-' + str(len(log)) + '.log')).write_bytes(result.stdout + result.stderr)
        log.append(dict(command=command, exit_code=result.returncode))
        if result.returncode:
            raise RuntimeError((result.stdout + result.stderr).decode(errors='replace'))

    obj = d / 'game_sdk_shared_stage.obj'
    c = list(compile_command)
    c.insert(1, '-I' + str(d / 'include'))
    c[c.index('-c') + 1], c[-1] = str(source), str(obj)
    run(c)
    sound = d / 'jp_native_game_sound.dll'
    c = list(sound_link)
    c[c.index(str(old_object))], c[-1] = str(obj), str(sound)
    # The descriptor remains jp_native_frames.dll; the runtime bundle selects its revision.
    c += [str(Path(b['frames_DLL']).with_suffix('.lib'))]
    for index, word in enumerate(c):
        if word == '/export:stage_current,DATA':
            c[index] = '/export:stage_current=jp_native_frames.stage_current,DATA'
        elif word == '-Wl,/export:stage_current':
            c[index] = '-Wl,/export:stage_current=jp_native_frames.stage_current'
    assert any('stage_current=jp_native_frames.stage_current' in word for word in c)
    run(c)
    frame = d / 'jp_native_frames.dll'
    c = list(b['menu_entry_build_commands'][-1])
    c[c.index('-o') + 1] = str(frame)
    prior_libs = [i for i, word in enumerate(c) if word.endswith('jp_native_game_sound.lib')]
    assert prior_libs
    for index in prior_libs:
        c[index] = str(sound.with_suffix('.lib'))
    c += ['-Xlinker', '/export:act_current=jp_native_game_sound.act_current,DATA']
    run(c)
    # Keep all baseline dependencies together; override them with the selected manifest revisions.
    bundle = d / 'runtime-bundle'
    bundle.mkdir()
    copied = {}

    def stage_dll(path):
        target = bundle / Path(path).name
        shutil.copyfile(path, target)
        copied[target.name] = dict(source=str(path), sha256=sha(path))

    for path in Path(b['game_sound_DLL']).parent.glob('*.dll'):
        stage_dll(path)
    out = copy.deepcopy(b)
    replacements = dict(frames_DLL=frame, game_sound_DLL=sound)
    replacement_names = {Path(b[key]).name: path for key, path in replacements.items()}
    selected_names = {}
    for key, value in b.items():
        if (key == 'DLL' or key.endswith('_DLL')) and isinstance(value, str) and value.endswith('.dll'):
            if key + '_sha256' in b:
                assert sha(value) == b[key + '_sha256'], key
            path = replacement_names.get(Path(value).name, Path(value))
            digest = sha(path)
            assert selected_names.get(path.name, digest) == digest, 'Conflicting runtime DLL revisions: ' + path.name
            selected_names[path.name] = digest
            stage_dll(path)
            out[key] = str(bundle / path.name)
            out[key + '_sha256'] = sha(path)
    report = dict(status='stage_owner_rebound_build_only', runtime_verified=False, playable=False,
                  overall_completion_percent=10, stage_owner='jp_native_frames.stage_current',
                  act_owner='jp_native_game_sound.act_current', original_stage_helper_bodies_unchanged=True,
                  original_generated_source_sha256=sha(original_source), original_object_sha256=sha(old_object),
                  source_sha256=sha(source), builder_sha256=sha(__file__), commands=log,
                  runtime_bundle=copied, baseline_sha256=sha(base / 'build_verification.json'))
    out['stage_owner_repair'] = report
    (d / 'build_verification.json').write_text(json.dumps(out, indent=2) + '\n')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'upstream', 'baseline', 'output', 'report'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    result = build(args.workspace, args.upstream, args.baseline, args.output)
    with args.report.open('x') as stream:
        json.dump(result, stream, indent=2)
        stream.write('\n')
    print('Stage owner repaired and private runtime bundle linked; runtime checks pending.')
