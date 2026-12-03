"""Add real SDK light creation/deletion to existing Ninja state owners."""
import argparse,copy,hashlib,json,shutil,subprocess,re
from pathlib import Path
from build_native_renderer_object_v3 import coff_symbols
from native_movie_plan import PIN
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    link=b['camera_lighting_build']['command'][:];kept={x:sha(x) for x in link if x.endswith('.obj')}
    providers={s['name'] for obj in kept for s in coff_symbols(Path(obj)) if s['section']>0}
    assert not {'njCreateLight','njDeleteLight'}&providers
    assert {'_nj_light_control_','_nj_light_material_','njLightSystemInit','jp_sdk_motion_to_int','jp_rz_camera_sqrt'}<=providers
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';original={}
    for n in ('sdk/ninja/njCreateLight.c','sdk/ninja/njDeleteLight.c','sdk/ninja/njLightSystemInit.c','sdk/include/ninja.h','sdk/include/njtypes.h'):
        raw=(u/n).read_bytes();assert raw==subprocess.check_output(['git','-C',str(u),'show',PIN+':'+n]);original[n]=raw
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    sdk=b['event_queues_build']['compile_commands'][0];sdk=sdk[:sdk.index('-c')];commands=[];objects=[]
    def run(cmd,label):
        x=subprocess.run(cmd,capture_output=True);(d/(label+'.log')).write_bytes(x.stderr);commands.append(cmd)
        assert x.returncode==0 and not x.stderr,(label,x.stderr.decode(errors='replace'));return x.stdout
    delete=d/'external_delete_light.c';delete.write_bytes(original['sdk/ninja/njDeleteLight.c'])
    source=r/'outputs/sonic-adventure/native/jp_native_light_create.c'
    for src,tag in [(source,'light_create'),(delete,'light_delete')]:
        obj=d/(tag+'.obj');run(sdk+['-c',str(src),'-o',str(obj)],tag+'_compile');objects.append(obj)
        ir=d/(tag+'.ll');run(sdk+['-S','-emit-llvm',str(src),'-o',str(ir)],tag+'_llvm')
        assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
    for obj in objects:link.insert(link.index('-o'),str(obj))
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll');link+=['-Xlinker','/export:njCreateLight','-Xlinker','/export:njDeleteLight']
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]));run([link[0],'@'+str(rsp)],'link')
    for n,h in kept.items():assert sha(n)==h
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    authored=[source,Path(__file__).resolve()]
    out['authored_source_sha256'].update({p.relative_to(r).as_posix():sha(p) for p in authored})
    out['light_create_build']=dict(command=link,commands=commands,upstream_commit=PIN,private_only=True,runtime_verified=False,
        baseline_sha256=sha(base/'build_verification.json'),original_source_sha256={n:hashlib.sha256(v).hexdigest() for n,v in original.items()},
        kept_objects_sha256=kept,new_objects_sha256={str(p):sha(p) for p in objects},native_control_and_material_owners_reused=True,
        light_control_negative_count_guard=True,LLVM_sha256={p.name:sha(p) for p in d.glob('*.ll')})
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('SDK light creation/deletion linked with existing control/material owners.',flush=True)
if __name__=='__main__':main()
