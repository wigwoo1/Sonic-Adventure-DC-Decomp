"""Link original script controls, reusing qualified history/path/thread owners."""
import argparse,copy,hashlib,json,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols
from native_movie_plan import PIN


def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    link=b['event_capture_build']['command'][:];kept={x:sha(x) for x in link if x.endswith('.obj')};providers={}
    for obj in kept:
        for s in coff_symbols(Path(obj)):
            if s['section']>0:providers.setdefault(s['name'],[]).append(obj)
    names=('event_get_player','event_play_path','event_clear_paths','event_wait_paths','event_wait_motions','fun_8c04d0c6')
    assert not set(names)&set(providers)
    required=('event_set_pos','player_get_task','player_set_history','event_paths_add','event_paths_clear','event_wait')
    assert all(len(providers.get(n,[]))==1 for n in required)
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':src/event/play.c'])
    assert raw==(u/'src/event/play.c').read_bytes()
    bodies={n:function(raw,n) for n in names}
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    src=d/'external_event_controls.c'
    # Select only the original GCC wait-loop skip branches, AFTER headers so
    # the already-qualified Windows SDK record ABI is not switched globally.
    src.write_bytes(b'#include "event/event.h"\n#include "event/play.h"\n#include "player/player.h"\nextern int event_skipping;\n#ifndef GCC\n#define GCC 1\n#endif\n'+b'\n'.join(bodies.values()))
    fixture=r/'outputs/sonic-adventure/native/test_native_event_controls.c';sdk=b['event_queues_build']['compile_commands'][0];sdk=sdk[:sdk.index('-c')]
    commands=[];objects=[]
    for source in (src,fixture):
        obj=d/(source.stem+'.obj');cmd=sdk+['-Wno-missing-braces','-c',str(source),'-o',str(obj)]
        run=subprocess.run(cmd,capture_output=True);(d/(source.stem+'.log')).write_bytes(run.stdout+run.stderr)
        assert run.returncode==0 and not run.stdout and not run.stderr,run.stderr.decode(errors='replace')
        commands.append(cmd);objects.append(obj)
    for obj in objects:link.insert(link.index('-o'),str(obj))
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in names:link+=['-Xlinker','/export:'+n]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]))
    run=subprocess.run([link[0],'@'+str(rsp)],capture_output=True);(d/'link.log').write_bytes(run.stdout+run.stderr)
    assert run.returncode==0 and not run.stdout and not run.stderr,run.stderr.decode(errors='replace')
    for obj,h in kept.items():assert sha(obj)==h,obj
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    authored=[fixture,Path(__file__).resolve()]+[r/'outputs/sonic-adventure/jp_port_tools'/n for n in ('verify_native_event_controls.py','verify_native_menu_entry.py')]
    out['authored_source_sha256'].update({n.relative_to(r).as_posix():sha(n) for n in authored})
    out['event_controls_build']=dict(command=link,commands=commands,private_only=True,runtime_verified=False,
        baseline_sha256=sha(base/'build_verification.json'),original_play_source_sha256=hashlib.sha256(raw).hexdigest(),
        original_bodies_sha256={n:hashlib.sha256(v).hexdigest() for n,v in bodies.items()},generated_source_sha256=sha(src),
        wait_variant='Original GCC skip branches enabled after headers; existing Windows header ABI retained.',
        reused_providers={n:providers[n] for n in required},kept_objects_sha256=kept)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Six original actor script controls linked; existing positioning/history/path/thread owners reused.',flush=True)


if __name__=='__main__':main()
