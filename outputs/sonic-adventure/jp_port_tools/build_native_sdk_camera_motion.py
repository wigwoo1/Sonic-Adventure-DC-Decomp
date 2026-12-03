"""Link the complete original camera-motion source and native SDK contracts."""
import argparse,copy,hashlib,json,re,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols
from build_native_sdk_motion import convert_casts
from build_native_event_camera import implicit_integer_floats
from rewrite_sprite_float_operations import rewrite,span
from native_movie_plan import PIN

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def unsigned_float_casts(raw,tree,names):
    # SHC's camera samplers convert a keyframe difference with FLOAT, taking
    # its signed 32-bit bit pattern. This is not a generic unsigned converter.
    edits={}
    def visit(node):
        if node.get('kind')=='CStyleCastExpr' and node.get('castKind')=='IntegralToFloating':
            child=node['inner'][0];t=child['type'];t=t.get('desugaredQualType',t['qualType'])
            if t in ('unsigned int','unsigned long'):
                a,b=span(node),span(child);assert a and b
                edits[a]=b'jp_sdk_motion_from_int((int32_t)('+raw[b[0]:b[1]]+b'))'
        for child in node.get('inner',[]):visit(child)
    for node in tree['inner']:
        if node.get('kind')=='FunctionDecl' and node.get('name') in names:
            for body in node.get('inner',[]):
                if body.get('kind')=='CompoundStmt':visit(body)
    out=raw
    for (lo,hi),replacement in sorted(edits.items(),reverse=True):out=out[:lo]+replacement+out[hi:]
    return out,len(edits)

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    link=b['event_camera_build']['command'][:];kept={x:sha(x) for x in link if x.endswith('.obj')}
    providers={s['name'] for obj in kept for s in coff_symbols(Path(obj)) if s['section']>0}
    public=['njCameraAction','njCameraMotion','njRotate','njTranslateViewAbsolute','njPointCameraInterest','njRollCameraInterest','njSetCameraAngle','njSetCamera']
    assert not (set(public)|{'_nj_camera_matrix_'})&providers
    assert {'njUnitVector','njSetView','jp_sdk_motion_sum','jp_sdk_motion_from_int','jp_action_fsrra','njTan'}<=providers
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';original={}
    refs=['njCameraMotion','njTranslateViewAbsolute','njPointCamereInterest','njRollCameraInterest','njSetCameraAngle','njSetCamera','njRotate']
    for n in ['sdk/ninja/'+v+'.c' for v in refs]+['sdk/ninja/njmotion_zam.h','sdk/ninja/njGlobal.c']:
        original[n]=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+n]);assert original[n]==(u/n).read_bytes()
    raw=original['sdk/ninja/njCameraMotion.c']
    include=b'#ifdef GCC\n#include "ninja/njmotion_zam.h"\n#endif\n';assert raw.count(include)==1
    raw=raw.replace(include,b'')
    prefix=b'''#define GCC 1
#include "jp_native_sprite_numeric.h"
#include "jp_native_action_numeric.h"
#include <stdint.h>
#include <string.h>
__declspec(dllexport) float jp_sdk_motion_from_int(int32_t);
__declspec(dllexport) int32_t jp_sdk_motion_to_int(float);
void jp_sdk_motion_sum(float *,float *,float *,float *,float,float,float,float,float *);
#define _builtin_fsrra jp_action_fsrra
static void weighted_sum(Float *a,Float *b,Float *c,Float *d,Float wa,Float wb,Float wc,Float wd,Float *out)
{jp_sdk_motion_sum(a,b,c,d,wa,wb,wc,wd,out);}
'''
    anchor=b'#include <sg_xpt.h>\n';assert raw.count(anchor)==1;raw=raw.replace(anchor,anchor+prefix)
    names=re.findall(rb'^(?:static )?(?:void)\s+(\w+)\([^;]*?\)\r?\n\{',raw,re.M)
    names=list(dict.fromkeys(x.decode() for x in names));assert len(names)>10
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    sdk=b['event_queues_build']['compile_commands'][0];sdk=sdk[:sdk.index('-c')];commands=[]
    def run(cmd,label):
        x=subprocess.run(cmd,capture_output=True);(d/(label+'.log')).write_bytes(x.stderr);commands.append(cmd)
        assert x.returncode==0 and not x.stderr,(label,x.stderr.decode(errors='replace'));return x.stdout
    src=d/'external_camera_motion.c';src.write_bytes(raw)
    flat=d/'camera_motion_flat.c';flat.write_bytes(run(sdk+['-E','-P',str(src)],'preprocess'))
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(flat)],'ast'))
    adapted,arithmetic=rewrite(flat.read_bytes(),tree,names);rz=d/'camera_motion_rz.c';rz.write_bytes(adapted)
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(rz)],'unsigned_ast'))
    adapted,unsigned=unsigned_float_casts(adapted,tree,names);unsigned_path=d/'camera_motion_unsigned.c';unsigned_path.write_bytes(adapted)
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(unsigned_path)],'cast_ast'))
    adapted,casts=convert_casts(adapted,tree,names);cast=d/'camera_motion_casts.c';cast.write_bytes(adapted)
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(cast)],'implicit_ast'))
    adapted,implicit=implicit_integer_floats(adapted,tree,names)
    final=d/'camera_motion_native.c';final.write_bytes(adapted+b'''
__declspec(dllexport) void jp_test_sdk_camera_working(NJS_CAMERA *out){memcpy(out,&working_camera,sizeof working_camera);}
''')
    objects=[]
    for source,tag in [(final,'camera_motion'),(r/'outputs/sonic-adventure/native/jp_native_camera_motion_values.c','camera_values')]:
        obj=d/(tag+'.obj');run(sdk+['-c',str(source),'-o',str(obj)],tag+'_compile');objects.append(obj)
        ir=d/(tag+'.ll');run(sdk+['-S','-emit-llvm',str(source),'-o',str(ir)],tag+'_llvm')
        assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
    for obj in objects:link.insert(link.index('-o'),str(obj))
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for name in public:link+=['-Xlinker','/export:'+name]
    link+=['-Xlinker','/export:_nj_camera_matrix_,DATA']
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]));run([link[0],'@'+str(rsp)],'link')
    for p,h in kept.items():assert sha(p)==h
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    authored=[Path(__file__).resolve(),r/'outputs/sonic-adventure/native/jp_native_camera_motion_values.c']
    out['authored_source_sha256'].update({p.relative_to(r).as_posix():sha(p) for p in authored})
    original_core=original['sdk/ninja/njCameraMotion.c']
    out['sdk_camera_motion_build']=dict(command=link,commands=commands,private_only=True,runtime_verified=False,
        baseline_sha256=sha(base/'build_verification.json'),upstream_commit=PIN,original_source_sha256={n:hashlib.sha256(v).hexdigest() for n,v in original.items()},
        original_bodies_sha256={n:hashlib.sha256(function(original_core,n)).hexdigest() for n in names if n!='weighted_sum'},
        public_functions=public,arithmetic_rewrite=arithmetic,unsigned_keyframe_float_casts=unsigned,explicit_casts=casts,implicit_integer_to_float_casts=implicit,
        kept_objects_sha256=kept,new_objects_sha256={str(p):sha(p) for p in objects},
        generated_source_sha256={p.name:sha(p) for p in d.iterdir() if p.suffix in ('.c','.ll')})
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Complete SDK camera-motion source and eight public services linked.',flush=True)

if __name__=='__main__':main()
