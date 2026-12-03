"""Link the original trial-time reset and its stage-owned array."""
import argparse,copy,hashlib,json,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from native_movie_plan import PIN
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','upstream','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,u,base,d=(getattr(a,n).resolve() for n in ('workspace','upstream','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':src/hud/hud.c']);assert raw==(u/'src/hud/hud.c').read_bytes()
    stage=subprocess.check_output(['git','-C',str(u),'show',PIN+':src/stage/stage.c']);assert stage==(u/'src/stage/stage.c').read_bytes()
    declaration=b'struct trial_time trial_times[TRIAL_TIMES];';assert declaration in stage
    body=function(raw,'trial_times_clear');d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    source=d/'external_trial_times_clear.c';source.write_bytes(b'#include <ninja.h>\n#include "stage/stage.h"\n'+declaration+b'\n'+body)
    compile=b['event_flag_build']['commands'][0]['command'][:];compile[compile.index('-c')+1]=str(source);compile[compile.index('-o')+1]=str(d/'trial_times_clear.obj')
    link=b['event_flag_build']['commands'][-1]['command'][:];link.insert(link.index('-o'),str(d/'trial_times_clear.obj'));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll');link+=['-Xlinker','/export:trial_times_clear','-Xlinker','/export:trial_times,DATA']
    commands=[]
    for i,c in enumerate((compile,link)):
        rsp=d/f'command-{i}.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in c[1:]))
        run=subprocess.run([c[0],'@'+str(rsp)],capture_output=True);log=d/f'command-{i}.log';log.write_bytes(run.stdout+run.stderr)
        commands.append({'command':c,'exit_code':run.returncode});assert run.returncode==0 and not log.stat().st_size,log.read_text()
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['trial_times_build']={'commands':commands,'original_body_sha256':hashlib.sha256(body).hexdigest(),'builder_sha256':sha(__file__),'private_only':True,'runtime_verified':False}
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n')
    print('Original trial-time reset linked with shared stage array.')
if __name__=='__main__':main()
