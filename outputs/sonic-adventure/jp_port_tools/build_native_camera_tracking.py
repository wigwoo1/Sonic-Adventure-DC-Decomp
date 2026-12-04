"""Link original camera startup/motion helpers, retaining every qualified owner."""
import argparse,hashlib,json,re,shutil,struct,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols
from rewrite_sprite_float_operations import rewrite
from native_movie_plan import PIN

def sha(p):return hashlib.sha256(p if isinstance(p,bytes) else Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    link=[b['commands'][-1]['command'][0]]+[json.loads(v) for v in (base/'runtime-link.rsp').read_text().splitlines()]
    kept={p:sha(p) for p in link if p.endswith('.obj')}
    providers={s['name'] for p in kept for s in coff_symbols(Path(p)) if s['section']>0}
    names=['camera_start_at_player','camera_settle_adjust','camera_note_player_still','camera_measure_move']
    assert not (set(names)|{'njSubVector'})&providers
    assert {'camera_state','camera_work','camera_control_record','camera_adjust_record','njScalor','angle_distance','jp_camera_fmac'}<=providers
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';path='src/camera/camera.c'
    raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+path]);assert raw==(u/path).read_bytes()
    original={n:function(raw,n) for n in names};bodies={n:v.removeprefix(b'static ') for n,v in original.items()}
    pin=json.loads((r/'outputs/sonic-adventure/jp_port_tools/jp_camera_external_inputs.json').read_bytes())
    binary=r/'work/sonic-adventure/jp-ninja-math-reference/1ST_READ.BIN';assert sha(binary)==pin['original_binary_sha256'];image=binary.read_bytes()
    words={0x8c01c2ec:0xf34e,0x8c01c2f0:0xf36e}
    for at,word in words.items():assert struct.unpack_from('<H',image,at-0x8c010000)[0]==word
    pools={0x8c01c400:0x3c23d708,0x8c01c41c:0x3dcccccc}
    for at,word in pools.items():assert struct.unpack_from('<I',image,at-0x8c010000)[0]==word
    # Preserve SHC's two FMACs and its folded threshold, rather than rounding
    # the products separately or folding host decimal constants again.
    old=b'(dx * dx) + (dy * dy) + (dz * dz)';assert bodies['camera_settle_adjust'].count(old)==1
    bodies['camera_settle_adjust']=bodies['camera_settle_adjust'].replace(old,b'jp_camera_fmac(dz, dz, jp_camera_fmac(dx, dx, (dy * dy)))')
    old=b'STILL_MOVE * STILL_MOVE';assert bodies['camera_settle_adjust'].count(old)==1
    bodies['camera_settle_adjust']=bodies['camera_settle_adjust'].replace(old,b'0x1.47ae10p-7F')
    start=re.findall(rb'^static const NJS_VECTOR start_above = [^;]+;',raw,re.M);assert len(start)==1
    prefix=b'''#include <ninja.h>
#include "system/task.h"
#include "camera/camera.h"
#include "player/player.h"
#include "system/util.h"
#include "jp_native_sprite_numeric.h"
float jp_camera_fmac(float,float,float);
static struct camera_control *const camera_control=&camera_control_record;
#define STILL_MOVE 0x1.999998p-4F
#define STILL_TURN 91
'''
    d.mkdir();commands=[];sdk=b['commands'][0]['command'];sdk=sdk[:sdk.index('-c')]
    def run(cmd,label):
        p=subprocess.run(cmd,capture_output=True);(d/(label+'.stderr')).write_bytes(p.stderr)
        commands.append(dict(command=cmd,exit_code=p.returncode,diagnostic_bytes=len(p.stderr)))
        assert not p.returncode and not p.stderr,(label,p.stderr.decode(errors='replace')[-4000:]);return p.stdout
    src=d/'external_camera_tracking.c';src.write_bytes(prefix+start[0]+b'\n'+b'\n'.join(bodies.values()))
    flat=d/'flat.c';flat.write_bytes(run(sdk+['-E','-P',str(src)],'preprocess'))
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(flat)],'ast'))
    adapted,stats=rewrite(flat.read_bytes(),tree,names);final=d/'native.c';final.write_bytes(adapted)
    obj=d/'camera_tracking.obj';run(sdk+['-c',str(final),'-o',str(obj)],'compile')
    ir=d/'native.ll';run(sdk+['-S','-emit-llvm',str(final),'-o',str(ir)],'llvm')
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
    defined={s['name'] for s in coff_symbols(obj) if s['section']>0 and not s['name'].startswith('__')}
    assert defined==set(names) and not defined&providers,defined
    sdk_path='sdk/ninja/njSubVector.c';sdk_original=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+sdk_path])
    assert sdk_original==(u/sdk_path).read_bytes()
    vector_source=r/'outputs/sonic-adventure/native/jp_native_sub_vector.c';vector_obj=d/'sub_vector.obj'
    run(sdk+['-c',str(vector_source),'-o',str(vector_obj)],'vector_compile')
    old_length=[p for p in kept if any(s['name']=='njScalor' and s['section']>0 for s in coff_symbols(Path(p)))];assert len(old_length)==1
    old_length=old_length[0];length_source=r/'outputs/sonic-adventure/native/jp_native_vector_length_rz.c';length_obj=d/'vector_length_rz.obj'
    run(sdk+['-c',str(length_source),'-o',str(length_obj)],'length_compile')
    assert {'jp_action_fipr_self','jp_primitive_sqrt'}<=providers
    link[link.index(old_length)]=str(length_obj)
    bundle=d/'runtime-bundle';bundle.mkdir()
    for p in Path(b['frames_DLL']).parent.glob('*.dll'):shutil.copy2(p,bundle/p.name)
    for p in (obj,vector_obj):link.insert(link.index('-o'),str(p))
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in names+['njScalor']:link+=['-Xlinker','/export:'+n]
    rsp=d/'runtime-link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]));run([link[0],'@'+str(rsp)],'link')
    for p,h in kept.items():assert sha(p)==h
    report=dict(status='ORIGINAL_CAMERA_STARTUP_TRACKING_LINKED_RUNTIME_PENDING',functions=names,upstream_commit=PIN,
        frames_DLL=str(bundle/'jp_native_frames.dll'),frames_DLL_sha256=sha(bundle/'jp_native_frames.dll'),
        baseline=str(base),baseline_receipt_sha256=sha(base/'verification.json'),authored_builder_sha256=sha(__file__),
        original_source_sha256={path:sha(raw),sdk_path:sha(sdk_original)},original_bodies_sha256={n:sha(v) for n,v in original.items()},
        authored_vector_source_sha256=sha(vector_source),authored_vector_object_sha256=sha(vector_obj),
        authored_length_source_sha256=sha(length_source),authored_length_object_sha256=sha(length_obj),
        replaced_objects_sha256={old_length:kept[old_length]},
        original_binary_sha256=sha(binary),original_fused_instruction_words={hex(k):hex(v) for k,v in words.items()},
        original_scalar_pool_words={hex(k):hex(v) for k,v in pools.items()},arithmetic_rewrite=stats,
        generated_source_sha256={p.name:sha(p) for p in (src,flat,final,ir)},object_sha256=sha(obj),
        kept_objects_sha256={p:h for p,h in kept.items() if p!=old_length},commands=commands,duplicate_providers=[],new_mutable_state_owners=[],
        private_only=True,runtime_verified=False,playable=False)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print('Four original startup/tracking helpers linked; runtime qualification pending.')

if __name__=='__main__':main()
