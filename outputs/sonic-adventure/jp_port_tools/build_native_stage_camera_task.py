"""Attach checked original camera tasks to the one real stage resource owner."""
import argparse,hashlib,json,re,shutil,subprocess
from pathlib import Path
from build_native_renderer_object_v3 import coff_symbols
from native_movie_plan import PIN

def sha(p):return hashlib.sha256(p if isinstance(p,bytes) else Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','parent','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,parent,d=(getattr(a,n).resolve() for n in ('workspace','baseline','parent','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    m=json.loads((parent/'build_verification.json').read_bytes());loader=m['stage_camera_loader_build']
    recipe=loader['commands'][0][:];old_source=Path(recipe[recipe.index('-c')+1]);oldobj=Path(recipe[recipe.index('-o')+1])
    assert sha(old_source)==loader['generated_source_sha256']
    link=[b['commands'][-1]['command'][0]]+[json.loads(v) for v in (base/'runtime-link.rsp').read_text().splitlines()]
    assert str(oldobj) in link;kept={p:sha(p) for p in link if p.endswith('.obj')}
    providers={s['name'] for p in kept for s in coff_symbols(Path(p)) if s['section']>0}
    assert {'jp_camera_create_owned','jp_camera_task_owner','jp_camera_task_generation','player_records'}<=providers
    d.mkdir();commands=[]
    def run(cmd,label):
        p=subprocess.run(cmd,capture_output=True);(d/(label+'.stderr')).write_bytes(p.stderr);commands.append(dict(command=cmd,exit_code=p.returncode,diagnostic_bytes=len(p.stderr)))
        assert not p.returncode and not p.stderr,(label,p.stderr.decode(errors='replace')[-6000:])
    raw=old_source.read_bytes().replace(b'\r\n',b'\n')
    anchor=b'    if (owner_thread != GetCurrentThreadId()) return -1;'
    # Only close's first matching thread guard is changed. The live-owner
    # check must precede cancellation, area clearing and decoded-file release.
    at=raw.index(anchor);raw=raw[:at]+raw[at:].replace(anchor,anchor+b'\n    if (stage_camera_task_borrowed()) return -1;',1)
    source=d/'stage_camera_loader.c';source.write_bytes(b'#define JP_STAGE_CAMERA_OWNED_TASK 1\n'+raw)
    obj=d/'stage_camera_loader.obj';cmd=recipe[:];cmd[cmd.index('-c')+1]=str(source);cmd[cmd.index('-o')+1]=str(obj);run(cmd,'loader_compile')
    service=r/'outputs/sonic-adventure/native/jp_native_stage_camera_task.c';service_obj=d/'stage_camera_task.obj'
    cmd=recipe[:];cmd[cmd.index('-c')+1]=str(service);cmd[cmd.index('-o')+1]=str(service_obj);run(cmd,'service_compile')
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';path='src/player/player.c'
    original=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+path]);assert original==(u/path).read_bytes()
    tables=re.findall(rb'^static struct character_constants character_constants\[CHARACTER_COUNT\] = \{.*?^\};',original,re.M|re.S);assert len(tables)==1
    fixture=r/'outputs/sonic-adventure/native/test_native_stage_camera_player.h'
    fixture_src=d/'private_player_fixture.c';fixture_src.write_bytes(b'''#include <ninja.h>
#include "system/task.h"
#include "system/util.h"
#include "player/player.h"
#include "camera/camera.h"
struct task *jp_camera_task_owner(void);
'''+tables[0]+b'\n#include "test_native_stage_camera_player.h"\n')
    camera=b['commands'][0]['command'];sdk=camera[:camera.index('-c')]
    fixture_obj=d/'stage_camera_player_fixture.obj';run(sdk+['-c',str(fixture_src),'-o',str(fixture_obj)],'fixture_compile')
    bundle=d/'runtime-bundle';bundle.mkdir()
    for p in Path(b['frames_DLL']).parent.glob('*.dll'):
        if p.name!='jp_native_frames.dll':shutil.copy2(p,bundle/p.name)
    link[link.index(str(oldobj))]=str(obj)
    for p in (service_obj,fixture_obj):link.insert(link.index('-o'),str(p))
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    rsp=d/'runtime-link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]));run([link[0],'@'+str(rsp)],'link')
    for p,h in kept.items():assert sha(p)==h
    authored=[Path(__file__).resolve(),service,fixture,r/'outputs/sonic-adventure/native/jp_native_stage_camera.inc']
    out=dict(status='REAL_STAGE_CAMERA_TASK_ATTACHMENT_RUNTIME_PENDING',frames_DLL=str(bundle/'jp_native_frames.dll'),frames_DLL_sha256=sha(bundle/'jp_native_frames.dll'),
        baseline=str(base),baseline_receipt_sha256=sha(base/'verification.json'),parent_metadata_sha256=sha(parent/'build_verification.json'),
        reused_loader_source_sha256=sha(old_source),authored_source_sha256={p.relative_to(r).as_posix():sha(p) for p in authored},
        fixture_constants_pinned_source_sha256=sha(original),fixture_constants_table_sha256=sha(tables[0]),
        generated_source_sha256={p.name:sha(p) for p in (source,fixture_src)},new_objects_sha256={str(p):sha(p) for p in (obj,service_obj,fixture_obj)},
        kept_objects_sha256={p:h for p,h in kept.items() if p!=str(oldobj)},replaced_objects_sha256={str(oldobj):kept[str(oldobj)]},commands=commands,
        original_mode_callbacks_replaced=False,typed_player_snapshot_is_test_only=True,full_player_lifecycle_integrated=False,
        private_only=True,runtime_verified=False,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Existing stage loader guards camera borrowers; game-thread camera attachment links.')

if __name__=='__main__':main()
