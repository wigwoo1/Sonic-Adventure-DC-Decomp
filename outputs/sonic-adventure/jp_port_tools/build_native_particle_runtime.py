"""Link the complete pinned particle implementation into the coherent game bundle."""
import argparse,copy,hashlib,json,re,shutil,subprocess
from build_native_texture_runtime import function
from native_movie_plan import PIN
from pathlib import Path
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output','audit'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    audit=a.audit.resolve();proof=json.loads((audit/'inventory.json').read_bytes())
    obj=audit/'story.obj';assert sha(obj)==proof['object_sha256']
    assert proof['original_source']=='src/effect/particle.c'
    upstream=r/'work/sonic-adventure/reshaped-sonic-adventure-review'
    raw=subprocess.check_output(['git','-C',str(upstream),'show',PIN+':src/system/timer.c'])
    assert raw==(upstream/'src/system/timer.c').read_bytes()
    constants=[re.search(rb'^#define '+n+rb' [^\r\n]+',raw,re.M).group() for n in (b'TICKS_PER_SECOND',b'TICK')]
    timer=d/'particle_timer.c'
    timer.write_bytes(b'#include <ninja.h>\n#include "jp_native_clock.h"\n#define TCNT1 jp_clock_read_tcnt1()\nstatic Uint32 timer_marked;\n'+b'\n'.join(constants+[function(raw,n) for n in ('timer_mark','timer_lap')]))
    header=(upstream/'src/system/timer.h').read_bytes()
    assert b'extern int debug_page;' in header
    particle=d/'external_particle.c';particle.write_bytes((audit/'external_story.c').read_bytes().replace(b'#include \"system/timer.h\"',header.replace(b'extern int debug_page;',b'__declspec(dllimport) extern int debug_page;')))
    objects=[]
    for source in (timer,particle):
        output=source.with_suffix('.obj');compile=proof['compile_command'][:]
        compile[compile.index('-c')+1]=str(source);compile[compile.index('-o')+1]=str(output)
        compile.insert(1,'-I'+str(r/'outputs/sonic-adventure/native'))
        run=subprocess.run(compile,capture_output=True);(d/(source.stem+'.log')).write_bytes(run.stdout+run.stderr)
        assert run.returncode==0 and not run.stdout and not run.stderr
        objects.append(output)
    obj=objects[1]
    cmd=b['stage_task_cleanup_build']['command'][:]
    cmd.insert(cmd.index('-o'),str(objects[0]))
    cmd.insert(cmd.index('-o'),str(obj))
    cmd[cmd.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    names=('particle_init','particle_alloc','particle_kill','particle_pool_create','particle_pool_step','particle_pool_kill','particle_pool_release','particle_pool_pause','particle_pool_resume','particle_run','particle_draw_all','particle_free_all','particle_release_all','particle_set_depth')
    for name in names:cmd += ['-Xlinker','/export:'+name]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in cmd[1:]))
    run=subprocess.run([cmd[0],'@'+str(rsp)],capture_output=True)
    (d/'link.log').write_bytes(run.stdout+run.stderr)
    assert run.returncode==0 and not run.stdout and not run.stderr
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['particle_runtime_build']={'command':cmd,'exit_code':run.returncode,'builder_sha256':sha(__file__),'original_object_sha256':sha(obj),'private_only':True,'runtime_verified':False}
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n')
    print('Complete original particle module linked against shared game services.')
if __name__=='__main__':main()
