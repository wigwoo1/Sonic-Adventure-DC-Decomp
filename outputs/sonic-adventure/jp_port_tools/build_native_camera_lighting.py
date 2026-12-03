"""Recover original camera_apply_view/light_apply using one source-file owner."""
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
    link=b['sdk_camera_motion_build']['command'][:];kept={x:sha(x) for x in link if x.endswith('.obj')}
    providers={s['name'] for obj in kept for s in coff_symbols(Path(obj)) if s['section']>0}
    public=['light_apply','njSetLightIntensity','njSetLightColor','njSetLightDirection','njSetLightAngle']
    assert not (set(public)|{'sources_file','light_ry','light_rz'})&providers
    assert {'view','njCameraAction','njTranslateViewAbsolute','draw_set_light','draw_take_point_lights','njSetEasyLight','njUnitVector'}<=providers
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';original={}
    paths=['src/camera/camera.c','src/save/card.c','src/main.h','sdk/include/ninja.h','sdk/include/njtypes.h','src/system/task.h',
        'sdk/ninja/njSetLightIntensity.c','sdk/ninja/njSetLightColor.c','sdk/ninja/njSetLightDirection.c','sdk/ninja/njSetLightAngle.c']
    for n in paths:
        original[n]=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+n]);assert original[n]==(u/n).read_bytes()
    card=original['src/save/card.c'];camera=original['src/camera/camera.c']
    group=card[card.index(b'struct sources_file {'):card.index(b'/* ADV02\'s Mystic Ruins')]
    assert group.count(b'} sources_file;')==1;group=group.replace(b'} sources_file;',b'};\nextern struct sources_file sources_file;')
    record=re.search(rb'^struct light_source \{.*?^\};',card,re.M|re.S).group()
    private=b''.join(re.search(rb'^static [^\r\n;]*\b'+n+rb';',card,re.M).group()+b'\n' for n in (b'light_world_dir',b'light_down',b'light_main'))
    degree=re.search(rb'^#define NJM_DEG_ANG\(n\) [^\r\n]+',original['sdk/include/ninja.h'],re.M).group().replace(b'.0',b'.0F')
    includes=b'''#include <string.h>
#undef NULL
#include <ninja.h>
#include "system/task.h"
#include "camera/camera.h"
#include "draw/light.h"
#include "draw/model.h"
#include "jp_native_sprite_numeric.h"
int32_t jp_sdk_motion_to_int(float);
'''
    includes+=re.search(rb'^extern NJS_VIEW view;',original['src/main.h'],re.M).group()+b'\n'
    enum=re.search(rb'^enum action_state \{.*?^\};',camera,re.M|re.S).group()
    pointer=re.search(rb'^static struct camera_control \*const camera_control = [^;]+;',camera,re.M).group()
    # SHC's shipped decimal constants differ from host nearest-rounding C
    # literals. Validate the actual MOVA pool words, then spell them exactly.
    binary=Path(b['shadow_build']['original_binary']);assert sha(binary)==b['shadow_build']['original_binary_sha256']
    image=binary.read_bytes();pool={}
    for at in range(0x8c013520,0x8c01360e,2):
        op=struct.unpack_from('<H',image,at-0x8c010000)[0]
        if op&0xff00==0xc700:
            address=((at+4)&~3)+4*(op&255);pool[address]=struct.unpack_from('<I',image,address-0x8c010000)[0]
    lighting_body=function(card,'light_apply');literals={}
    for text,word in [(b'0.1F',0x3dcccccc),(b'1.44F',0x3fb851eb)]:
        assert lighting_body.count(text)==1 and word in pool.values()
        exact=struct.unpack('<f',struct.pack('<I',word))[0].hex()+'F';lighting_body=lighting_body.replace(text,exact.encode())
        literals[text.decode()]=dict(word=hex(word),native_literal=exact,original_pool_addresses=[hex(k) for k,v in pool.items() if v==word])
    body=includes+b'#undef NJM_DEG_ANG\n'+degree+b'\n#define LIGHT_SOURCES 30\n#define LIGHT_INNER NJM_DEG_ANG(15)\n#define LIGHT_OUTER NJM_DEG_ANG(70)\n'
    body+=record+b'\n'+group+b'\n'+private+enum+b'\n'+pointer+b'\n'+lighting_body+function(camera,'camera_apply_view')
    body+=b'\n__declspec(dllexport) void jp_camera_apply_view(struct task_work *work){camera_apply_view(work);}\n'
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    sdk=b['event_queues_build']['compile_commands'][0];sdk=sdk[:sdk.index('-c')];commands=[];units={};objects=[]
    def run(cmd,label):
        x=subprocess.run(cmd,capture_output=True);(d/(label+'.log')).write_bytes(x.stderr);commands.append(cmd)
        assert x.returncode==0 and not x.stderr,(label,x.stderr.decode(errors='replace'));return x.stdout
    units_input=[('camera_lighting',body,['light_apply','camera_apply_view'])]
    for name in ('njSetLightIntensity','njSetLightColor','njSetLightDirection'):
        raw=original['sdk/ninja/'+name+'.c'];raw=raw.replace(b'#include <sg_xpt.h>',b'#include <sg_xpt.h>\n#include "jp_native_sprite_numeric.h"')
        units_input.append((name,raw,[name]+(['scale_color'] if name!='njSetLightDirection' else [])))
    for tag,raw,names in units_input:
        src=d/(tag+'_external.c');src.write_bytes(raw)
        flat=d/(tag+'_flat.c');flat.write_bytes(run(sdk+['-E','-P',str(src)],tag+'_preprocess'))
        tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(flat)],tag+'_ast'))
        adapted,stats=rewrite(flat.read_bytes(),tree,names)
        casts={}
        if tag=='camera_lighting':
            rz=d/(tag+'_rz.c');rz.write_bytes(adapted)
            tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(rz)],tag+'_cast_ast'))
            adapted,casts=convert_casts(adapted,tree,names)
        if tag=='camera_lighting':
            adapted+=b'\n#include "test_native_camera_lighting.h"\n'
        final=d/(tag+'_native.c');final.write_bytes(adapted)
        obj=d/(tag+'.obj');run(sdk+['-Wno-missing-braces','-c',str(final),'-o',str(obj)],tag+'_compile');objects.append(obj)
        ir=d/(tag+'.ll');run(sdk+['-Wno-missing-braces','-S','-emit-llvm',str(final),'-o',str(ir)],tag+'_llvm')
        assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
        units[tag]=dict(functions=names,arithmetic_rewrite=stats,cast_rewrite=casts,generated_source_sha256={p.name:sha(p) for p in (src,flat,final,ir)})
    src=r/'outputs/sonic-adventure/native/jp_native_light_angle.c';obj=d/'light_angle.obj'
    run(sdk+['-c',str(src),'-o',str(obj)],'light_angle_compile');objects.append(obj)
    ir=d/'light_angle.ll';run(sdk+['-S','-emit-llvm',str(src),'-o',str(ir)],'light_angle_llvm')
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
    # Native COFF aliases retain the original GCC grouped storage semantics.
    state=d/'lighting_state.s';state.write_text('.bss\n.p2align 2\n.globl sources_file\nsources_file:\n.zero 0x1650\n.globl light_ry\n.set light_ry, sources_file+0x5a0\n.globl light_rz\n.set light_rz, sources_file+0x5a4\n')
    obj=d/'lighting_state.obj';run([sdk[0],'--target=x86_64-pc-windows-msvc','-c',str(state),'-o',str(obj)],'state_compile');objects.append(obj)
    for obj in objects:link.insert(link.index('-o'),str(obj))
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in public:link+=['-Xlinker','/export:'+n]
    for n in ('sources_file','light_ry','light_rz'):link+=['-Xlinker','/export:'+n+',DATA']
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]));run([link[0],'@'+str(rsp)],'link')
    for p,h in kept.items():assert sha(p)==h
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    authored=[Path(__file__).resolve(),src,r/'outputs/sonic-adventure/native/test_native_camera_lighting.h']
    authored += [r/'outputs/sonic-adventure/jp_port_tools'/n for n in ('verify_native_camera_lighting.py','verify_native_menu_entry.py','verify_native_event_actor.py')]
    out['authored_source_sha256'].update({p.relative_to(r).as_posix():sha(p) for p in authored})
    out['camera_lighting_build']=dict(command=link,commands=commands,private_only=True,runtime_verified=False,upstream_commit=PIN,
        baseline_sha256=sha(base/'build_verification.json'),original_source_sha256={n:hashlib.sha256(v).hexdigest() for n,v in original.items()},
        original_bodies_sha256={n:hashlib.sha256(function(original[path],n)).hexdigest() for n,path in [('light_apply','src/save/card.c'),('camera_apply_view','src/camera/camera.c')]},
        public_functions=public,units=units,kept_objects_sha256=kept,new_objects_sha256={str(p):sha(p) for p in objects},
        native_grouped_source_alias_assembly_sha256=sha(state),light_angle_LLVM_sha256=sha(ir),source_group_file_bytes=0x1650,
        shipped_scalar_literals=literals,literal_reference_binary_sha256=sha(binary))
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original camera view/light application and shared native source-file aliases linked.',flush=True)

if __name__=='__main__':main()
