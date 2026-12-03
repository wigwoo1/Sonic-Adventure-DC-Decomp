"""Add pointer-based leases to the existing private native motion owner."""
import argparse,copy,hashlib,json,shutil,subprocess
from pathlib import Path


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    ap=argparse.ArgumentParser()
    for name in ('workspace','baseline','output'):
        ap.add_argument('--'+name,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes())
    assert sha(b['motion_DLL'])==b['motion_DLL_sha256']
    compile=next(x['command'][:] for x in b['commands'] if '-c' in x['command'] and Path(x['command'][-1]).name=='motion_select_owner.obj')
    source=Path(compile[compile.index('-c')+1]);old_obj=compile[compile.index('-o')+1]
    link=next(x['command'][:] for x in b['commands'] if '-shared' in x['command'] and old_obj in x['command'])
    assert sha(source)==b['character_switch_generated_source_sha256'][source.name]
    kept={s:sha(s) for s in link if s.endswith('.obj')}
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['motion_DLL']).parent,bundle)
    generated=d/'motion_store_with_span.c'
    generated.write_bytes(source.read_bytes()+b'\n#include "jp_native_motion_span.inc"\n')
    obj=d/'motion_span_owner.obj';compile[compile.index('-c')+1]=str(generated);compile[compile.index('-o')+1]=str(obj)
    link[link.index(old_obj)]=str(obj);link[link.index('-o')+1]=str(bundle/'jp_native_motion_data.dll')
    commands=[]
    for name,cmd in (('compile',compile),('link',link)):
        rsp=d/(name+'.rsp');rsp.write_text('\n'.join(json.dumps(x) for x in cmd[1:]))
        run=subprocess.run([cmd[0],'@'+str(rsp)],capture_output=True)
        (d/(name+'.log')).write_bytes(run.stdout+run.stderr)
        assert run.returncode==0 and not run.stdout and not run.stderr,(name,run.returncode,run.stderr.decode(errors='replace'))
        commands.append(cmd)
    for path,digest in kept.items():assert sha(path)==digest,path
    authored=[r/'outputs/sonic-adventure/native'/n for n in ('jp_native_motion_store.h','jp_native_motion_span.inc')]+[Path(__file__).resolve()]
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():
            out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['authored_source_sha256'].update({p.relative_to(r).as_posix():sha(p) for p in authored})
    out['motion_span_build']=dict(commands=commands,command=link,baseline_sha256=sha(base/'build_verification.json'),
        original_owner_source=str(source),original_owner_source_sha256=sha(source),old_motion_DLL_sha256=b['motion_DLL_sha256'],
        generated_source_sha256=sha(generated),kept_objects_sha256=kept,private_only=True,runtime_verified=False)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n')
    print('Pointer lease lookup linked in the existing motion owner; all previous data objects preserved.',flush=True)


if __name__=='__main__':main()
