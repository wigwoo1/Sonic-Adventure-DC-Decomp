"""Recover the original event camera using existing camera/numeric owners."""
import argparse,copy,hashlib,json,re,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols
from build_native_sdk_motion import convert_casts
from rewrite_sprite_float_operations import rewrite,span
from native_movie_plan import PIN


def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def implicit_integer_floats(raw,tree,names):
    replacements={}
    def visit(node):
        if node.get('kind')=='ImplicitCastExpr' and node.get('castKind')=='IntegralToFloating':
            target=node['type'];assert target.get('desugaredQualType',target['qualType'])=='float',target
            child=node['inner'][0];t=child['type'];t=t.get('desugaredQualType',t['qualType'])
            assert t in ('int','long','short','unsigned short','signed char','unsigned char'),t
            s=span(node);assert s and span(child)==s
            replacements[s]=b'jp_sdk_motion_from_int('+raw[s[0]:s[1]]+b')'
        for child in node.get('inner',[]):visit(child)
    for node in tree['inner']:
        if node.get('kind')=='FunctionDecl' and node.get('name') in names:
            for body in node.get('inner',[]):
                if body.get('kind')=='CompoundStmt':visit(body)
    # Conversion spans are complete integer expressions; no FP conversion can
    # be nested within their own integer value. Refuse any unexpected overlap.
    rows=sorted(replacements);assert all(rows[i-1][1]<=rows[i][0] for i in range(1,len(rows)))
    out=raw
    for s in reversed(rows):out=out[:s[0]]+replacements[s]+out[s[1]:]
    return out,len(rows)


