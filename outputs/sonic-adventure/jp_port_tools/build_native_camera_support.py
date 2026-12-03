"""Recover six real utility/SDK dependencies required by the camera modes."""
import argparse,copy,hashlib,json,re,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols
from build_native_sdk_motion import convert_casts
from rewrite_sprite_float_operations import rewrite
from native_movie_plan import PIN

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    link=b['act_lighting_build']['command'][:];kept={p:sha(p) for p in link if p.endswith('.obj')}
    providers={s['name'] for p in kept for s in coff_symbols(Path(p)) if s['section']>0}
    groups={'src/system/util.c':['angle_approach','angle_distance','float_approach'],
            'src/system/matrix_push.c':['matrix_push_unit'],
            'sdk/ninja/njDistanceP2P.c':['njDistanceP2P'],'sdk/ninja/njDistanceP2L.c':['njDistanceP2L']}
    names=[n for v in groups.values() for n in v];assert not set(names)&providers
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';original={};bodies={}
    for p,functions in groups.items():
        raw=(u/p).read_bytes();assert raw==subprocess.check_output(['git','-C',str(u),'show',PIN+':'+p]);original[p]=raw
        bodies.update({n:function(raw,n) for n in functions})
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    raw=b'''#include <ninja.h>
#include <sg_xpt.h>
#include "system/util.h"
#include "system/vector.h"
#include "jp_native_sprite_numeric.h"
float jp_sdk_motion_from_int(int32_t);
int32_t jp_sdk_motion_to_int(float);
#define GCC 1
'''+b'\n'.join(bodies.values())
    src=d/'external_camera_support.c';src.write_bytes(raw)
    sdk=b['event_queues_build']['compile_commands'][0];sdk=sdk[:sdk.index('-c')];commands=[]
    def run(cmd,label):
        x=subprocess.run(cmd,capture_output=True);(d/(label+'.log')).write_bytes(x.stderr);commands.append(cmd)
        assert not x.returncode and not x.stderr,(label,x.stderr.decode(errors='replace'));return x.stdout
    flat=d/'support_flat.c';flat.write_bytes(run(sdk+['-E','-P',str(src)],'preprocess'))
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(flat)],'ast'))
    adapted,arithmetic=rewrite(flat.read_bytes(),tree,names);rz=d/'support_rz.c';rz.write_bytes(adapted)
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(rz)],'cast_ast'))
    adapted,casts=convert_casts(adapted,tree,names);final=d/'support_native.c';final.write_bytes(adapted)
    obj=d/'camera_support.obj';run(sdk+['-c',str(final),'-o',str(obj)],'compile')
    ir=d/'support.ll';run(sdk+['-S','-emit-llvm',str(final),'-o',str(ir)],'llvm')
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
    link.insert(link.index('-o'),str(obj));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    fixture=r/'outputs/sonic-adventure/native/test_native_camera_support.c';fixture_obj=d/'test_camera_support.obj'
    run(sdk+['-c',str(fixture),'-o',str(fixture_obj)],'fixture');link.insert(link.index('-o'),str(fixture_obj))
    for n in names:link+=['-Xlinker','/export:'+n]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]));run([link[0],'@'+str(rsp)],'link')
    for p,h in kept.items():assert sha(p)==h
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    authored=[Path(__file__).resolve(),fixture,r/'outputs/sonic-adventure/jp_port_tools/verify_native_camera_support.py']
    out['authored_source_sha256'].update({p.relative_to(r).as_posix():sha(p) for p in authored})
    out['camera_support_build']=dict(command=link,commands=commands,upstream_commit=PIN,private_only=True,runtime_verified=False,
        baseline_sha256=sha(base/'build_verification.json'),kept_objects_sha256=kept,functions=names,
        original_source_sha256={p:hashlib.sha256(v).hexdigest() for p,v in original.items()},
        original_bodies_sha256={n:hashlib.sha256(v).hexdigest() for n,v in bodies.items()},
        new_objects_sha256={str(obj):sha(obj),str(fixture_obj):sha(fixture_obj)},arithmetic_rewrite=arithmetic,cast_rewrite=casts,
        LLVM_sha256=sha(ir),generated_source_sha256={p.name:sha(p) for p in (src,flat,rz,final)},
        original_GCC_matrix_push_branch=True,single_existing_matrix_state_owner=True)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Six original camera-support dependencies linked; behavior qualification pending.',flush=True)

if __name__=='__main__':main()
