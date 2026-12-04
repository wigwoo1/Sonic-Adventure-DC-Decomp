"""Link the original Sky Chase camera and complete the native camera family."""
import argparse,copy,hashlib,json,re,shutil,subprocess,sys
from pathlib import Path
from build_native_renderer_object_v3 import coff_symbols
from build_native_sdk_motion import convert_casts
from build_native_camera_family import nested_integer_floats
from rewrite_sprite_float_operations import rewrite
from native_movie_plan import PIN
def sha(p):return hashlib.sha256(p if isinstance(p,bytes) else Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','family','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,f,d=(getattr(a,n).resolve() for n in ('workspace','family','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';originals={}
    for p in ('modules/shooting/camera.c','modules/shooting/shooting.c','modules/shooting/shooting.h','src/system/util.h'):
        raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+p]);assert raw==(u/p).read_bytes();originals[p]=raw
    fp=json.loads((f/'verification.json').read_bytes());prior=json.loads((f.parent/'link-audit/verification.json').read_bytes())
    assert prior['unresolved']==['shooting_camera_follow','shooting_camera_swing']
    base=Path(fp['baseline']);b=json.loads((base/'build_verification.json').read_bytes())
    assert sha(base/'build_verification.json')==fp['baseline_metadata_sha256'] and sha(b['frames_DLL'])==fp['baseline_DLL_sha256']
    kept=dict(fp['kept_objects_sha256']);kept.update({v['object']:v['object_sha256'] for v in fp['units'].values()})
    for p,h in kept.items():assert sha(p)==h
    providers={s['name'] for p in kept for s in coff_symbols(Path(p)) if s['section']>0}
    decls=[]
    for decl in (rb'^struct shooting_flight shooting_flight;',rb'^int shooting_path_index;',rb'^NJS_POINT3 \*shooting_path;',rb'^int shooting_path_count;'):
        matches=re.findall(decl,originals['modules/shooting/shooting.c'],re.M);assert len(matches)==1;decls+=matches
    degree=re.search(rb'^#define ANGLE_PER_DEGREE (0x[^\r\n]+)',originals['src/system/util.h'],re.M).group(1)
    raw=originals['modules/shooting/camera.c'];anchor=b'#include "system/util.h"\n';assert raw.count(anchor)==1
    raw=raw.replace(anchor,anchor+b'''#include "jp_native_sprite_numeric.h"
float jp_sdk_motion_from_int(int32_t);
int32_t jp_sdk_motion_to_int(float);
#undef ANGLE_PER_DEGREE
'''+b'#define ANGLE_PER_DEGREE '+degree+b'\n'+b'\n'.join(decls)+b'\n')
    d.mkdir();commands=[]
    sdk=b['event_queues_build']['compile_commands'][0];sdk=sdk[:sdk.index('-c')]+['-Wno-unused-variable','-Wno-unused-but-set-variable','-Wno-unused-function','-Wno-unused-value']
    def run(cmd,label):
        p=subprocess.run(cmd,capture_output=True);(d/(label+'.stderr')).write_bytes(p.stderr);commands.append(dict(command=cmd,exit_code=p.returncode,diagnostic_bytes=len(p.stderr)))
        assert not p.returncode and not p.stderr,(label,p.stderr.decode(errors='replace')[-5000:]);return p.stdout
    src=d/'external_shooting_camera.c';src.write_bytes(raw);flat=d/'flat.c';flat.write_bytes(run(sdk+['-E','-P',str(src)],'preprocess'))
    def ast(p,label):return json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(p)],label))
    tree=ast(flat,'ast');names=[n['name'] for n in tree['inner'] if n.get('kind')=='FunctionDecl' and any(c.get('kind')=='CompoundStmt' for c in n.get('inner',[]))]
    assert len(names)==len(set(names)) and 'shooting_camera_swing' in names and 'shooting_camera_follow' in names
    adapted,arithmetic=rewrite(flat.read_bytes(),tree,names);rz=d/'rz.c';rz.write_bytes(adapted)
    adapted,casts=convert_casts(adapted,ast(rz,'cast_ast'),names);cast=d/'casts.c';cast.write_bytes(adapted)
    adapted,implicit=nested_integer_floats(adapted,ast(cast,'implicit_ast'),names);final=d/'native.c';final.write_bytes(adapted)
    obj=d/'shooting_camera.obj';run(sdk+['-c',str(final),'-o',str(obj)],'compile');ir=d/'native.ll';run(sdk+['-S','-emit-llvm',str(final),'-o',str(ir)],'llvm')
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
    syms=coff_symbols(obj);defined=sorted(s['name'] for s in syms if s['section']>0 and not s['name'].startswith(('__real@','__xmm@')));undefined=sorted(s['name'] for s in syms if s['section']==0)
    assert not set(defined)&providers,set(defined)&providers
    proof=copy.deepcopy(fp);proof['units']['shooting_camera']=dict(functions=names,defined=defined,undefined=undefined,object=str(obj),object_sha256=sha(obj),original_source_sha256=sha(originals['modules/shooting/camera.c']))
    family=d/'camera-family';family.mkdir();(family/'verification.json').write_text(json.dumps(proof,indent=2)+'\n')
    audit=d/'link-audit';run([sys.executable,'-B',str(r/'outputs/sonic-adventure/jp_port_tools/audit_native_camera_link.py'),'--workspace',str(r),'--family',str(family),'--output',str(audit)],'audit')
    report=json.loads((audit/'verification.json').read_bytes());assert not report['unresolved'] and not report['exit_code'],report['unresolved']
    bundle=d/'runtime-bundle';bundle.mkdir()
    for p in Path(b['frames_DLL']).parent.glob('*.dll'):shutil.copy2(p,bundle/p.name)
    # Keep the full audited camera family, not just the two newly resolved calls.
    link=report['command'][:];link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for tag in ('e101_camera','e101_math','egg_viper_camera','shooting_camera'):
        for n in proof['units'][tag]['defined']:
            if not n.startswith('__'):link+=['-Xlinker','/export:'+n+(',DATA' if n in ('egg_viper_task','egg_viper_camera_next','egg_viper_camera_ready','shooting_flight','shooting_path_index','shooting_path','shooting_path_count','shooting_camera_ang_z') else '')]
    rsp=d/'runtime-link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]));run([link[0],'@'+str(rsp)],'runtime_link')
    for p,h in kept.items():assert sha(p)==h
    result=dict(status='COMPLETE_CAMERA_FAMILY_LINKED_RUNTIME_PENDING',upstream_commit=PIN,functions=names,
        original_source_sha256={p:sha(v) for p,v in originals.items()},original_state_declarations_sha256=[sha(v) for v in decls],
        authored_builder_sha256=sha(__file__),commands=commands,object=str(obj),object_sha256=sha(obj),
        frames_DLL=str(bundle/'jp_native_frames.dll'),frames_DLL_sha256=sha(bundle/'jp_native_frames.dll'),baseline=str(base),
        generated_source_sha256={p.name:sha(p) for p in (src,flat,rz,cast,final,ir)},kept_objects_sha256=kept,
        arithmetic_rewrite=arithmetic,casts=casts,implicit_casts=implicit,defined=defined,undefined=undefined,
        missing_before=prior['unresolved'],missing_after=report['unresolved'],audit_sha256=sha(audit/'verification.json'),
        family_units=list(proof['units']),runtime_verified=False,whole_original_camera_comparisons=0,stubs_added=False,force_unresolved_used=False,private_only=True,playable=False,
        limitations=['Whole-mode numerical constants/FMAC and original camera behavior remain unqualified.','Stage/player startup and production overlay lifetimes remain incomplete.'])
    (d/'verification.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(dict(status=result['status'],functions=len(names),remaining=result['missing_after'])))

if __name__=='__main__':main()
