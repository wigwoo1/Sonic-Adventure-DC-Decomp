"""Connect original collision allocation and registration; preserve shared editor state."""
import argparse,copy,hashlib,json,re,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from native_movie_plan import PIN
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';raw={}
    for n in ('src/collision/collision.c','src/stage/stage.c'):
        raw[n]=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+n]);assert raw[n]==(u/n).read_bytes()
    c=raw['src/collision/collision.c'];stage=raw['src/stage/stage.c']
    decl=re.findall(rb'^(?:static )?(?:Uint16 collision_\w+_count|struct collision_work \*collision_\w+\[\d+\]|Sint8 dat_8c1b010[cd] = 0);',c,re.M);assert len(decl)==18
    decl+=re.findall(rb'^(?:Uint16 collision_(?:item|enemy)_count|Sint8 debug_hidden);',stage,re.M);assert len(decl)==21
    names=['collision_set_radius','collision_init','collision_reset','collision_register','collision_clear_lists'];bodies={n:function(c,n) for n in names}
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    src=d/'external_collision_records.c';fixture=r/'outputs/sonic-adventure/native/test_native_collision_records.h'
    src.write_bytes(b'#include "collision/collision.h"\n#include "system/task.h"\n#include "system/util.h"\n#include "stage/stage.h"\n__declspec(dllimport) extern Sint16 edit_mode;\nextern int frame_redrawing;\n'+b'\n'.join(decl)+b'\n#define ROOM(list) ((int)(sizeof(list)/sizeof((list)[0])))\n#define GCC 1\n'+b'\n'.join(bodies.values())+b'\n#include "test_native_collision_records.h"\n')
    obj=d/'collision_records.obj';cmd=b['event_queues_build']['compile_commands'][0][:];cmd[cmd.index('-c')+1]=str(src);cmd[cmd.index('-o')+1]=str(obj)
    run=subprocess.run(cmd,capture_output=True);(d/'compile.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    helper=r/'outputs/sonic-adventure/native/jp_native_memory_copy.c';helper_obj=d/'memory_copy.obj';helper_cmd=cmd[:]
    helper_cmd[helper_cmd.index('-c')+1]=str(helper);helper_cmd[helper_cmd.index('-o')+1]=str(helper_obj)
    run=subprocess.run(helper_cmd,capture_output=True);(d/'helper_compile.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    link=b['event_draw_bridge_build']['command'][:]
    for item in (obj,helper_obj):link.insert(link.index('-o'),str(item))
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in ['collision_init','collision_set_radius','collision_register','collision_clear_lists','jp_test_collision_records','jp_test_collision_records_checks']:link+=['-Xlinker','/export:'+n]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]))
    run=subprocess.run([link[0],'@'+str(rsp)],capture_output=True);(d/'link.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['collision_records_build']=dict(command=link,compile_command=cmd,helper_compile_command=helper_cmd,helper_sha256=sha(helper),original_bodies_sha256={n:hashlib.sha256(v).hexdigest() for n,v in bodies.items()},fixture_sha256=sha(fixture),shared_edit_mode_imported_from_game_sound=True,existing_collision_free_reused=True,runtime_verified=False,private_only=True)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original collision records linked with shared edit_mode import.')
if __name__=='__main__':main()
