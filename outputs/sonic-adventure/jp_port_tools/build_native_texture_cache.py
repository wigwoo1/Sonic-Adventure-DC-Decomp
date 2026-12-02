"""Build the opt-in immutable texture cache on the authored HD renderer."""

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
    assert 'hd_textures_base_sha256' in proof
    previous = baseline / 'authored_GPU_hd_textures.c'
    assert sha(previous) == proof['generated_authored_source_sha256']
    for name, checksum in proof['authored_source_sha256'].items():
        assert sha(workspace / name) == checksum, name
    for name, checksum in proof['existing_objects_sha256'].items():
        assert sha(Path(name)) == checksum, name
    for command in proof['commands']:
        assert sha(Path(command[0])) == proof['compiler_sha256']
    assert sha(Path(proof['frames_DLL'])) == proof['frames_DLL_sha256']

    raw = previous.read_text(encoding='utf-8')
    marker = '    HRESULT hr=hd ? hd_texture_pixels(cfg,tsp,tcw,bytes,hd,percent,cost,code,&desc,data,&pixels,&uploaded) :'
    changes = {
        '#include "jp_native_gpu.h"\n#include "jp_native_hd_textures.h"':
            '#include "jp_native_gpu.h"\n#include "jp_native_hd_textures.h"\n#include "jp_native_texture_cache.h"',
        'struct jp_gpu {': 'struct texture_cache;\nstruct jp_gpu {\n    struct texture_cache *texture_cache;',
        'void jp_gpu_close(struct jp_gpu *g)':
            'static void close_texture_cache(struct jp_gpu *gpu);\nvoid jp_gpu_close(struct jp_gpu *g)',
        'if(g->context)ID3D11DeviceContext_Release(g->context);':
            'close_texture_cache(g);\n    if(g->context)ID3D11DeviceContext_Release(g->context);',
        '#include "jp_native_hd_texture_pixels.inc"':
            '#include "jp_native_hd_texture_pixels.inc"\n#include "jp_native_texture_cache.inc"',
        marker: '''    struct texture_cache *cache=g->texture_cache;
    struct texture_cache_key key;
    const size_t before=*cost;
    const int cacheable=cache && texture_cache_key(&key,cfg,tsp,tcw,src,bytes,hd,percent);
    if(cacheable){
        struct texture_cache_entry *hit=lookup_texture(cache,&key);
        if(hit){
            if(!account(cost,hit->render_charge,1,cfg->budget)){
                *code=JP_GPU_BUDGET;
                return E_OUTOFMEMORY;
            }
            ID3D11ShaderResourceView_AddRef(hit->view);
            ID3D11SamplerState_AddRef(hit->sampler);
            out->texture=hit->view;
            out->sampler=hit->sampler;
            ++cache->stats.hits;
            return S_OK;
        }
        ++cache->stats.misses;
    }
''' + marker,
        'g->quality_upload_texels+=uploaded;if(hd)++g->hd_uploads;}':
            'g->quality_upload_texels+=uploaded;if(hd)++g->hd_uploads;\n'
            '        if(cacheable)retain_texture(cache,&key,out,*cost-before,uploaded*4);\n    }',
    }
    for old, new in changes.items():
        assert raw.count(old) == 1, old
        raw = raw.replace(old, new)

    output.mkdir()
    native = workspace / 'outputs/sonic-adventure/native'
    extension = native / 'jp_native_texture_cache_extension.c'
    combined = output / 'authored_GPU_texture_cache.c'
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
    for path in (extension, native / 'jp_native_texture_cache.h', native / 'jp_native_texture_cache.inc',
                 Path(__file__).resolve()):
        hashes[path.relative_to(workspace).as_posix()] = sha(path)
    report = dict(proof, commands=commands, DLL=str(dll), DLL_sha256=sha(dll),
                  authored_source_sha256=hashes, generated_authored_source_sha256=sha(combined),
                  production_object_sha256=sha(obj), texture_cache_base_sha256=sha(manifest))
    (output / 'build_verification.json').write_text(json.dumps(report, indent=2) + '\n')
    print('Texture cache renderer compiled')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('workspace', 'baseline', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    build(args.workspace.resolve(), args.baseline.resolve(), args.output.resolve())
