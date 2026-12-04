"""Link the original sphere/plane/block camera predicates with exact FMACs."""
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
    names=['sphere_holds_player','plane_crossed_by_player','block_holds_player'];assert not set(names)&providers
    assert {'player_get_history','njDistanceL2PL','njInvertMatrix','jp_camera_fmac'}<=providers
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';path='src/camera/camera.c'
    raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+path]);assert raw==(u/path).read_bytes()
    pin=json.loads((r/'outputs/sonic-adventure/jp_port_tools/jp_camera_external_inputs.json').read_bytes());assert sha(binary)==pin['original_binary_sha256'];image=binary.read_bytes()
    fused={0x8c01b07a:0xf24e,0x8c01b07e:0xf26e,0x8c01b136:0xf24e,0x8c01b13a:0xf26e,0x8c01b144:0xf2fe,
        0x8c01b39e:0xf24e,0x8c01b3a2:0xf26e,0x8c01b3ac:0xf2fe,0x8c01b3b0:0xf2ee}
    for at,word in fused.items():assert struct.unpack_from('<H',image,at-0x8c010000)[0]==word
    original={n:function(raw,n) for n in names};bodies={n:v.removeprefix(b'static ') for n,v in original.items()}
    for n in names:
        old=b'(dx * dx) + (dy * dy) + (dz * dz)';assert bodies[n].count(old)==1
        bodies[n]=bodies[n].replace(old,b'jp_camera_fmac(dz,dz,jp_camera_fmac(dx,dx,(dy*dy)))')
    for name,old,new in [('plane_crossed_by_player',b'(sx * sx) + (sy * sy)',b'jp_camera_fmac(sx,sx,(sy*sy))'),
        ('block_holds_player',b'(sx * sx) + (sy * sy) + (sz * sz)',b'jp_camera_fmac(sz,sz,jp_camera_fmac(sx,sx,(sy*sy)))')]:
        assert bodies[name].count(old)==1;bodies[name]=bodies[name].replace(old,new)
    plane=re.findall(rb'^static NJS_PLANE collision_plane = [^;]+;',raw,re.M);assert len(plane)==1
    prefix=b'''#include <ninja.h>
#include "system/task.h"
#include "camera/camera.h"
#include "player/player.h"
#include "system/util.h"
#include "jp_native_sprite_numeric.h"
float jp_camera_fmac(float,float,float);
#define TEST_HEIGHT 4.0F
'''
    d.mkdir();sdk=b['commands'][0]['command'];sdk=sdk[:sdk.index('-E') if '-E' in sdk else sdk.index('-c')];commands=[]
    def run(cmd,label):
        p=subprocess.run(cmd,capture_output=True);(d/(label+'.stderr')).write_bytes(p.stderr);commands.append(dict(command=cmd,exit_code=p.returncode,diagnostic_bytes=len(p.stderr)))
        assert not p.returncode and not p.stderr,(label,p.stderr.decode(errors='replace')[-4000:]);return p.stdout
    src=d/'external_shapes.c';src.write_bytes(prefix+plane[0]+b'\n'+b'\n'.join(bodies.values()))
    flat=d/'flat.c';flat.write_bytes(run(sdk+['-E','-P',str(src)],'preprocess'))
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(flat)],'ast'))
    adapted,stats=rewrite(flat.read_bytes(),tree,names);final=d/'native.c';final.write_bytes(adapted)
    obj=d/'camera_shapes.obj';run(sdk+['-c',str(final),'-o',str(obj)],'compile');ir=d/'native.ll';run(sdk+['-S','-emit-llvm',str(final),'-o',str(ir)],'llvm')
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
    defined={s['name'] for s in coff_symbols(obj) if s['section']>0 and not s['name'].startswith('__')};assert defined==set(names) and not defined&providers
    bundle=d/'runtime-bundle';bundle.mkdir()
    for p in Path(b['frames_DLL']).parent.glob('*.dll'):
        if p.name!='jp_native_frames.dll':shutil.copy2(p,bundle/p.name)
    link.insert(link.index('-o'),str(obj));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in names:link+=['-Xlinker','/export:'+n]
    rsp=d/'runtime-link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]));run([link[0],'@'+str(rsp)],'link')
    for p,h in kept.items():assert sha(p)==h
    report=dict(status='ORIGINAL_CAMERA_COLLISION_SHAPES_LINKED_RUNTIME_PENDING',frames_DLL=str(bundle/'jp_native_frames.dll'),frames_DLL_sha256=sha(bundle/'jp_native_frames.dll'),
        baseline=str(base),baseline_receipt_sha256=sha(base/'verification.json'),upstream_commit=PIN,functions=names,authored_builder_sha256=sha(__file__),
        original_source_sha256={path:sha(raw)},original_bodies_sha256={n:sha(v) for n,v in original.items()},original_plane_declaration_sha256=sha(plane[0]),
        original_binary_sha256=sha(binary),original_fused_instruction_words={hex(k):hex(v) for k,v in fused.items()},arithmetic_rewrite=stats,
        generated_source_sha256={p.name:sha(p) for p in (src,flat,final,ir)},object_sha256=sha(obj),commands=commands,kept_objects_sha256=kept,
        private_only=True,runtime_verified=False,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print('Three original camera collision shapes linked, preserving original range/height behavior.')

if __name__=='__main__':main()
