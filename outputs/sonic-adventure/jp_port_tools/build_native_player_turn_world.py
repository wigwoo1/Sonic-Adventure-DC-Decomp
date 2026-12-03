"""Recover one pinned Japanese player-to-world vector helper into a Frame build."""
import argparse, hashlib, json, subprocess
from pathlib import Path

PIN = '25a3d3154dbe657325e97dbe8c5291086f6af5c0'
TARGET = 'player_turn_to_world'

def sha(path):
    data = path if isinstance(path,bytes) else Path(path).read_bytes()
    return hashlib.sha256(data).hexdigest()

def main():
    ap = argparse.ArgumentParser()
    for name in ('workspace', 'baseline', 'output'): ap.add_argument('--'+name, type=Path, required=True)
    a = ap.parse_args(); root = a.workspace.resolve(); base = a.baseline.resolve(); out = a.output.resolve()
    assert out.is_relative_to(root/'work/sonic-adventure') and not out.exists()
    sysdir = root/'outputs/sonic-adventure/jp_port_tools'; import sys
    sys.path.insert(0, str(sysdir)); from build_native_texture_runtime import function
    upstream = root/'work/sonic-adventure/reshaped-sonic-adventure-review'
    head = subprocess.check_output(['git','-C',str(upstream),'rev-parse','HEAD'],text=True).strip()
    assert head == PIN, head
    source_path = 'src/player/player.c'
    original = subprocess.check_output(['git','-C',str(upstream),'show',PIN+':'+source_path])
    body = function(original, TARGET)
    symbol_path = 'config/1st_read/symbols.txt'
    symbol_bytes = subprocess.check_output(['git','-C',str(upstream),'show',PIN+':'+symbol_path])
    assert symbol_bytes == (upstream/symbol_path).read_bytes()
    symbols = symbol_bytes.decode('ascii')
    matches = [line for line in symbols.splitlines() if line.endswith('  '+TARGET)]
    assert matches == ['0x8c07d876  '+TARGET], matches
    b = json.loads((base/'build_verification.json').read_bytes())
    recipe = next(b[key] for key in ('stage_camera_loader_build','camera_pushout_build','camera_paths_build','polygon_sweep_build','sdk_inner_product_build','camera_placement_build','camera_support_build','act_lighting_build') if key in b)
    assert sha(b['frames_DLL']) == b['frames_DLL_sha256']
    out.mkdir()
    # Only the required SDK/game declarations are included; no unrelated movement
    # providers or private generated translation unit is reused.
    prefix = b'''#include <ninja.h>\n#include "player/player.h"\n#include "system/task.h"\n#include "system/util.h"\nBool matrix_push_unit(void);\n'''
    src = out/(TARGET+'.c'); src.write_bytes(prefix+body)
    mv = json.loads((root/'work/sonic-adventure/jp-native-sonic-level-movement-v4/build_verification.json').read_bytes())['sonic_level_movement']
    compiler = mv['commands'][0]; compiler = compiler[:compiler.index('-c')]
    obj = out/(TARGET+'.obj'); compile_cmd = compiler+['-c',str(src),'-o',str(obj)]
    cp = subprocess.run(compile_cmd,capture_output=True); (out/'compile.stderr').write_bytes(cp.stderr)
    assert cp.returncode == 0 and not cp.stderr, cp.stderr.decode(errors='replace')[-5000:]
    link = recipe['command'].copy(); oi = link.index('-o'); link[oi:oi] = [str(obj)]; link[oi+2] = str(out/'jp_native_frames.dll')
    link += ['-Wl,/export:'+TARGET]
    rsp = out/'link.rsp'; rsp.write_text(''.join(json.dumps(arg)+'\n' for arg in link[1:]),encoding='utf-8')
    lp = subprocess.run([link[0], '@'+str(rsp.resolve())],capture_output=True); (out/'link.stderr').write_bytes(lp.stderr)
    assert lp.returncode == 0 and not lp.stderr, lp.stderr.decode(errors='replace')[-5000:]
    result = dict(status='LINKED_NOT_RUNTIME_VERIFIED', upstream_commit=PIN,
        original_source_path=source_path, original_function_body_sha256=sha(body),
        pinned_symbol_file_sha256=sha(symbol_bytes),
        original_symbol_address=matches[0].split()[0], generated_source_sha256=sha(src),
        object_sha256=sha(obj), frames_DLL=str(out/'jp_native_frames.dll'),
        frames_DLL_sha256=sha(out/'jp_native_frames.dll'), baseline=str(base),
        baseline_metadata_sha256=sha(base/'build_verification.json'),
        baseline_frames_DLL_sha256=b['frames_DLL_sha256'],
        retained_objects_sha256={p:sha(p) for p in recipe['command'] if p.lower().endswith('.obj')},
        compile_command=compile_cmd, link_response_file=str(rsp), link_stderr_sha256=sha(out/'link.stderr'),
        runtime_verified=False, private_only=True, gameplay_verified=False)
    (out/'verification.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:result[k] for k in ('status','original_symbol_address','object_sha256','frames_DLL_sha256','runtime_verified')}))

if __name__ == '__main__': main()
