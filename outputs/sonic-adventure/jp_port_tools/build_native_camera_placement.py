"""Extend the original shared camera owner with real placement/easing bodies."""
import argparse,copy,hashlib,json,re,shutil,struct,subprocess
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
    link=b['camera_support_build']['command'][:];all_objects={p:sha(p) for p in link if p.endswith('.obj')}
    old=next(Path(p) for p in all_objects if Path(p).name=='camera_overrides.obj')
    old_source=old.parent/'external_camera_overrides.c'
    assert sha(old_source)==b['camera_overrides_build']['generated_source_sha256']
    existing={}
    for p in all_objects:
        for s in coff_symbols(Path(p)):
            if s['section']>0:existing.setdefault(s['name'],[]).append(p)
    names=['camera_place_at_angles','camera_place_look_at','camera_place_from_target',
           'camera_adjust_is_c','camera_set_type','camera_ease']
    assert not set(names)&set(existing)
    assert all(existing[n]==[str(old)] for n in ('camera_control_record','camera_state_record','camera_state'))
    assert all(len(existing[n])==1 for n in ('jp_pad_atan2','jp_sdk_math_errno'))
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';original={}
    for p in ('src/camera/camera.c','src/system/util.h','sdk/runtime/atan2f.c','sdk/runtime/_i_atn2s.c'):
        raw=(u/p).read_bytes();assert raw==subprocess.check_output(['git','-C',str(u),'show',PIN+':'+p]);original[p]=raw
    raw=original['src/camera/camera.c'];bodies={n:function(raw,n) for n in names}
    binary=Path(b['shadow_build']['original_binary']);assert sha(binary)==b['shadow_build']['original_binary_sha256'];image=binary.read_bytes()
    fused={0x8c01b59a:0xf2fe,0x8c01b62a:0xfc3e,0x8c01b640:0xfc3e,
           0x8c01c856:0xf13e,0x8c01c86c:0xf13e,0x8c01c884:0xf13e}
    for at,op in fused.items():assert struct.unpack_from('<H',image,at-0x8c010000)[0]==op
    # Original instruction traces establish which product is fused. Merely
    # disabling host contraction would round these expressions twice.
    adapted_bodies=dict(bodies)
    for axis,trig in (('x','njSin'),('z','njCos')):
        before=('camera_state->target.'+axis+' + (across * '+trig+'(camera_state->ang_y))').encode()
        after=('jp_camera_fmac(across, '+trig+'(camera_state->ang_y), camera_state->target.'+axis+')').encode()
        assert adapted_bodies['camera_place_from_target'].count(before)==1
        adapted_bodies['camera_place_from_target']=adapted_bodies['camera_place_from_target'].replace(before,after)
    before=b'(dx * dx) + (dz * dz)';assert adapted_bodies['camera_place_look_at'].count(before)==1
    adapted_bodies['camera_place_look_at']=adapted_bodies['camera_place_look_at'].replace(before,b'jp_camera_fmac(dx, dx, (dz * dz))')
    for axis in ('x','y','z'):
        pattern=(rb'from->'+axis.encode()+rb' \+ \(\(pos->'+axis.encode()+rb' - from->'+axis.encode()+rb'\) \* \(Float\)\(EASE_STEPS - camera_ease_left\) \*\s*\(1.0F / EASE_STEPS\)\)')
        replacement=('jp_camera_fmac((1.0F / EASE_STEPS), ((pos->'+axis+' - from->'+axis+') * (Float)(EASE_STEPS - camera_ease_left)), from->'+axis+')').encode()
        adapted_bodies['camera_ease'],count=re.subn(pattern,lambda _:replacement,adapted_bodies['camera_ease']);assert count==1
    ease=re.search(rb'^#define EASE_STEPS [^\r\n]+',raw,re.M).group()
    counter=re.search(rb'^static Sint32 camera_ease_left = [^\r\n]+;',raw,re.M).group()
    assert ease==b'#define EASE_STEPS 30' and counter==b'static Sint32 camera_ease_left = 0;'
    # This private value has no original production reset/assignment elsewhere.
    assert len(re.findall(rb'\bcamera_ease_left\s*=',raw))==1
    radians=re.search(rb'^#define ANGLE_PER_RADIAN (0x[^\r\n]+)',original['src/system/util.h'],re.M).group(1)
    source=old_source.read_bytes()+b'''\n#include <mathf.h>
#include "system/util.h"
#include "jp_native_sprite_numeric.h"
float jp_sdk_motion_from_int(int32_t);
int32_t jp_sdk_motion_to_int(float);
float jp_camera_atan2(float,float);
float jp_camera_fmac(float,float,float);
#define atan2f jp_camera_atan2
#undef ANGLE_PER_RADIAN
'''+b'#define ANGLE_PER_RADIAN '+radians+b'F\n'+ease+b'\n'+counter+b'\n'+b'\n'.join(adapted_bodies.values())
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle);commands=[]
    sdk=b['event_queues_build']['compile_commands'][0];sdk=sdk[:sdk.index('-c')];sdk+=['-Wno-missing-braces']
    def run(cmd,label):
        x=subprocess.run(cmd,capture_output=True);(d/(label+'.log')).write_bytes(x.stderr);commands.append(cmd)
        assert not x.returncode and not x.stderr,(label,x.stderr.decode(errors='replace'));return x.stdout
    src=d/'external_camera_with_placement.c';src.write_bytes(source)
    flat=d/'placement_flat.c';flat.write_bytes(run(sdk+['-E','-P',str(src)],'preprocess'))
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(flat)],'ast'))
    adapted,arithmetic=rewrite(flat.read_bytes(),tree,names);rz=d/'placement_rz.c';rz.write_bytes(adapted)
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(rz)],'cast_ast'))
    adapted,casts=convert_casts(adapted,tree,names)
    final=d/'placement_native.c';final.write_bytes(adapted+b'\n#include "test_native_camera_placement.h"\n')
    obj=d/'camera_overrides.obj';run(sdk+['-c',str(final),'-o',str(obj)],'compile')
    ir=d/'placement.ll';run(sdk+['-S','-emit-llvm',str(final),'-o',str(ir)],'llvm')
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
    link[link.index(str(old))]=str(obj);link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    wrapper=r/'outputs/sonic-adventure/native/jp_native_camera_atan2.c';wrapper_obj=d/'camera_atan2.obj'
    run(sdk+['-c',str(wrapper),'-o',str(wrapper_obj)],'atan2_compile');link.insert(link.index('-o'),str(wrapper_obj))
    for n in names:link+=['-Xlinker','/export:'+n]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]));run([link[0],'@'+str(rsp)],'link')
    for p,h in all_objects.items():assert sha(p)==h
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    authored=[Path(__file__).resolve(),wrapper,r/'outputs/sonic-adventure/native/test_native_camera_placement.h',
        r/'outputs/sonic-adventure/jp_port_tools/verify_native_camera_placement.py']
    out['authored_source_sha256'].update({p.relative_to(r).as_posix():sha(p) for p in authored})
    out['camera_placement_build']=dict(command=link,commands=commands,upstream_commit=PIN,private_only=True,runtime_verified=False,
        baseline_sha256=sha(base/'build_verification.json'),kept_objects_sha256={p:h for p,h in all_objects.items() if p!=str(old)},
        replaced_objects_sha256={str(old):all_objects[str(old)]},new_objects_sha256={str(obj):sha(obj),str(wrapper_obj):sha(wrapper_obj)},functions=names,
        original_source_sha256={p:hashlib.sha256(v).hexdigest() for p,v in original.items()},
        original_bodies_sha256={n:hashlib.sha256(v).hexdigest() for n,v in bodies.items()},previous_camera_owner_source_sha256=sha(old_source),
        original_binary_sha256=sha(binary),original_fused_instruction_words={hex(at):hex(op) for at,op in fused.items()},
        adapted_bodies_sha256={n:hashlib.sha256(v).hexdigest() for n,v in adapted_bodies.items()},
        arithmetic_rewrite=arithmetic,cast_rewrite=casts,LLVM_sha256=sha(ir),
        generated_source_sha256={p.name:sha(p) for p in (src,flat,rz,final)},
        single_original_camera_state_owner=True,production_easing_counter_initial_zero_preserved=True,
        reused_atan2_value_and_errno_owners={n:existing[n][0] for n in ('jp_pad_atan2','jp_sdk_math_errno')},
        original_atan2_semantics_scoped_to_new_camera_helpers=True)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Six original placement/easing helpers linked in extended camera owner; qualification pending.',flush=True)

if __name__=='__main__':main()
