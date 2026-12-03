"""Remove cancelled bitmap pointers from the shared pending upload queue."""
import argparse,copy,hashlib,json,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    link=b['event_choices_build']['command'][:]
    queueobj=next(Path(x) for x in link if x.endswith('bitmap_queue.obj'));qb=json.loads((queueobj.parent/'build_verification.json').read_bytes())
    queuecmd=next(x['command'] for x in qb['commands'] if '-c' in x['command'] and x['command'][x['command'].index('-o')+1]==str(queueobj))
    targets=[('queue',queuecmd,qb['generated_source_sha256']['external_bitmap_queue.c'],None),('choices',b['event_choices_build']['compile_command'],b['event_choices_build']['generated_sha256'],'bitmap_free'),('dialogue',b['event_dialogue_build']['compile_command'],b['event_dialogue_build']['generated_sha256'],'bitmap_release')]
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle);commands=[];inputs={}
    helper=r/'outputs/sonic-adventure/native/jp_native_bitmap_cancel_queue.h'
    for label,oldcmd,expected,routine in targets:
        oldsrc=Path(oldcmd[oldcmd.index('-c')+1]);assert sha(oldsrc)==expected;raw=oldsrc.read_bytes();inputs[label]=expected
        if routine:
            body=function(raw,routine);patched=body.replace(b'{',b'{\n    jp_bitmap_cancel_pending(bitmap);',1)
            assert raw.count(body)==1;raw=b'struct bitmap; void jp_bitmap_cancel_pending(struct bitmap *bitmap);\n'+raw.replace(body,patched)
        else:raw+=b'\n#include "jp_native_bitmap_cancel_queue.h"\n'
        src=d/('external_'+label+'.c');src.write_bytes(raw);obj=d/(label+'.obj');cmd=oldcmd[:]
        cmd[cmd.index('-c')+1]=str(src);cmd[cmd.index('-o')+1]=str(obj);cmd.insert(1,'-I'+str(helper.parent))
        run=subprocess.run(cmd,capture_output=True);(d/(label+'.log')).write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode();commands.append(cmd)
        oldobj=oldcmd[oldcmd.index('-o')+1];assert link.count(oldobj)==1;link[link.index(oldobj)]=str(obj)
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll');link+=['-Xlinker','/export:jp_bitmap_cancel_pending']
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]))
    run=subprocess.run([link[0],'@'+str(rsp)],capture_output=True);(d/'link.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['bitmap_cancel_build']=dict(command=link,compile_commands=commands,prior_generated_sha256=inputs,helper_sha256=sha(helper),private_only=True,runtime_verified=False)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Bitmap free/release now cancel pending uploads in the single shared queue.')
if __name__=='__main__':main()
