"""Original camera volumes plus typed native ownership of its stage areas."""
import argparse,copy,hashlib,json,re,shutil,struct,subprocess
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
    for n in ('workspace','baseline','inputs','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    link=b['camera_paths_build']['command'][:];kept={p:sha(p) for p in link if p.endswith('.obj')}
    providers={s['name'] for p in kept for s in coff_symbols(Path(p)) if s['section']>0}
    names=['sphere_holds','push_out_of_sphere','push_out_of_block','camera_push_out']
    assert not set(names+['camera_layouts','jp_camera_areas'])&providers
    assert {'camera_modes','camera_collisions','camera_collision_count','jp_camera_fmac'}<=providers
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';original={}
    for n in ('src/camera/camera.c','src/camera/layouts.c','src/system/loader.h'):
        v=(u/n).read_bytes();assert v==subprocess.check_output(['git','-C',str(u),'show',PIN+':'+n]);original[n]=v
    proof=json.loads((a.inputs/'verification.json').read_bytes());layout=a.inputs/'include/camera/layouts/camera_layouts.inc'
    assert sha(layout)==proof['files']['include/camera/layouts/camera_layouts.inc']['sha256'] and proof['upstream_commit']==PIN
    addresses={int(at,16):int(n) for n,at in re.findall(rb'^#define CAMERA_AREA_(\d) \(\(Uint8 \*\)0x([0-9a-f]+)\)',original['src/system/loader.h'],re.M)}
    assert len(addresses)==6 and set(addresses.values())==set(range(6))
    table=layout.read_bytes();mapped,count=re.subn(rb'\(struct camera_collision \*\)0x([0-9a-f]+)',lambda m:b'jp_camera_areas['+str(addresses[int(m[1],16)]).encode()+b']',table)
    assert count>0 and not re.search(rb'0x[0-9a-fA-F]+',mapped)
    bodies={n:function(original['src/camera/camera.c'],n) for n in names};body_hashes={n:hashlib.sha256(v).hexdigest() for n,v in bodies.items()}
    binary=Path(b['shadow_build']['original_binary']);assert sha(binary)==b['shadow_build']['original_binary_sha256'];image=binary.read_bytes()
    fused={0x8c01c608:0xf34e,0x8c01c60c:0xf36e,0x8c01c662:0xf32e,0x8c01c672:0xf32e,0x8c01c684:0xf32e}
    for at,op in fused.items():assert struct.unpack_from('<H',image,at-0x8c010000)[0]==op
    old=b'(dx * dx) + (dy * dy) + (dz * dz)';assert bodies['sphere_holds'].count(old)==1
    bodies['sphere_holds']=bodies['sphere_holds'].replace(old,b'jp_camera_fmac(dz,dz,jp_camera_fmac(dx,dx,dy * dy))')
    for axis in ('x','y','z'):
        old=('collision->col_pos.'+axis+' + (away.'+axis+' * collision->col_scl.x)').encode()
        new=('jp_camera_fmac(away.'+axis+',collision->col_scl.x,collision->col_pos.'+axis+')').encode()
        assert bodies['push_out_of_sphere'].count(old)==1;bodies['push_out_of_sphere']=bodies['push_out_of_sphere'].replace(old,new)
    source=b'''#include <mathf.h>
#include <ninja.h>
#include <sg_xpt.h>
#include "camera/camera.h"
#include "camera/layouts.h"
#include "system/util.h"
#include "jp_native_sprite_numeric.h"
float jp_camera_fmac(float,float,float);
float jp_sdk_motion_from_int(int32_t);
int32_t jp_sdk_motion_to_int(float);
'''+b'\n'.join(bodies.values())+b'''
__declspec(dllexport) int jp_test_camera_sphere_holds(struct camera_collision *c,NJS_POINT3 *p){return sphere_holds(c,p);}
__declspec(dllexport) int jp_test_camera_push_sphere(struct camera_collision *c,NJS_POINT3 *p){return push_out_of_sphere(c,p);}
__declspec(dllexport) int jp_test_camera_push_block(struct camera_collision *c,NJS_POINT3 *p){return push_out_of_block(c,p);}
__declspec(dllexport) void jp_test_camera_push_layout(unsigned *out){out[0]=sizeof(struct camera_collision);out[1]=sizeof(struct camera_mode);}
'''
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle);commands=[]
    sdk=b['event_queues_build']['compile_commands'][0];sdk=sdk[:sdk.index('-c')]
    def run(cmd,label):
        x=subprocess.run(cmd,capture_output=True);(d/(label+'.log')).write_bytes(x.stderr);commands.append(cmd)
        assert not x.returncode and not x.stderr,(label,x.stderr.decode(errors='replace')[-6000:]);return x.stdout
    src=d/'external_camera_pushout.c';src.write_bytes(source);flat=d/'pushout_flat.c';flat.write_bytes(run(sdk+['-E','-P',str(src)],'preprocess'))
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(flat)],'ast'));adapted,arithmetic=rewrite(flat.read_bytes(),tree,names)
    rz=d/'pushout_rz.c';rz.write_bytes(adapted);tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(rz)],'cast_ast'));adapted,casts=convert_casts(adapted,tree,names)
    cast=d/'pushout_casts.c';cast.write_bytes(adapted);tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(cast)],'implicit_ast'));adapted,implicit=nested_integer_floats(adapted,tree,names)
    final=d/'pushout_native.c';final.write_bytes(adapted);obj=d/'camera_pushout.obj';run(sdk+['-c',str(final),'-o',str(obj)],'compile');ir=d/'pushout.ll';run(sdk+['-S','-emit-llvm',str(final),'-o',str(ir)],'llvm')
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
    table_src=d/'external_camera_layouts.c';table_src.write_bytes(b'#include "camera/layouts.h"\n#include "jp_native_camera_areas.h"\nstruct camera_collision *camera_layouts[STAGE_COUNT][STAGE_ACTS]={\n'+mapped+b'};\n')
    table_obj=d/'camera_layouts.obj';run(sdk+['-Wno-missing-braces','-c',str(table_src),'-o',str(table_obj)],'layouts_compile')
    owner=r/'outputs/sonic-adventure/native/jp_native_camera_areas.c';owner_obj=d/'camera_areas.obj';run(sdk+['-c',str(owner),'-o',str(owner_obj)],'areas_compile')
    for p in (obj,table_obj,owner_obj):link.insert(link.index('-o'),str(p))
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll');link+=['-Xlinker','/export:camera_push_out','-Xlinker','/export:camera_layouts,DATA']
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]));run([link[0],'@'+str(rsp)],'link')
    for p,h in kept.items():assert sha(p)==h
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    authored=[Path(__file__).resolve(),owner,owner.with_suffix('.h'),r/'outputs/sonic-adventure/jp_port_tools/verify_native_camera_pushout.py']
    out['authored_source_sha256'].update({p.relative_to(r).as_posix():sha(p) for p in authored})
    out['camera_pushout_build']=dict(command=link,commands=commands,upstream_commit=PIN,private_only=True,runtime_verified=False,
        baseline_metadata_sha256=sha(base/'build_verification.json'),kept_objects_sha256=kept,new_objects_sha256={str(p):sha(p) for p in (obj,table_obj,owner_obj)},
        original_source_sha256={n:hashlib.sha256(v).hexdigest() for n,v in original.items()},original_bodies_sha256=body_hashes,
        original_fused_words={hex(at):hex(op) for at,op in fused.items()},arithmetic_rewrite=arithmetic,casts=casts,implicit_casts=implicit,LLVM_sha256=sha(ir),
        original_layout_initializer_sha256=sha(layout),layout_pointer_relocations=count,area_addresses={hex(k):v for k,v in addresses.items()},
        generated_source_sha256={p.name:sha(p) for p in (src,flat,rz,cast,final,table_src)},stage_loader_calls_area_import=False)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original camera push-out linked with typed stage-area storage; qualification pending.')
if __name__=='__main__':main()
