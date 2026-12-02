"""Add opt-in scene texture quality to the verified authored scaled renderer."""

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
    assert 'scale_base_manifest_sha256' in proof
    previous = baseline / 'authored_GPU_scaled_window.c'
    assert sha(previous) == proof['generated_authored_source_sha256']
    for name, checksum in proof['authored_source_sha256'].items():
        assert sha(workspace / name) == checksum, name
    for name, checksum in proof['existing_objects_sha256'].items():
        assert sha(Path(name)) == checksum, name
    assert sha(Path(proof['frames_DLL'])) == proof['frames_DLL_sha256']
    for command in proof['commands']:
        assert sha(Path(command[0])) == proof['compiler_sha256']

    native = workspace / 'outputs/sonic-adventure/native'
    extension = native / 'jp_native_texture_quality_extension.c'
    raw = previous.read_text(encoding='utf-8')
    base_marker = '    ID3D11VertexShader *scale_vs;ID3D11PixelShader *scale_ps;'
    assert raw.count(base_marker) == 1
    raw = raw.replace(base_marker, base_marker + '\n    unsigned quality_percent;uint64_t quality_upload_texels;')
    begin = raw.index('    struct jp_texel_level levels[11];')
    end = raw.index('    desc.Format=DXGI_FORMAT_R8G8B8A8_UNORM;', begin)
    raw = raw[:begin] + '''    D3D11_TEXTURE2D_DESC desc;
    D3D11_SUBRESOURCE_DATA data[11];
    ID3D11Texture2D *tex=NULL;
    unsigned char *pixels=NULL;
    size_t decoded=0,uploaded=0;
    HRESULT hr=quality_texture_pixels(cfg,tsp,tcw,src,bytes,
        g->quality_percent ? g->quality_percent : 100,cost,code,&desc,data,&pixels,&decoded,&uploaded);
    if(FAILED(hr))return hr;
''' + raw[end:]
    replacements = {
        'static HRESULT texture(': '#include "jp_native_texture_quality.inc"\nstatic HRESULT texture(',
        'sampler.MaxLOD=(float)(count-1);': 'sampler.MaxLOD=(float)(desc.MipLevels-1);',
        'report->decoded_texels+=total/4;':
            'report->decoded_texels+=decoded;g->quality_upload_texels+=uploaded;',
    }
    for old, new in replacements.items():
        assert raw.count(old) == 1, old
        raw = raw.replace(old, new)

    output.mkdir()
    combined = output / 'authored_GPU_texture_quality.c'
    combined.write_text(raw + '\n' + extension.read_text(encoding='utf-8'), encoding='utf-8')
    obj = output / 'gpu_window.obj'
    dll = output / 'jp_native_window.dll'
    paths = {str(previous): str(combined), str(baseline / obj.name): str(obj), proof['DLL']: str(dll)}
    commands = [[paths.get(arg, arg) for arg in command] for command in proof['commands']]
    assert str(combined) in commands[0] and str(obj) in commands[1] and str(dll) in commands[1]
    for index, command in enumerate(commands):
        result = subprocess.run(command, capture_output=True)
        log = result.stdout + result.stderr
        (output / f'build_{index}.txt').write_bytes(log)
        assert result.returncode == 0 and not log, log.decode(errors='replace')

    hashes = dict(proof['authored_source_sha256'])
    for path in (extension, native / 'jp_native_texture_quality.h',
                 native / 'jp_native_texture_quality.inc', Path(__file__).resolve()):
        hashes[path.relative_to(workspace).as_posix()] = sha(path)
    built = dict(proof, commands=commands, DLL=str(dll), DLL_sha256=sha(dll),
                 authored_source_sha256=hashes, generated_authored_source_sha256=sha(combined),
                 production_object_sha256=sha(obj), texture_quality_base_sha256=sha(manifest))
    (output / 'build_verification.json').write_text(json.dumps(built, indent=2) + '\n')
    print('Texture quality renderer compiled')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'baseline', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    build(args.workspace.resolve(), args.baseline.resolve(), args.output.resolve())
