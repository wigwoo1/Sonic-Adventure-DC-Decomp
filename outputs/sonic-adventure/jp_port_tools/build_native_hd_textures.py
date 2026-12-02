"""Add optional authored HD replacements to the texture quality renderer."""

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
    assert 'texture_quality_base_sha256' in proof
    previous = baseline / 'authored_GPU_texture_quality.c'
    assert sha(previous) == proof['generated_authored_source_sha256']
    for name, checksum in proof['authored_source_sha256'].items():
        assert sha(workspace / name) == checksum, name
    for name, checksum in proof['existing_objects_sha256'].items():
        assert sha(Path(name)) == checksum, name
    for command in proof['commands']:
        assert sha(Path(command[0])) == proof['compiler_sha256']
    assert sha(Path(proof['frames_DLL'])) == proof['frames_DLL_sha256']

    raw = previous.read_text(encoding='utf-8')
    originals = '''    HRESULT hr=quality_texture_pixels(cfg,tsp,tcw,src,bytes,
        g->quality_percent ? g->quality_percent : 100,cost,code,&desc,data,&pixels,&decoded,&uploaded);'''
    replacements = {
        '#include "jp_native_gpu.h"': '#include "jp_native_gpu.h"\n#include "jp_native_hd_textures.h"',
        '    unsigned quality_percent;uint64_t quality_upload_texels;':
            '    unsigned quality_percent;uint64_t quality_upload_texels;\n'
            '    const struct jp_hd_texture *hd_textures;size_t hd_count;uint32_t hd_uploads;',
        '#include "jp_native_texture_quality.inc"': '#include "jp_native_texture_quality.inc"\n'
            '#include "jp_native_hd_texture_pixels.inc"',
        'D3D11_SUBRESOURCE_DATA data[11];': 'D3D11_SUBRESOURCE_DATA data[D3D11_REQ_MIP_LEVELS];',
        originals: '''    const struct jp_hd_texture *hd=find_hd_texture(g,tcw&0x1fffff);
    const unsigned percent=g->quality_percent ? g->quality_percent : 100;
    HRESULT hr=hd ? hd_texture_pixels(cfg,tsp,tcw,bytes,hd,percent,cost,code,&desc,data,&pixels,&uploaded) :
        quality_texture_pixels(cfg,tsp,tcw,src,bytes,percent,cost,code,&desc,data,&pixels,&decoded,&uploaded);''',
        'g->quality_upload_texels+=uploaded;': 'g->quality_upload_texels+=uploaded;if(hd)++g->hd_uploads;',
    }
    for old, new in replacements.items():
        assert raw.count(old) == 1, old
        raw = raw.replace(old, new)

    extension = native / 'jp_native_hd_textures_extension.c'
    output.mkdir()
    combined = output / 'authored_GPU_hd_textures.c'
    combined.write_text(raw + '\n' + extension.read_text(encoding='utf-8'), encoding='utf-8')
    obj, dll = output / 'gpu_window.obj', output / 'jp_native_window.dll'
    paths = {str(previous): str(combined), str(baseline / obj.name): str(obj), proof['DLL']: str(dll)}
    commands = [[paths.get(arg, arg) for arg in command] for command in proof['commands']]
    assert str(combined) in commands[0] and str(obj) in commands[1] and str(dll) in commands[1]
    for index, command in enumerate(commands):
        result = subprocess.run(command, capture_output=True)
        log = result.stdout + result.stderr
        (output / f'build_{index}.txt').write_bytes(log)
        assert result.returncode == 0 and not log, log.decode(errors='replace')

    hashes = dict(proof['authored_source_sha256'])
    for path in (extension, native / 'jp_native_hd_textures.h', native / 'jp_native_hd_texture_pixels.inc',
                 Path(__file__).resolve()):
        hashes[path.relative_to(workspace).as_posix()] = sha(path)
    report = dict(proof, commands=commands, DLL=str(dll), DLL_sha256=sha(dll),
                  authored_source_sha256=hashes, generated_authored_source_sha256=sha(combined),
                  production_object_sha256=sha(obj), hd_textures_base_sha256=sha(manifest))
    (output / 'build_verification.json').write_text(json.dumps(report, indent=2) + '\n')
    print('HD replacement renderer compiled')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'baseline', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    build(args.workspace.resolve(), args.baseline.resolve(), args.output.resolve())
