"""Link unchanged original dialogue fades with native threads and bitmap drawing."""
import argparse,copy,hashlib,json,shutil,subprocess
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
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review'
    raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':src/system/util.c']);assert raw==(u/'src/system/util.c').read_bytes()
    names=['clamp_byte','bitmap_fade_in','bitmap_fade_out','bitmap_fade_in_text','bitmap_fade_out_text','bitmap_wait']
    bodies=[function(raw,n) for n in names]
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    source=d/'external_bitmap_fade.c';source.write_bytes(b'#include "system/bitmap.h"\n#include "system/thread.h"\n'+b'\n'.join(bodies))
    commands=[];objects=[];fixture=r/'outputs/sonic-adventure/native/test_native_bitmap_fade.c'
    for src in (source,fixture):
        obj=d/(src.stem+'.obj');cmd=b['event_wait_build']['compile_command'][:];cmd[cmd.index('-c')+1]=str(src);cmd[cmd.index('-o')+1]=str(obj)
        run=subprocess.run(cmd,capture_output=True);(d/(src.stem+'.log')).write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
        commands.append(cmd);objects.append(obj)
    cmd=b['event_wait_build']['command'][:]
    for obj in objects:cmd.insert(cmd.index('-o'),str(obj))
    cmd[cmd.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in names[1:]+['jp_test_bitmap_fade_start','jp_test_bitmap_fade_state']:cmd+=['-Xlinker','/export:'+n]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in cmd[1:]))
    run=subprocess.run([cmd[0],'@'+str(rsp)],capture_output=True);(d/'link.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['bitmap_fade_build']=dict(command=cmd,compile_commands=commands,fixture_sha256=sha(fixture),generated_sha256=sha(source),original_bodies_sha256={n:hashlib.sha256(body).hexdigest() for n,body in zip(names,bodies)},private_only=True,runtime_verified=False)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original dialogue fades linked against native thread runtime.')
if __name__=='__main__':main()
