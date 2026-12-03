"""Route native frame capture through the actor producer validity boundary."""
import argparse,copy,hashlib,json,shutil,subprocess
from pathlib import Path

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    original=next(c for c in b['event_actor_build']['commands'] if '-c' in c and c[c.index('-c')+1].endswith('jp_native_vertex_lists.c'))
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    source=d/'queue_actor_capture.c';source.write_text('#define jp_frames_submit jp_actor_unchecked_frames_submit\n#include "jp_native_vertex_lists.c"\n#undef jp_frames_submit\n')
    cmd=original[:];old_obj=cmd[cmd.index('-o')+1];obj=d/'queue_actor_capture.obj';cmd[cmd.index('-c')+1]=str(source);cmd[cmd.index('-o')+1]=str(obj);commands=[]
    def run(command,name):
        done=subprocess.run(command,capture_output=True);(d/(name+'.log')).write_bytes(done.stderr);assert done.returncode==0,done.stderr.decode();commands.append(command)
    run(cmd,'queue_actor_capture')
    helper=r/'outputs/sonic-adventure/native/jp_native_actor_capture.c';helper_obj=d/'jp_native_actor_capture.obj';compile=b['event_queues_build']['compile_commands'][0][:];compile[compile.index('-c')+1]=str(helper);compile[compile.index('-o')+1]=str(helper_obj);run(compile,'jp_native_actor_capture')
    link=b['actor_render_build']['command'][:];assert link.count(old_obj)==1;link[link.index(old_obj)]=str(obj);link.insert(link.index('-o'),str(helper_obj));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]));run([link[0],'@'+str(rsp)],'link')
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['actor_capture_build']=dict(command=link,commands=commands,source_sha256=sha(helper),queue_adapter_sha256=sha(source),previous_queue_object_sha256=sha(Path(old_obj)),runtime_verified=False,private_only=True)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Actor validity now gates actual native frame capture.')
if __name__=='__main__':main()
