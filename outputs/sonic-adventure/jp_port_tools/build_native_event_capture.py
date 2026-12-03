"""Gate actual frame capture on event failures and full recording retirement."""
import argparse,copy,hashlib,json,shutil,subprocess
from pathlib import Path
from build_native_renderer_object_v3 import coff_symbols


def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    link=b['event_assets_build']['command'][:];kept={s:sha(s) for s in link if s.endswith('.obj')}
    providers={}
    for obj in kept:
        for s in coff_symbols(Path(obj)):
            if s['section']>0:providers.setdefault(s['name'],[]).append(obj)
    assert len(providers['jp_frames_submit'])==len(providers['jp_actor_unchecked_frames_submit'])==1
    old_helper=providers['jp_frames_submit'][0];old_queue=providers['jp_actor_unchecked_frames_submit'][0]
    qcmd=next(c[:] for c in b['actor_capture_build']['commands'] if '-c' in c and Path(c[c.index('-o')+1]).resolve()==Path(old_queue).resolve())
    old_source=Path(qcmd[qcmd.index('-c')+1]);assert sha(old_source)==b['actor_capture_build']['queue_adapter_sha256']
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    queue=d/'queue_event_capture.c';queue.write_bytes(b'#define jp_frames_record_discard jp_event_capture_record_discard\n'+old_source.read_bytes()+b'\n#undef jp_frames_record_discard\n')
    qobj=d/'queue_event_capture.obj';qcmd[qcmd.index('-c')+1]=str(queue);qcmd[qcmd.index('-o')+1]=str(qobj)
    p=r/'outputs/sonic-adventure';sources=[p/'native'/n for n in ('jp_native_event_capture.c','test_native_event_capture.c')]
    commands=[qcmd];objects=[];sdk=b['event_queues_build']['compile_commands'][0];sdk=sdk[:sdk.index('-c')]
    for source in sources:
        obj=d/(source.stem+'.obj');objects.append(obj);commands.append(sdk+['-c',str(source),'-o',str(obj)])
    for i,cmd in enumerate(commands):
        run=subprocess.run(cmd,capture_output=True);(d/f'compile-{i}.log').write_bytes(run.stdout+run.stderr)
        assert run.returncode==0 and not run.stdout and not run.stderr,run.stderr.decode(errors='replace')
    for old,new in ((old_helper,objects[0]),(old_queue,qobj)):
        assert link.count(old)==1;link[link.index(old)]=str(new)
    link.insert(link.index('-o'),str(objects[1]));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]))
    run=subprocess.run([link[0],'@'+str(rsp)],capture_output=True);(d/'link.log').write_bytes(run.stdout+run.stderr)
    assert run.returncode==0 and not run.stdout and not run.stderr,run.stderr.decode(errors='replace')
    for n,h in kept.items():assert sha(n)==h,n
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    authored=sources+[p/'native/jp_native_event_capture.h',Path(__file__).resolve()]+[p/'jp_port_tools'/n for n in ('verify_native_event_capture.py','verify_native_event_actor.py','verify_native_menu_entry.py')]
    out['authored_source_sha256'].update({n.relative_to(r).as_posix():sha(n) for n in authored})
    out['event_capture_build']=dict(command=link,commands=commands,baseline_sha256=sha(base/'build_verification.json'),
        previous_queue_source_sha256=sha(old_source),queue_adapter_sha256=sha(queue),previous_link_objects_sha256=kept,
        replaced_providers=[old_helper,old_queue],private_only=True,runtime_verified=False)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Event failure capture guard and successful-discard checkpoint hook linked in existing owners.',flush=True)


if __name__=='__main__':main()
