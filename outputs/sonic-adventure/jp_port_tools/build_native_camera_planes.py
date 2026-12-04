"""Recover five pinned SDK plane functions for the real camera task closure."""
import argparse,hashlib,json,re,shutil,struct,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols
from rewrite_sprite_float_operations import rewrite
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
    names=['njIsParalellL2PL','njIsParalellPL2PL','njDistanceP2PL','njDistanceL2PL','njDistancePL2PL'];assert not set(names)&providers
    assert {'jp_action_fsrra','jp_sprite_multiply','jp_sprite_divide'}<=providers
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';original={}
    for name in names+['njSqrt']:
        path='sdk/ninja/'+name+'.c';raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+path]);assert raw==(u/path).read_bytes();original[path]=raw
    pin=json.loads((r/'outputs/sonic-adventure/jp_port_tools/jp_camera_external_inputs.json').read_bytes());assert sha(binary)==pin['original_binary_sha256'];image=binary.read_bytes()
    operations={0x8c622390:0xf24d,0x8c622544:0xf24d,0x8c6226e2:0xf24d,0x8c622706:0xf24d,0x8c627d9e:0xf07d,0x8c627da6:0xf07d}
    for at,word in operations.items():assert struct.unpack_from('<H',image,at-0x8c010000)[0]==word
    bodies={name:function(original['sdk/ninja/'+name+'.c'],name) for name in names}
    # SHC multiplies first and then negates in these four plane constants.
    # This matters for the sign of its canonical NaN as well as signed zero.
    for name,variables in (('njDistanceP2PL',['pl']),('njDistanceL2PL',['pl']),('njDistancePL2PL',['pl1','pl2'])):
        for v in variables:
            old=('(-'+v+'->vx * '+v+'->px)').encode();new=('-('+v+'->vx * '+v+'->px)').encode()
            assert bodies[name].count(old)==1;bodies[name]=bodies[name].replace(old,new)
    prefix=b'''#include <string.h>
#include <ninja.h>
#include <sg_xpt.h>
#include "jp_native_sprite_numeric.h"
#include "jp_native_action_numeric.h"
static Float jp_plane_abs(Float value)
{
    uint32_t word;
    memcpy(&word,&value,4);word&=0x7fffffffu;memcpy(&value,&word,4);
    return value;
}
static Float jp_plane_invert_sqrt(Float value)
{
    if(jp_sprite_lt(value,0.0F))return jp_sprite_negate(jp_action_fsrra(jp_plane_abs(value)));
    return jp_action_fsrra(value);
}
#undef njAbs
#define njAbs jp_plane_abs
#define njInvertSqrt jp_plane_invert_sqrt
#define SQUARE(n) ((n)*(n))
'''
    d.mkdir();sdk=b['commands'][0]['command'];sdk=sdk[:sdk.index('-c')];commands=[]
    def run(cmd,label):
        p=subprocess.run(cmd,capture_output=True);(d/(label+'.stderr')).write_bytes(p.stderr);commands.append(dict(command=cmd,exit_code=p.returncode,diagnostic_bytes=len(p.stderr)))
        assert not p.returncode and not p.stderr,(label,p.stderr.decode(errors='replace')[-5000:]);return p.stdout
    src=d/'external_planes.c';src.write_bytes(prefix+b'\n'.join(bodies.values()))
    flat=d/'flat.c';flat.write_bytes(run(sdk+['-E','-P',str(src)],'preprocess'))
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(flat)],'ast'))
    adapted,stats=rewrite(flat.read_bytes(),tree,names);final=d/'native.c';final.write_bytes(adapted)
    obj=d/'planes.obj';run(sdk+['-c',str(final),'-o',str(obj)],'compile');ir=d/'native.ll';run(sdk+['-S','-emit-llvm',str(final),'-o',str(ir)],'llvm')
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
    defined={s['name'] for s in coff_symbols(obj) if s['section']>0 and not s['name'].startswith('__')};assert defined==set(names) and not defined&providers
    test=r/'outputs/sonic-adventure/native/test_native_camera_planes.c';test_obj=d/'test_planes.obj';run(sdk+['-c',str(test),'-o',str(test_obj)],'test_compile')
    bundle=d/'runtime-bundle';bundle.mkdir()
    for p in Path(b['frames_DLL']).parent.glob('*.dll'):
        if p.name!='jp_native_frames.dll':shutil.copy2(p,bundle/p.name)
    for object_path in (obj,test_obj):link.insert(link.index('-o'),str(object_path))
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for name in names:link+=['-Xlinker','/export:'+name]
    rsp=d/'runtime-link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]));run([link[0],'@'+str(rsp)],'link')
    for p,h in kept.items():assert sha(p)==h
    report=dict(status='ORIGINAL_CAMERA_PLANE_FAMILY_LINKED_RUNTIME_PENDING',frames_DLL=str(bundle/'jp_native_frames.dll'),frames_DLL_sha256=sha(bundle/'jp_native_frames.dll'),
        baseline=str(base),baseline_receipt_sha256=sha(base/'verification.json'),upstream_commit=PIN,authored_builder_sha256=sha(__file__),functions=names,
        original_source_sha256={p:sha(v) for p,v in original.items()},original_bodies_sha256={n:sha(function(original['sdk/ninja/'+n+'.c'],n)) for n in names},
        original_binary_sha256=sha(binary),original_operation_words={hex(k):hex(v) for k,v in operations.items()},arithmetic_rewrite=stats,
        generated_source_sha256={p.name:sha(p) for p in (src,flat,final,ir)},new_objects_sha256={str(p):sha(p) for p in (obj,test_obj)},
        authored_test_source_sha256=sha(test),commands=commands,kept_objects_sha256=kept,private_only=True,runtime_verified=False,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print('Five original SDK plane functions linked with existing numeric/state owners.')

if __name__=='__main__':main()
