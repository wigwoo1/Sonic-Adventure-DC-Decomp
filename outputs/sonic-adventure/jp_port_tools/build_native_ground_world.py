"""Connect pinned world query owners and ground lookup to native mesh heights."""
import argparse, copy, hashlib, json, re, shutil, subprocess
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
    for n in ('world','ground'):
        raw[n]=subprocess.check_output(['git','-C',str(u),'show',PIN+':src/collision/'+n+'.c'])
        assert raw[n]==(u/('src/collision/'+n+'.c')).read_bytes()
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    names=['world_add','world_collect_all','world_list_all','world_list_near']
    declarations=[]
    for n in ['NEAR_ADDED','NEAR_LAND','ADDED','ADDED_MARGIN','OFF_CENTER_SQUARED','TURNED_ANGLE_BITS']:
        declarations.append(re.search(rb'^#define '+n.encode()+rb' .*$',raw['world'],re.M).group())
    for n in ['world_count','world_objects','world_near_added','world_near_land','world_land',
              'world_added_count','world_added','world_near_added_count','world_near_land_count','world_land_enabled']:
        matches=re.findall(rb'^[A-Za-z_][^;\n{}]*\b'+n.encode()+rb'(?:\[[^\]]+\])?(?:\s*=\s*[^;]+)?;',raw['world'],re.M)
        assert len(matches)==1,n;declarations.append(matches[0])
    bodies={n:function(raw['world'],n) for n in names}
    bodies['ground_below']=function(raw['ground'],'ground_below')
    src=d/'external_ground_world.c'
    header=b'#include <string.h>\n#include <ninja.h>\n#include "system/task.h"\n#include "collision/world.h"\n#include "collision/ground.h"\n#include "collision/mesh.h"\n#include "collision/polygon.h"\n'
    fixture=r/'outputs/sonic-adventure/native/test_native_ground_world.h'
    header+=b'#include "system/util.h"\n'
    src.write_bytes(header+b'\n'.join(declarations)+b'\n'+b'\n'.join(bodies[n] for n in names)+b'\n#define GCC 1\n'+bodies['ground_below']+b'\n#include "test_native_ground_world.h"\n')
    obj=d/'ground_world.obj';cmd=b['event_queues_build']['compile_commands'][0][:]
    cmd[cmd.index('-c')+1]=str(src);cmd[cmd.index('-o')+1]=str(obj)
    run=subprocess.run(cmd,capture_output=True);(d/'compile.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    helper=r/'outputs/sonic-adventure/native/jp_native_vector_length.c';helper_obj=d/'vector_length.obj'
    helper_cmd=cmd[:];helper_cmd[helper_cmd.index('-c')+1]=str(helper);helper_cmd[helper_cmd.index('-o')+1]=str(helper_obj)
    run=subprocess.run(helper_cmd,capture_output=True);(d/'helper_compile.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    link=b['mesh_heights_build']['command'][:]
    for linked_obj in (obj,helper_obj):link.insert(link.index('-o'),str(linked_obj))
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in names+['ground_below','jp_test_ground_world','jp_test_ground_world_checks']:link+=['-Xlinker','/export:'+n]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]))
    run=subprocess.run([link[0],'@'+str(rsp)],capture_output=True);(d/'link.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['ground_world_build']=dict(command=link,compile_command=cmd,helper_compile_command=helper_cmd,helper_sha256=sha(helper),original_bodies_sha256={n:hashlib.sha256(v).hexdigest() for n,v in bodies.items()},original_source_sha256={n:hashlib.sha256(v).hexdigest() for n,v in raw.items()},fixture_sha256=sha(fixture),generated_source_sha256=sha(src),runtime_verified=False,private_only=True)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original ground/world query chain linked.')
if __name__=='__main__':main()
