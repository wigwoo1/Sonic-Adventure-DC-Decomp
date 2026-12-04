"""Link original model-height/strip closure and expose existing exact asin."""
import argparse,hashlib,json,re,shutil,struct,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols
from rewrite_sprite_float_operations import rewrite
from build_native_sdk_motion import convert_casts
from native_movie_plan import PIN
def sha(p):return hashlib.sha256(p if isinstance(p,bytes) else Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','binary','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,binary,d=(getattr(a,n).resolve() for n in ('workspace','baseline','binary','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    link=[b['commands'][-1]['command'][0]]+[json.loads(v) for v in (base/'runtime-link.rsp').read_text().splitlines()]
    kept={p:sha(p) for p in link if p.endswith('.obj')};providers={s['name'] for p in kept for s in coff_symbols(Path(p)) if s['section']>0}
    assert not {'polygon_find_model_heights','jp_camera_asin','jp_rz_camera_asin'}&providers
    assert {'njUnitVector','njScalor','jp_camera_atan2','jp_sdk_motion_to_int','jp_rz_camera_acos'}<=providers
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';original={}
    for p in ('src/collision/polygon.c','src/system/util.h','sdk/runtime/asinf.c','sdk/runtime/_i_asins.c'):
        raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+p]);assert raw==(u/p).read_bytes();original[p]=raw
    pin=json.loads((r/'outputs/sonic-adventure/jp_port_tools/jp_camera_external_inputs.json').read_bytes());assert sha(binary)==pin['original_binary_sha256'];image=binary.read_bytes()
    pools={0x8c02d548:0x4622f986,0x8c02d768:0x38d1b716}
    for at,word in pools.items():assert struct.unpack_from('<I',image,at-0x8c010000)[0]==word
    raw=original['src/collision/polygon.c'];names=['triangle_normal','strip_next','strip_next_plain','strip_next_moved','polygon_find_model_heights']
    bodies={n:function(raw,n) for n in names};original_bodies={n:sha(v) for n,v in bodies.items()}
    before=b'0.01F * 0.01F';assert bodies[names[-1]].count(before)==1
    exact=(struct.unpack('<f',struct.pack('<I',pools[0x8c02d768]))[0].hex()+'F').encode();bodies[names[-1]]=bodies[names[-1]].replace(before,exact)
    prefix=raw[:raw.index(b'/* a ball\'s sweep over the models')]
    degree=re.search(rb'^#define ANGLE_PER_RADIAN (0x[^\r\n]+)',original['src/system/util.h'],re.M).group(1)
    prefix+=b'''#include "jp_native_sprite_numeric.h"
float jp_sdk_motion_from_int(int32_t);
int32_t jp_sdk_motion_to_int(float);
float jp_camera_atan2(float,float);
float jp_camera_asin(float);
#define atan2f jp_camera_atan2
#define asinf jp_camera_asin
#undef ANGLE_PER_RADIAN
'''+b'#define ANGLE_PER_RADIAN '+degree+b'F\n'
    d.mkdir();commands=[];sdk=b['commands'][0]['command'];sdk=sdk[:sdk.index('-E') if '-E' in sdk else sdk.index('-c')]
    def run(cmd,label):
        p=subprocess.run(cmd,capture_output=True);(d/(label+'.stderr')).write_bytes(p.stderr);commands.append(dict(command=cmd,exit_code=p.returncode,diagnostic_bytes=len(p.stderr)))
        assert not p.returncode and not p.stderr,(label,p.stderr.decode(errors='replace')[-6000:]);return p.stdout
    src=d/'external_model_heights.c';src.write_bytes(prefix+b'\n'.join(bodies.values()))
    flat=d/'flat.c';flat.write_bytes(run(sdk+['-E','-P',str(src)],'preprocess'))
    def ast(p,label):return json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(p)],label))
    adapted,stats=rewrite(flat.read_bytes(),ast(flat,'ast'),names);rz=d/'rz.c';rz.write_bytes(adapted)
    adapted,casts=convert_casts(adapted,ast(rz,'cast_ast'),names);final=d/'native.c';final.write_bytes(adapted)
    obj=d/'model_heights.obj';run(sdk+['-c',str(final),'-o',str(obj)],'compile');ir=d/'native.ll';run(sdk+['-S','-emit-llvm',str(final),'-o',str(ir)],'llvm')
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
    # Recompile the exact existing authored owner with an appended public asin
    # boundary. Its old source and object stay intact; no second errno owner.
    old_math=r/'work/sonic-adventure/jp-native-camera-v1/camera_math.obj';assert str(old_math) in kept
    old_recipe=json.loads((old_math.parent/'build_verification.json').read_bytes())
    assert old_recipe['production_objects_sha256']['camera_math.obj']==sha(old_math)
    math_source=r/'outputs/sonic-adventure/native/jp_ninja_camera_math_rz.c';extension=r/'outputs/sonic-adventure/native/jp_native_camera_asin_extension.inc'
    assert sha(math_source)==old_recipe['authored_source_sha256'][math_source.relative_to(r).as_posix()]
    math_c=d/'extended_camera_math.c';math_c.write_text('#include '+json.dumps(math_source.as_posix())+'\n#include '+json.dumps(extension.as_posix())+'\n')
    recipe=next(c['command'] for c in old_recipe['commands'] if '-c' in c['command'] and c['command'][-1]==str(old_math))
    math_obj=d/'camera_math.obj';run(recipe[:recipe.index('-c')]+['-c',str(math_c),'-o',str(math_obj)],'math_compile')
    test=r/'outputs/sonic-adventure/native/test_native_model_heights.c';test_obj=d/'test_layout.obj';run(sdk+['-c',str(test),'-o',str(test_obj)],'test_compile')
    defined={s['name'] for s in coff_symbols(obj) if s['section']>0 and s['function']};assert defined=={'polygon_find_model_heights'} and not defined&providers
    link[link.index(str(old_math))]=str(math_obj)
    bundle=d/'runtime-bundle';bundle.mkdir()
    for p in Path(b['frames_DLL']).parent.glob('*.dll'):
        if p.name!='jp_native_frames.dll':shutil.copy2(p,bundle/p.name)
    for p in (obj,test_obj):link.insert(link.index('-o'),str(p))
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll');link+=['-Xlinker','/export:polygon_find_model_heights']
    rsp=d/'runtime-link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]));run([link[0],'@'+str(rsp)],'link')
    for p,h in kept.items():assert sha(p)==h
    result=dict(status='ORIGINAL_MODEL_HEIGHT_CLOSURE_LINKED_RUNTIME_PENDING',frames_DLL=str(bundle/'jp_native_frames.dll'),frames_DLL_sha256=sha(bundle/'jp_native_frames.dll'),
        baseline=str(base),baseline_receipt_sha256=sha(base/'verification.json'),upstream_commit=PIN,authored_builder_sha256=sha(__file__),functions=names,
        original_source_sha256={p:sha(v) for p,v in original.items()},original_bodies_sha256=original_bodies,original_binary_sha256=sha(binary),original_pool_words={hex(k):hex(v) for k,v in pools.items()},
        arithmetic_rewrite=stats,cast_rewrite=casts,kept_objects_sha256={p:h for p,h in kept.items() if p!=str(old_math)},replaced_objects_sha256={str(old_math):kept[str(old_math)]},
        new_objects_sha256={str(p):sha(p) for p in (obj,math_obj,test_obj)},reused_math_source_sha256=sha(math_source),math_extension_sha256=sha(extension),test_source_sha256=sha(test),
        generated_source_sha256={p.name:sha(p) for p in (src,flat,rz,final,ir,math_c)},commands=commands,
        single_original_math_errno_owner=True,private_only=True,runtime_verified=False,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(result,indent=2)+'\n');print('Original model-height query and three strip helpers linked; existing math owner extended for asin.')

if __name__=='__main__':main()
