"""Compile the complete pinned E-101 camera source and audit real link imports."""
import argparse, copy, hashlib, json, re, shutil, struct, subprocess, sys
from pathlib import Path
from build_native_renderer_object_v3 import coff_symbols
from build_native_sdk_motion import convert_casts
from build_native_camera_family import nested_integer_floats
from rewrite_sprite_float_operations import rewrite
from native_movie_plan import PIN


def sha(p):
    return hashlib.sha256(p if isinstance(p, bytes) else Path(p).read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    for n in ('workspace', 'family', 'output'): ap.add_argument('--'+n, type=Path, required=True)
    a = ap.parse_args()
    root, family, out = (getattr(a, n).resolve() for n in ('workspace', 'family', 'output'))
    assert out.is_relative_to(root/'work/sonic-adventure') and not out.exists()
    upstream = root/'work/sonic-adventure/reshaped-sonic-adventure-review'
    originals = {}
    for p in ('modules/b_e101_r/camera.c', 'modules/b_e101_r/camera.h',
              'src/system/util.h', 'src/system/math.src', 'sdk/include/ninja.h', 'config/b_e101_r/symbols.txt'):
        raw = subprocess.check_output(['git', '-C', str(upstream), 'show', PIN+':'+p])
        assert raw == (upstream/p).read_bytes()
        originals[p] = raw
    fp = json.loads((family/'verification.json').read_bytes())
    prior = json.loads((family.parent/'link-audit/verification.json').read_bytes())
    assert prior['unresolved'] == ['e101_r_camera_step', 'eggmobile3_camera_step',
                                 'shooting_camera_follow', 'shooting_camera_swing']
    b = json.loads((Path(fp['baseline'])/'build_verification.json').read_bytes())
    assert sha(Path(fp['baseline'])/'build_verification.json') == fp['baseline_metadata_sha256']
    assert sha(b['frames_DLL']) == fp['baseline_DLL_sha256']
    kept = dict(fp['kept_objects_sha256'])
    kept.update({v['object']: v['object_sha256'] for v in fp['units'].values()})
    for p, h in kept.items(): assert sha(p) == h
    providers = {}
    for p in kept:
        for s in coff_symbols(Path(p)):
            if s['section'] > 0: providers.setdefault(s['name'], []).append(p)
    raw = originals['modules/b_e101_r/camera.c']
    anchor = b'#include "system/util.h"\n'
    assert raw.count(anchor) == 1
    degree = re.search(rb'^#define ANGLE_PER_DEGREE (0x[^\r\n]+)', originals['src/system/util.h'], re.M).group(1)
    macro = re.search(rb'^#define NJM_DEG_ANG\(n\) [^\r\n]+', originals['sdk/include/ninja.h'], re.M).group()
    assert macro.count(b'.0') == 2
    macro = macro.replace(b'.0', b'.0F')
    injected = b'''#include "jp_native_sprite_numeric.h"
float jp_sdk_motion_from_int(int32_t);
int32_t jp_sdk_motion_to_int(float);
#define _builtin_fsca jp_sprite_fsca
#undef ANGLE_PER_DEGREE
'''+b'#define ANGLE_PER_DEGREE '+degree+b'\n#undef NJM_DEG_ANG\n'+macro+b'\n'
    raw = raw.replace(anchor, anchor+injected)
    # The generic AST pass handles float lvalues. SHC also converts this
    # integer lvalue to Float, multiplies, then truncates it back to Angle.
    # Spell out those conversions for this single, side-effect-free lvalue.
    update = b'turn_speed *= 0.98F;'
    assert raw.count(update) == 1
    raw = raw.replace(update, b'turn_speed = jp_sdk_motion_to_int(jp_sprite_multiply(jp_sdk_motion_from_int(turn_speed), 0.98F));')
    # SHC's original overlay placement directives have no native meaning.
    raw, placements = re.subn(rb'^#pragma section[^\r\n]*\r?\n', b'', raw, flags=re.M)
    assert placements == 2
    out.mkdir(); commands = []
    sdk = b['event_queues_build']['compile_commands'][0]
    sdk = sdk[:sdk.index('-c')]+['-Wno-unused-variable', '-Wno-unused-but-set-variable']
    def run(cmd, label):
        x = subprocess.run(cmd, capture_output=True)
        (out/(label+'.stderr')).write_bytes(x.stderr)
        commands.append(dict(command=cmd, exit_code=x.returncode, diagnostic_bytes=len(x.stderr)))
        assert not x.returncode and not x.stderr, (label, x.stderr.decode(errors='replace')[-5000:])
        return x.stdout
    src = out/'external_e101_camera.c'; src.write_bytes(raw)
    flat = out/'flat.c'; flat.write_bytes(run(sdk+['-E', '-P', str(src)], 'preprocess'))
    def ast(p, label): return json.loads(run(sdk+['-Xclang', '-ast-dump=json', '-fsyntax-only', str(p)], label))
    tree = ast(flat, 'ast')
    names = [n['name'] for n in tree['inner'] if n.get('kind') == 'FunctionDecl'
             and any(c.get('kind') == 'CompoundStmt' for c in n.get('inner', []))]
    assert len(names) == 14 and len(set(names)) == 14, names
    adapted, arithmetic = rewrite(flat.read_bytes(), tree, names)
    rz = out/'rz.c'; rz.write_bytes(adapted)
    adapted, casts = convert_casts(adapted, ast(rz, 'cast_ast'), names)
    cast = out/'casts.c'; cast.write_bytes(adapted)
    adapted, implicit = nested_integer_floats(adapted, ast(cast, 'implicit_ast'), names)
    final = out/'native.c'; final.write_bytes(adapted)
    obj = out/'e101_camera.obj'; run(sdk+['-c', str(final), '-o', str(obj)], 'compile')
    ir = out/'native.ll'; run(sdk+['-S', '-emit-llvm', str(final), '-o', str(ir)], 'llvm')
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b', ir.read_text())
    symbols = coff_symbols(obj)
    defined = sorted(s['name'] for s in symbols if s['section'] > 0 and not s['name'].startswith(('__real@', '__xmm@')))
    undefined = sorted(s['name'] for s in symbols if s['section'] == 0)
    assert not set(defined)&set(providers), set(defined)&set(providers)
    # These two true game-math imports were exposed by the first camera link.
    asm = originals['src/system/math.src']
    table_region = asm.split(b'?atan_table:\n', 1)[1].split(b'.ALIGN', 1)[0]
    table = [int(v, 16) for v in re.findall(rb"H'([0-9A-F]+)", table_region)]
    assert len(table) == 513
    binary = root/'work/sonic-adventure/jp-ninja-math-reference/1ST_READ.BIN'
    pin = json.loads((root/'outputs/sonic-adventure/jp_port_tools/jp_camera_external_inputs.json').read_bytes())
    assert sha(binary) == pin['original_binary_sha256']
    image = binary.read_bytes(); at = 0x8c08aaf0-0x8c010000
    assert image[at:at+1026] == struct.pack('<513h', *table)
    # At ratio one the original reads the next halfword as well. It is the
    # following NOP, not a 514th angle; its multiplier is exactly zero.
    tail = struct.unpack_from('<h', image, at+1026)[0]; assert tail == 9
    include = out/'e101_atan_table.inc'
    include.write_text(','.join(str(v) for v in table+[tail])+'\n')
    mathsrc = root/'outputs/sonic-adventure/native/jp_native_e101_math.c'
    mathobj = out/'e101_math.obj'
    run(sdk+['-I'+str(out), '-c', str(mathsrc), '-o', str(mathobj)], 'math_compile')
    mathir = out/'math.ll'
    run(sdk+['-I'+str(out), '-S', '-emit-llvm', str(mathsrc), '-o', str(mathir)], 'math_llvm')
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b', mathir.read_text())
    ms = coff_symbols(mathobj)
    md = sorted(s['name'] for s in ms if s['section'] > 0 and not s['name'].startswith(('__real@','__xmm@')))
    mu = sorted(s['name'] for s in ms if s['section'] == 0)
    assert not set(md)&(set(providers)|set(defined))
    proof = copy.deepcopy(fp)
    proof['units']['e101_camera'] = dict(functions=names, defined=defined, undefined=undefined,
        object=str(obj), object_sha256=sha(obj), original_source_sha256=sha(originals['modules/b_e101_r/camera.c']))
    proof['units']['e101_math'] = dict(functions=['vector_unit','angle_arc_tan2'], defined=md, undefined=mu,
        object=str(mathobj), object_sha256=sha(mathobj), original_source_sha256=sha(asm))
    target = out/'camera-family'; target.mkdir()
    (target/'verification.json').write_text(json.dumps(proof, indent=2)+'\n')
    audit = out/'link-audit'
    run([sys.executable, '-B', str(root/'outputs/sonic-adventure/jp_port_tools/audit_native_camera_link.py'),
        '--workspace', str(root), '--family', str(target), '--output', str(audit)], 'audit')
    report = json.loads((audit/'verification.json').read_bytes())
    assert report['unresolved'] == [n for n in prior['unresolved'] if n != 'e101_r_camera_step'], report['unresolved']
    # Exercise this complete provider against the current Frame independently
    # of the three other unfinished overlay camera entries.
    bundle = out/'runtime-bundle'; bundle.mkdir()
    for p in Path(b['frames_DLL']).parent.glob('*.dll'): shutil.copy2(p, bundle/p.name)
    link = b['stage_camera_loader_build']['command'][:]
    link[link.index('-o'):link.index('-o')] = [str(obj), str(mathobj)]
    link[link.index('-o')+1] = str(bundle/'jp_native_frames.dll')
    for n in defined+md:
        if not n.startswith('__'): link += ['-Xlinker','/export:'+n]
    rsp = out/'runtime-link.rsp'; rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]))
    run([link[0], '@'+str(rsp)], 'runtime_link')
    for p, h in kept.items(): assert sha(p) == h
    result = dict(status='ORIGINAL_E101_CAMERA_COMPILED_LINK_AUDITED_RUNTIME_PENDING',
        upstream_commit=PIN, functions=names, symbol_address='0x0c900000',
        original_source_sha256={p: sha(v) for p, v in originals.items()}, commands=commands,
        object=str(obj), object_sha256=sha(obj), defined=defined, undefined=undefined,
        math_object=str(mathobj), math_object_sha256=sha(mathobj), math_source_sha256=sha(mathsrc),
        original_table_sha256=sha(image[at:at+1028]), original_table_adjacent_word=tail,
        original_binary_sha256=sha(binary), frames_DLL=str(bundle/'jp_native_frames.dll'),
        frames_DLL_sha256=sha(bundle/'jp_native_frames.dll'), baseline=str(Path(fp['baseline'])),
        arithmetic_rewrite=arithmetic, casts=casts, implicit_casts=implicit, residual_FP_operators=0,
        kept_objects_sha256=kept, provider_owners={n: providers.get(n, []) for n in undefined},
        missing_before=prior['unresolved'], missing_after=report['unresolved'],
        audit_sha256=sha(audit/'verification.json'), authored_builder_sha256=sha(__file__),
        generated_source_sha256={p.name:sha(p) for p in (src,flat,rz,cast,final,ir)},
        adaptations=['FSCA uses existing numerical provider.', 'Angle macros use binary32 constants.',
                     'Scalar operations/conversions use existing SH-4 value services.',
                     'Integer compound coast update explicitly converts through the same Float services.'],
        stubs_added=False, runtime_verified=False, original_machine_comparisons=0,
        limitations=['Three real overlay providers still prevent complete camera link.',
            'Original constants/FMAC and complete camera behavior require machine comparison.'],
        private_only=True, playable=False)
    (out/'verification.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps({k: result[k] for k in ('status', 'functions', 'missing_after', 'undefined')}))


if __name__ == '__main__': main()
