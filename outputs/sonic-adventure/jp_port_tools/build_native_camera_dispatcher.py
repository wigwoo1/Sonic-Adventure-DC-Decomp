"""Add original mode dispatch without replacing qualified camera state/math."""
import argparse,hashlib,json,re,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols
from native_movie_plan import PIN
def sha(p):return hashlib.sha256(p if isinstance(p,bytes) else Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    link=[str(Path(b['commands'][-1]['command'][0]))]+[json.loads(v) for v in (base/'runtime-link.rsp').read_text().splitlines()]
    kept={p:sha(p) for p in link if p.endswith('.obj')};providers={s['name'] for p in kept for s in coff_symbols(Path(p)) if s['section']>0}
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';original={}
    for p in ('src/camera/camera.c','src/camera/editor.c'):
        raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+p]);assert raw==(u/p).read_bytes();original[p]=raw
    body={n:function(original['src/camera/camera.c'],n) for n in ('camera_view_from_collision','camera_run_mode')}
    body['camera_step_editor']=function(original['src/camera/editor.c'],'camera_step_editor')
    assert not {'camera_run_mode','camera_step_editor','cam_edited'}&providers
    # These are pointer aliases to existing original records, never new owners.
    prefix=b'''#include "system/task.h"
#include "camera/camera.h"
static struct camera_control *const camera_control=&camera_control_record;
static struct camera_adjust_work *const camera_adjust=&camera_adjust_record;
static struct task_work *const camera_last=&camera_last_record;
#define ADJUST_DELAY 60
'''
    declaration=re.findall(rb'^static struct camera_collision cam_edited;',original['src/camera/editor.c'],re.M);assert len(declaration)==1
    # Give the genuine editor record a link-visible owner for later editor work.
    declaration=declaration[0].removeprefix(b'static ')
    body['camera_run_mode']=body['camera_run_mode'].removeprefix(b'static ')
    d.mkdir();src=d/'external_camera_dispatcher.c';src.write_bytes(prefix+declaration+b'\n'+body['camera_step_editor']+b'\n'+body['camera_view_from_collision']+b'\n'+body['camera_run_mode'])
    parent=json.loads((Path(b['baseline'])/'build_verification.json').read_bytes());sdk=parent['event_queues_build']['compile_commands'][0];sdk=sdk[:sdk.index('-c')]
    commands=[]
    def run(cmd,label):
        p=subprocess.run(cmd,capture_output=True);(d/(label+'.stderr')).write_bytes(p.stderr);commands.append(dict(command=cmd,exit_code=p.returncode,diagnostic_bytes=len(p.stderr)))
        assert not p.returncode and not p.stderr,(label,p.stderr.decode(errors='replace')[-4000:])
    obj=d/'camera_dispatcher.obj';run(sdk+['-c',str(src),'-o',str(obj)],'compile')
    ir=d/'dispatcher.ll';run(sdk+['-S','-emit-llvm',str(src),'-o',str(ir)],'llvm')
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|fcmp|sitofp|fptosi)\b',ir.read_text())
    syms=coff_symbols(obj);defined=[s['name'] for s in syms if s['section']>0 and not s['name'].startswith('__')];assert not set(defined)&providers
    bundle=d/'runtime-bundle';bundle.mkdir()
    for p in Path(b['frames_DLL']).parent.glob('*.dll'):shutil.copy2(p,bundle/p.name)
    link.insert(link.index('-o'),str(obj));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in defined:link+=['-Xlinker','/export:'+n+(',DATA' if n=='cam_edited' else '')]
    rsp=d/'runtime-link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]));run([link[0],'@'+str(rsp)],'link')
    for p,h in kept.items():assert sha(p)==h
    result=dict(status='ORIGINAL_CAMERA_MODE_DISPATCH_LINKED_RUNTIME_PENDING',upstream_commit=PIN,frames_DLL=str(bundle/'jp_native_frames.dll'),frames_DLL_sha256=sha(bundle/'jp_native_frames.dll'),
        baseline=str(base),baseline_receipt_sha256=sha(base/'verification.json'),authored_builder_sha256=sha(__file__),original_source_sha256={p:sha(v) for p,v in original.items()},
        original_bodies_sha256={n:sha(function(original['src/camera/editor.c' if n=='camera_step_editor' else 'src/camera/camera.c'],n)) for n in body},
        object_sha256=sha(obj),generated_source_sha256=sha(src),commands=commands,kept_objects_sha256=kept,duplicate_providers=[],runtime_verified=False,private_only=True,playable=False)
    (d/'verification.json').write_text(json.dumps(result,indent=2)+'\n');print('Original camera dispatcher and two view-copy helpers linked; qualification pending.')
if __name__=='__main__':main()