def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    link=b['camera_overrides_build']['command'][:];kept={x:sha(x) for x in link if x.endswith('.obj')};providers={}
    for obj in kept:
        for s in coff_symbols(Path(obj)):
            if s['section']>0:providers.setdefault(s['name'],[]).append(obj)
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';original={}
    for n in ('src/event/play.c','src/camera/modes.c','src/system/util.h','sdk/include/ninja.h'):
        original[n]=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+n]);assert original[n]==(u/n).read_bytes()
    raw=original['src/event/play.c'];region=raw[raw.index(b'static int event_ease_int('):raw.index(b'void event_talk_start(')]
    names=re.findall(rb'^(?:static )?(?:int|Float|Bool|void)\s+(\w+)\(',region,re.M);names=[x.decode() for x in names]
    assert len(names)==len(set(names)) and len(names)>25
    bodies={n:function(raw,n) for n in names};bodies['camera_step_event']=function(original['src/camera/modes.c'],'camera_step_event');names=list(bodies)
    public=[n for n,v in bodies.items() if not v.startswith(b'static ')]
    assert not (set(public)|{'event_camera'})&set(providers)
    assert all(len(providers.get(n,[]))==1 for n in ('camera_work','camera_state','camera_override','camera_restore'))
    # The conversion bridges were qualified in an earlier independent SDK
    # motion package. Import only their three pure-value objects, not that
    # package's original motion functions or shared state owners.
    legacy_path=r/'outputs/sonic-adventure/analysis/jp_native_sdk_motion_build.json'
    legacy=json.loads(legacy_path.read_bytes())['sdk_motion_recipe']['new_objects_sha256']
    reused_numeric={}
    for name in ('sdk_motion_numeric.obj','sdk_motion_float.obj','sdk_motion_truncate.obj'):
        old_obj=next(Path(x) for x in legacy if Path(x).name==name);assert sha(old_obj)==legacy[str(old_obj)]
        reused_numeric[str(old_obj)]=sha(old_obj);link.insert(link.index('-o'),str(old_obj))
    assert not {'jp_sdk_motion_from_int','jp_sdk_motion_to_int','sa_sh4_float_i32','sa_sh4_truncate_i32'}&set(providers)
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    prefix=b'''#include <string.h>
#undef NULL
#include <mathf.h>
#include "system/task.h"
#include "system/thread.h"
#include "system/bitmap.h"
#include "system/util.h"
#include "camera/camera.h"
#include "event/event.h"
#include "event/play.h"
#include "jp_native_sprite_numeric.h"
__declspec(dllexport) float jp_sdk_motion_from_int(int32_t);
__declspec(dllexport) int32_t jp_sdk_motion_to_int(float);
#define GCC 1
#define FOV NJM_DEG_ANG(70)
'''
    # GCC's -m4-single-only makes double binary32. Keep the established host
    # header ABI and select the original GCC folded radians constant; spell
    # the two degree-macro literals as binary32 on Windows as well.
    radians=re.search(rb'^#define ANGLE_PER_RADIAN (0x[^\r\n]+)',original['src/system/util.h'],re.M).group(1)
    degrees=re.search(rb'^#define NJM_DEG_ANG\(n\) [^\r\n]+',original['sdk/include/ninja.h'],re.M).group()
    assert degrees.count(b'.0')==2
    degrees=degrees.replace(b'.0',b'.0F')
    prefix+=b'#undef ANGLE_PER_RADIAN\n#define ANGLE_PER_RADIAN '+radians+b'F\n#undef NJM_DEG_ANG\n'+degrees+b'\n'
    for n in ('event','event_thread'):
        prefix+=re.search(rb'^struct '+n.encode()+rb' \{.*?^\};',raw,re.M|re.S).group()+b'\n'
    prefix+=b'struct event_camera event_camera;\nstatic Sint8 event_camera_hold;\nstatic void event_camera_step_pos(void);\nstatic void event_camera_step_ang(void);\nstatic void event_camera_step_fov(void);\n'
    src=d/'external_event_camera.c';src.write_bytes(prefix+b'\n'.join(bodies.values()))
    sdk=b['event_queues_build']['compile_commands'][0];sdk=sdk[:sdk.index('-c')];commands=[]
    def run(cmd,label):
        x=subprocess.run(cmd,capture_output=True);(d/(label+'.log')).write_bytes(x.stderr);assert x.returncode==0 and not x.stderr,(label,x.stderr.decode(errors='replace'));commands.append(cmd);return x.stdout
    flat=d/'camera_flat.c';flat.write_bytes(run(sdk+['-E','-P',str(src)],'preprocess'))
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(flat)],'ast'))
    adapted,arithmetic=rewrite(flat.read_bytes(),tree,names);rz=d/'camera_rz.c';rz.write_bytes(adapted)
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(rz)],'cast_ast'))
    adapted,casts=convert_casts(adapted,tree,names);cast=d/'camera_casts.c';cast.write_bytes(adapted)
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(cast)],'implicit_ast'))
    adapted,implicit=implicit_integer_floats(adapted,tree,names)
    final=d/'camera_native.c';final.write_bytes(adapted+b'''
__declspec(dllexport) int jp_test_event_camera_hold(int value){int old=event_camera_hold;event_camera_hold=(Sint8)value;return old;}
__declspec(dllexport) float jp_test_event_camera_ease_float(int e,int n,int i,float a,float b){return event_ease_float((enum event_ease)e,n,i,a,b);}
__declspec(dllexport) int jp_test_event_camera_ease_int(int e,int n,int i,int a,int b){return event_ease_int((enum event_ease)e,n,i,a,b);}
__declspec(dllexport) int jp_test_event_camera_ease_ang(int e,int n,int i,int a,int b){return event_ease_ang((enum event_ease)e,n,i,a,b);}
''')
    obj=d/'event_camera.obj';run(sdk+['-Wno-missing-braces','-c',str(final),'-o',str(obj)],'compile')
    ir=d/'camera_native.ll';run(sdk+['-S','-emit-llvm',str(final),'-o',str(ir)],'llvm')
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
    fixture=r/'outputs/sonic-adventure/native/test_native_event_camera.c';fixture_obj=d/'test_event_camera.obj'
    run(sdk+['-Wno-missing-braces','-c',str(fixture),'-o',str(fixture_obj)],'fixture')
    for x in (obj,fixture_obj):link.insert(link.index('-o'),str(x))
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in public:link+=['-Xlinker','/export:'+n]
    link+=['-Xlinker','/export:event_camera,DATA']
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]));run([link[0],'@'+str(rsp)],'link')
    for x,h in kept.items():assert sha(x)==h,x
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    authored=[fixture,Path(__file__).resolve()]+[r/'outputs/sonic-adventure/jp_port_tools'/n for n in ('verify_native_event_camera.py','verify_native_menu_entry.py')]
    out['authored_source_sha256'].update({x.relative_to(r).as_posix():sha(x) for x in authored})
    out['event_camera_build']=dict(command=link,commands=commands,private_only=True,runtime_verified=False,
        baseline_sha256=sha(base/'build_verification.json'),original_source_sha256={n:hashlib.sha256(v).hexdigest() for n,v in original.items()},
        original_bodies_sha256={n:hashlib.sha256(v).hexdigest() for n,v in bodies.items()},public_functions=public,
        arithmetic_rewrite=arithmetic,explicit_casts=casts,implicit_integer_to_float_casts=implicit,
        single_precision_radians_literal=radians.decode()+'F',degree_macro=degrees.decode(),
        generated_source_sha256={x.name:sha(x) for x in (src,flat,rz,cast,final,ir)},kept_objects_sha256=kept,
        reused_qualified_numeric_objects_sha256=reused_numeric,reused_numeric_build_proof_sha256=sha(legacy_path))
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print(len(public),'original camera APIs and original mode callback linked with bounded value services.',flush=True)


if __name__=='__main__':main()
