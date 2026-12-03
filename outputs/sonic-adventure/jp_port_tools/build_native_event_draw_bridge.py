"""Reuse verified pose/action/weld objects while retaining current runtime owners."""
import argparse,copy,hashlib,json,shutil,subprocess
from pathlib import Path
from build_native_renderer_object_v3 import coff_symbols
from build_native_texture_runtime import function
from native_movie_plan import PIN
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def inventory(link):
    objects={};providers={}
    for arg in link:
        if arg.endswith('.obj'):
            syms=coff_symbols(Path(arg));defs={s['name'] for s in syms if s['section']>0};refs={s['name'] for s in syms if s['section']==0 and s['name']}
            objects[arg]=(defs,refs)
            for n in defs:providers[n]=arg
    return objects,providers
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    proof=r/'outputs/sonic-adventure/analysis/jp_native_sonic_weld_build.json';old=json.loads(proof.read_bytes())
    assert sha(old['frames_DLL'])==old['frames_DLL_sha256']
    oldlink=next(row['command'] for row in old['commands'] if '-shared' in row['command'] and Path(row['command'][-1]).name=='jp_native_frames.dll')
    link=b['event_mouth_build']['command'][:];current,cp=inventory(link);older,op=inventory(oldlink)
    needed=['event_motions_draw'];chosen=set();missing=set()
    while needed:
        n=needed.pop()
        if n in cp:continue
        if n not in op:missing.add(n);continue
        obj=op[n]
        if obj in chosen:continue
        chosen.add(obj);needed.extend(older[obj][1])
    assert missing=={'_fltused'},missing
    bindings=[p for p in chosen if 'player_work' in older[p][0]];assert len(bindings)==1
    assert older[bindings[0]][0]-set(cp)-{n for n in older[bindings[0]][0] if n.startswith('__real@')}=={'angle_difference'}
    chosen.remove(bindings[0]);old_hashes=set()
    def hashes(value):
        if isinstance(value,dict):
            for v in value.values():hashes(v)
        elif isinstance(value,list):
            for v in value:hashes(v)
        elif isinstance(value,str) and len(value)==64:old_hashes.add(value)
    hashes(old)
    for obj in chosen:
        assert sha(obj) in old_hashes,obj
        assert all(n not in cp or n.startswith('__real@') for n in older[obj][0]),obj
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':src/system/util.c']);assert raw==(u/'src/system/util.c').read_bytes()
    angle=d/'external_angle_difference.c';body=function(raw,'angle_difference');angle.write_bytes(b'#include "system/util.h"\n'+body)
    fixture=r/'outputs/sonic-adventure/native/test_native_event_draw.c';commands=[];objects=[]
    for src in (angle,fixture):
        obj=d/(src.stem+'.obj');cmd=b['event_queues_build']['compile_commands'][0][:];cmd[cmd.index('-c')+1]=str(src);cmd[cmd.index('-o')+1]=str(obj)
        run=subprocess.run(cmd,capture_output=True);(d/(src.stem+'.log')).write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode();commands.append(cmd);objects.append(obj)
    for obj in sorted(chosen)+list(map(str,objects)):link.insert(link.index('-o'),obj)
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in ('event_motions_draw','jp_test_event_draw','jp_test_event_draw_checks'):link+=['-Xlinker','/export:'+n]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]))
    run=subprocess.run([link[0],'@'+str(rsp)],capture_output=True);(d/'link.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['event_draw_bridge_build']=dict(command=link,compile_commands=commands,reused_object_sha256={p:sha(p) for p in sorted(chosen)},prior_build_proof_sha256=sha(proof),original_angle_body_sha256=hashlib.sha256(body).hexdigest(),fixture_sha256=sha(fixture),existing_player_work_owner_retained=cp['player_work'],runtime_verified=False,private_only=True)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original event draw linked; retained current player_work owner; reused',len(chosen),'verified objects.')
if __name__=='__main__':main()
