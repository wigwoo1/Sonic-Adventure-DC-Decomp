"""Recover original linear path sampling and the upstream GCC cached search."""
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
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    link=b['polygon_sweep_build']['command'][:];kept={p:sha(p) for p in link if p.endswith('.obj')}
    providers={s['name'] for p in kept for s in coff_symbols(Path(p)) if s['section']>0}
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';original={}
    for n in ('src/path/path.c','src/path/path.h','src/system/util.c'):
        v=(u/n).read_bytes();assert v==subprocess.check_output(['git','-C',str(u),'show',PIN+':'+n]);original[n]=v
    names=['segment_ends','search_start','path_sample','path_sample_from','path_get_distance','path_wrap']
    bodies={n:function(original['src/path/path.c'],n) for n in names};bodies['float_wrap']=function(original['src/system/util.c'],'float_wrap');names=list(bodies)
    assert not set(names)&providers and 'jp_camera_fmac' in providers
    untouched={n:hashlib.sha256(v).hexdigest() for n,v in bodies.items()}
    binary=Path(b['shadow_build']['original_binary']);assert sha(binary)==b['shadow_build']['original_binary_sha256'];image=binary.read_bytes()
    fused={at:struct.unpack_from('<H',image,at-0x8c010000)[0] for at in (0x8c08e8ea,0x8c08e8fa,0x8c08e90a)};assert set(fused.values())=={0xf32e}
    for axis in ('x','y','z'):
        old=('segment[0].pos.'+axis+' + (part * delta.'+axis+')').encode();new=('jp_camera_fmac(part,delta.'+axis+',segment[0].pos.'+axis+')').encode()
        assert bodies['path_sample'].count(old)==1;bodies['path_sample']=bodies['path_sample'].replace(old,new)
    source=b'''#include <mathf.h>
#include <ninja.h>
#include <sg_xpt.h>
#include "system/util.h"
#include "jp_native_sprite_numeric.h"
float jp_sdk_motion_from_int(int32_t);
int32_t jp_sdk_motion_to_int(float);
float jp_camera_fmac(float,float,float);
#define GCC 1
#include "path/path.h"
static struct path_mark *sample_mark;
'''+b'\n'.join(bodies.values())+b'''
__declspec(dllexport) void jp_test_path_layout(unsigned *out){out[0]=sizeof(struct path);out[1]=sizeof(struct path_point);out[2]=sizeof(struct path_sample);out[3]=sizeof(struct path_mark);}
__declspec(dllexport) int jp_test_path_mark_active(void){return sample_mark!=NULL;}
'''
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle);commands=[]
    sdk=b['event_queues_build']['compile_commands'][0];sdk=sdk[:sdk.index('-c')]
    def run(cmd,label):
        x=subprocess.run(cmd,capture_output=True);(d/(label+'.log')).write_bytes(x.stderr);commands.append(cmd)
        assert not x.returncode and not x.stderr,(label,x.stderr.decode(errors='replace')[-6000:]);return x.stdout
    src=d/'external_camera_paths.c';src.write_bytes(source)
    flat=d/'paths_flat.c';flat.write_bytes(run(sdk+['-E','-P',str(src)],'preprocess'))
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(flat)],'ast'))
    adapted,arithmetic=rewrite(flat.read_bytes(),tree,names);rz=d/'paths_rz.c';rz.write_bytes(adapted)
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(rz)],'cast_ast'));adapted,casts=convert_casts(adapted,tree,names)
    cast=d/'paths_casts.c';cast.write_bytes(adapted);tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(cast)],'implicit_ast'))
    adapted,implicit=nested_integer_floats(adapted,tree,names);final=d/'paths_native.c';final.write_bytes(adapted)
    obj=d/'camera_paths.obj';run(sdk+['-c',str(final),'-o',str(obj)],'compile');ir=d/'paths.ll';run(sdk+['-S','-emit-llvm',str(final),'-o',str(ir)],'llvm')
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
    link.insert(link.index('-o'),str(obj));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in names:
        if not bodies[n].startswith(b'static '):link+=['-Xlinker','/export:'+n]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]));run([link[0],'@'+str(rsp)],'link')
    for p,h in kept.items():assert sha(p)==h
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    authored=[Path(__file__).resolve(),r/'outputs/sonic-adventure/jp_port_tools/verify_native_camera_paths.py']
    out['authored_source_sha256'].update({p.relative_to(r).as_posix():sha(p) for p in authored})
    out['camera_paths_build']=dict(command=link,commands=commands,upstream_commit=PIN,private_only=True,runtime_verified=False,
        baseline_metadata_sha256=sha(base/'build_verification.json'),kept_objects_sha256=kept,new_objects_sha256={str(obj):sha(obj)},
        original_source_sha256={n:hashlib.sha256(v).hexdigest() for n,v in original.items()},original_bodies_sha256=untouched,
        original_fused_words={hex(at):hex(op) for at,op in fused.items()},arithmetic_rewrite=arithmetic,casts=casts,implicit_casts=implicit,
        GCC_empty_path_and_end_gap_repairs=True,GCC_cached_search=True,LLVM_sha256=sha(ir),generated_source_sha256={p.name:sha(p) for p in (src,flat,rz,cast,final)})
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original path helpers and GCC cached sampling linked; qualification pending.')
if __name__=='__main__':main()
