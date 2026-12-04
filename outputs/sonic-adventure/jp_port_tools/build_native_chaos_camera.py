"""Compile the original Chaos camera closure and audit its real Frame imports.

This is a private integration checkpoint; it does not qualify camera behavior.
"""
import argparse, copy, hashlib, json, re, subprocess, sys
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols
from build_native_sdk_motion import convert_casts
from build_native_camera_family import nested_integer_floats
from rewrite_sprite_float_operations import rewrite
from native_movie_plan import PIN


def sha(p):
    return hashlib.sha256(p if isinstance(p, bytes) else Path(p).read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    for n in ('workspace', 'family', 'output'):
        ap.add_argument('--'+n, type=Path, required=True)
    a = ap.parse_args()
    root, family, out = (getattr(a, n).resolve() for n in ('workspace', 'family', 'output'))
    assert out.is_relative_to(root/'work/sonic-adventure') and not out.exists()
    upstream = root/'work/sonic-adventure/reshaped-sonic-adventure-review'
    originals = {}
    for path in ('modules/b_chaos7/camera.c', 'modules/b_chaos7/fight.c',
                 'config/b_chaos7/symbols.txt', 'src/system/util.h'):
        raw = subprocess.check_output(['git', '-C', str(upstream), 'show', PIN+':'+path])
        assert raw == (upstream/path).read_bytes()
        originals[path] = raw
    fp = json.loads((family/'verification.json').read_bytes())
    prior = json.loads((family.parent/'link-audit/verification.json').read_bytes())
    assert prior['unresolved'] == ['chaos7_camera_entry', 'e101_r_camera_step',
        'eggmobile3_camera_step', 'shooting_camera_follow', 'shooting_camera_swing']
    base = Path(fp['baseline'])
    b = json.loads((base/'build_verification.json').read_bytes())
    assert sha(base/'build_verification.json') == fp['baseline_metadata_sha256']
    assert sha(b['frames_DLL']) == fp['baseline_DLL_sha256']
    kept = dict(fp['kept_objects_sha256'])
    kept.update({v['object']: v['object_sha256'] for v in fp['units'].values()})
    for p, h in kept.items():
        assert sha(p) == h
    providers = {}
    for p in kept:
        for s in coff_symbols(Path(p)):
            if s['section'] > 0:
                providers.setdefault(s['name'], []).append(p)
    names = ['boss_distance_squared', 'chaos7_camera_step', 'chaos7_camera_entry']
    raw = originals['modules/b_chaos7/camera.c']
    bodies = {n: function(raw, n) for n in names}
    decls = []
    for n in ('camera_near', 'camera_near_height'):
        matches = re.findall(rb'^static Float '+n.encode()+rb' = [^;]+;', raw, re.M)
        assert len(matches) == 1
        decls += matches
    fight = originals['modules/b_chaos7/fight.c']
    for n in ('chaos7_camera_height', 'chaos7_camera_back'):
        matches = re.findall(rb'^Float '+n.encode()+rb' = [^;]+;', fight, re.M)
        assert len(matches) == 1
        decls += matches
    symbol = re.findall(rb'^(0x[0-9a-f]+)  chaos7_camera_entry$', originals['config/b_chaos7/symbols.txt'], re.M)
    assert symbol == [b'0x0c9003a0']
    out.mkdir()
    # Keep original expression order; use existing binary32 value services.
    radians = re.search(rb'^#define ANGLE_PER_RADIAN (0x[^\r\n]+)', originals['src/system/util.h'], re.M).group(1)
    source = b'''#include <mathf.h>
#include <ninja.h>
#include <sg_xpt.h>
#include "camera/camera.h"
#include "draw/motion.h"
#include "player/player.h"
#include "system/util.h"
#include "jp_native_sprite_numeric.h"
float jp_sdk_motion_from_int(int32_t);
int32_t jp_sdk_motion_to_int(float);
'''+b'#undef ANGLE_PER_RADIAN\n#define ANGLE_PER_RADIAN '+radians+b'F\n'+b'\n'.join(decls)+b'\n'+b'\n'.join(bodies.values())
    sdk = b['event_queues_build']['compile_commands'][0]
    sdk = sdk[:sdk.index('-c')]
    commands = []
    def run(cmd, label):
        x = subprocess.run(cmd, capture_output=True)
        (out/(label+'.stderr')).write_bytes(x.stderr)
        commands.append(dict(command=cmd, exit_code=x.returncode, diagnostic_bytes=len(x.stderr)))
        assert not x.returncode and not x.stderr, (label, x.stderr.decode(errors='replace')[-5000:])
        return x.stdout
    src = out/'external_chaos_camera.c'; src.write_bytes(source)
    flat = out/'flat.c'; flat.write_bytes(run(sdk+['-E', '-P', str(src)], 'preprocess'))
    def ast(p, label):
        return json.loads(run(sdk+['-Xclang', '-ast-dump=json', '-fsyntax-only', str(p)], label))
    adapted, arithmetic = rewrite(flat.read_bytes(), ast(flat, 'ast'), names)
    rz = out/'rz.c'; rz.write_bytes(adapted)
    adapted, casts = convert_casts(adapted, ast(rz, 'cast_ast'), names)
    cast = out/'casts.c'; cast.write_bytes(adapted)
    adapted, implicit = nested_integer_floats(adapted, ast(cast, 'implicit_ast'), names)
    final = out/'native.c'; final.write_bytes(adapted)
    obj = out/'chaos_camera.obj'; run(sdk+['-c', str(final), '-o', str(obj)], 'compile')
    ir = out/'native.ll'; run(sdk+['-S', '-emit-llvm', str(final), '-o', str(ir)], 'llvm')
    residual = re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b', ir.read_text())
    assert not residual, residual
    symbols = coff_symbols(obj)
    defined = sorted(s['name'] for s in symbols if s['section'] > 0 and not s['name'].startswith(('__real@', '__xmm@')))
    undefined = sorted(s['name'] for s in symbols if s['section'] == 0)
    assert not set(defined) & set(providers), set(defined) & set(providers)
    missing = sorted(set(undefined)-set(providers))
    # CRT/import-library names may not be in the object-only census. The real
    # linker below determines which providers actually remain unresolved.
    proof = copy.deepcopy(fp)
    proof['units']['chaos_camera'] = dict(functions=names, defined=defined, undefined=undefined,
        object=str(obj), object_sha256=sha(obj), original_source_sha256=sha(raw))
    target = out/'camera-family'; target.mkdir()
    (target/'verification.json').write_text(json.dumps(proof, indent=2)+'\n')
    audit = out/'link-audit'
    run([sys.executable, '-B', str(root/'outputs/sonic-adventure/jp_port_tools/audit_native_camera_link.py'),
        '--workspace', str(root), '--family', str(target), '--output', str(audit)], 'audit')
    report = json.loads((audit/'verification.json').read_bytes())
    assert 'chaos7_camera_entry' not in report['unresolved']
    for p, h in kept.items(): assert sha(p) == h
    result = dict(status='ORIGINAL_CHAOS_CAMERA_COMPILED_AND_LINK_AUDITED_RUNTIME_PENDING',
        upstream_commit=PIN, symbol_address=symbol[0].decode(), functions=names,
        original_source_sha256={p: sha(v) for p, v in originals.items()},
        original_bodies_sha256={n: sha(v) for n, v in bodies.items()},
        original_state_declarations_sha256=[sha(v) for v in decls], commands=commands,
        object=str(obj), object_sha256=sha(obj), defined=defined, undefined=undefined,
        arithmetic_rewrite=arithmetic, casts=casts, implicit_casts=implicit, residual_FP_operators=0,
        kept_objects_sha256=kept, provider_owners={n: providers.get(n, []) for n in undefined},
        imports_not_in_object_census=missing,
        missing_before=prior['unresolved'], missing_after=report['unresolved'],
        audit_sha256=sha(audit/'verification.json'), authored_builder_sha256=sha(__file__),
        stubs_added=False, runtime_verified=False, original_machine_comparisons=0,
        limitations=['Camera family still lacks four real overlay providers.',
            'No whole original SH-4 comparison or live boss camera test.',
            'Original FMAC and decimal constant behavior require qualification before runtime acceptance.'],
        private_only=True, playable=False)
    (out/'verification.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps({k: result[k] for k in ('status', 'missing_after', 'undefined')}))


if __name__ == '__main__': main()
