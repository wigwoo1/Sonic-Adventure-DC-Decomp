"""Compile the real world/camera sphere-sweep family; audit missing providers.

Private unlinked integration evidence, not collision or stage qualification.
"""
import argparse,hashlib,json,re,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols
from build_native_sdk_motion import convert_casts
from build_native_camera_family import nested_integer_floats
from rewrite_sprite_float_operations import rewrite
from native_movie_plan import PIN

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    link=b.get('sdk_inner_product_build',b['camera_placement_build'])['command'][:];kept={p:sha(p) for p in link if p.endswith('.obj')}
    defined={s['name'] for p in kept for s in coff_symbols(Path(p)) if s['section']>0}
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';original={}
    for n in ('src/system/util.c','src/camera/camera.c','src/system/util.h','src/collision/polygon.h','src/collision/world.h','src/collision/collision.h','src/stage/stage.h'):
        raw=(u/n).read_bytes();assert raw==subprocess.check_output(['git','-C',str(u),'show',PIN+':'+n]);original[n]=raw
    names=['world_sweep_ball','world_sweep_all_hit','world_sweep_ball_hit','camera_sweep_hits']
    assert not set(names)&defined
    assert {'world_objects','world_count','world_gravity'}<=defined
    bodies={n:function(original['src/camera/camera.c' if n=='camera_sweep_hits' else 'src/system/util.c'],n) for n in names}
    radians=re.search(rb'^#define ANGLE_PER_RADIAN (0x[^\r\n]+)',original['src/system/util.h'],re.M).group(1)
    prefix=b'''#include <mathf.h>
#include <ninja.h>
#include <sg_xpt.h>
#include "camera/camera.h"
#include "collision/collision.h"
#include "collision/polygon.h"
#include "collision/world.h"
#include "stage/stage.h"
#include "system/task.h"
#include "system/util.h"
#include "jp_native_sprite_numeric.h"
float jp_sdk_motion_from_int(int32_t);
int32_t jp_sdk_motion_to_int(float);
#define GCC 1
#undef ANGLE_PER_RADIAN
'''+b'#define ANGLE_PER_RADIAN '+radians+b'F\n'
    d.mkdir();commands=[]
    sdk=b['event_queues_build']['compile_commands'][0];sdk=sdk[:sdk.index('-c')]
    def run(cmd,label):
        x=subprocess.run(cmd,capture_output=True);(d/(label+'.log')).write_bytes(x.stderr);commands.append(cmd)
        assert not x.returncode and not x.stderr,(label,x.stderr.decode(errors='replace'));return x.stdout
    src=d/'external_world_sweep.c';src.write_bytes(prefix+b'\n'.join(bodies.values()))
    flat=d/'sweep_flat.c';flat.write_bytes(run(sdk+['-E','-P',str(src)],'preprocess'))
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(flat)],'ast'))
    adapted,arithmetic=rewrite(flat.read_bytes(),tree,names);rz=d/'sweep_rz.c';rz.write_bytes(adapted)
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(rz)],'cast_ast'))
    adapted,casts=convert_casts(adapted,tree,names);cast=d/'sweep_casts.c';cast.write_bytes(adapted)
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(cast)],'implicit_ast'))
    adapted,implicit=nested_integer_floats(adapted,tree,names)
    final=d/'sweep_native.c';final.write_bytes(adapted);obj=d/'world_sweep.obj'
    run(sdk+['-c',str(final),'-o',str(obj)],'compile')
    ir=d/'sweep.ll';run(sdk+['-S','-emit-llvm',str(final),'-o',str(ir)],'llvm')
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
    syms=coff_symbols(obj);new={s['name'] for s in syms if s['section']>0 and not s['name'].startswith(('__real@','__xmm@'))}
    assert new==set(names) and not new&defined
    link.insert(link.index('-o'),str(obj));link[link.index('-o')+1]=str(d/'candidate_NOT_QUALIFIED.dll')
    for n in names:link+=['-Xlinker','/export:'+n]
    link+=['-Xlinker','/errorlimit:0'];rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]))
    x=subprocess.run([link[0],'@'+str(rsp)],capture_output=True);(d/'link.log').write_bytes(x.stderr)
    missing=sorted(set(re.findall(r'undefined symbol: ([^\r\n]+)',x.stderr.decode(errors='replace'))))
    assert not x.returncode or missing,('unexpected link failure',x.stderr.decode(errors='replace'))
    for p,h in kept.items():assert sha(p)==h
    assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    result=dict(status='COMPILE_VERIFIED_NOT_RUNTIME_QUALIFIED',upstream_commit=PIN,functions=names,
        source_sha256={n:hashlib.sha256(v).hexdigest() for n,v in original.items()},
        original_bodies_sha256={n:hashlib.sha256(v).hexdigest() for n,v in bodies.items()},
        generated_source_sha256={p.name:sha(p) for p in (src,flat,rz,cast,final)},
        baseline_metadata_sha256=sha(base/'build_verification.json'),baseline_DLL_sha256=sha(b['frames_DLL']),
        baseline_objects_sha256=kept,object_sha256=sha(obj),LLVM_sha256=sha(ir),commands=commands,link_command=link,
        link_exit_code=x.returncode,link_log_sha256=sha(d/'link.log'),unresolved=missing,
        arithmetic_rewrite=arithmetic,explicit_casts=casts,implicit_casts=implicit,
        reused_world_state=True,GCC_uninitialized_owner_turn_repair_selected=True,
        authored_source_sha256=sha(__file__),numeric_lowering_source_sha256=sha(Path(__file__).parent/'build_native_camera_family.py'),
        baseline_unchanged=True,stubs_added=False,full_original_numeric_or_collision_qualification=False,
        next='Recover actual polygon collection/sweep and qualify mesh/SDK numerical ordering before runtime promotion.',
        private_only=True,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(status=result['status'],functions=names,unresolved=missing)))

if __name__=='__main__':main()
