"""Add checked SDK model entry and original Easy light-setting owner."""
import argparse,copy,hashlib,json,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from rewrite_sprite_float_operations import rewrite
from native_movie_plan import PIN
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':sdk/ninja/njModelE.c']);assert raw==(u/'sdk/ninja/njModelE.c').read_bytes()
    proof=r/'outputs/sonic-adventure/analysis/jp_native_easy_model_verification.json';prior=json.loads(proof.read_bytes())
    parent=base/'external_easy_material.c';assert sha(parent)==prior['generated_sha256']['external_easy_material.c']
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    source=d/'external_easy_material_sdk.c';names=['njSetEasyLight','njSetEasyLightIntensity'];bodies={n:function(raw,n) for n in names}
    source.write_bytes(b'#include "jp_native_easy_projection.h"\n#include <string.h>\n'+parent.read_bytes()+b'\nstatic struct calc_work calc;\n'+b'\n'.join(bodies.values())+b'\n_Static_assert(sizeof(calc)==sizeof(struct jp_easy_calc_work),"native Easy light state");\nvoid jp_easy_light_snapshot(struct jp_easy_calc_work *out){memcpy(out,&calc,sizeof(*out));}\nvoid jp_easy_light_restore(const struct jp_easy_calc_work *in){memcpy(&calc,in,sizeof(*in));}\n')
    template=b['event_queues_build']['compile_commands'][0];sdk=template[:template.index('-c')];commands=[]
    def run(cmd,name):
        done=subprocess.run(cmd,capture_output=True);(d/(name+'.log')).write_bytes(done.stderr);assert done.returncode==0,done.stderr.decode();commands.append(cmd);return done.stdout
    flat=d/'material_flat.c';flat.write_bytes(run(sdk+['-E','-P',str(source)],'preprocess'))
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(flat)],'ast'))
    transformed,stats=rewrite(flat.read_bytes(),tree,names+['njSetEasyLightColor','jp_easy_model_clipped','jp_easy_material_start'])
    rz=d/'material_sdk_rz.c';rz.write_bytes(transformed);objects=[]
    for src in (rz,r/'outputs/sonic-adventure/native/jp_native_easy_sdk.c'):
        obj=d/(src.stem+'.obj');run(sdk+['-c',str(src),'-o',str(obj)],src.stem);objects.append(obj)
    link=b['easy_model_build']['command'][:];old=str(base/'material_rz.obj');assert link.count(old)==1;link[link.index(old)]=str(objects[0]);link.insert(link.index('-o'),str(objects[1]));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for name in names+['njEasyDrawModel','_njEasyDrawModel','jp_easy_light_snapshot','jp_easy_light_restore','jp_easy_model_scope_begin','jp_easy_model_scope_status','jp_easy_model_scope_end']:link+=['-Xlinker','/export:'+name]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]));run([link[0],'@'+str(rsp)],'link')
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['easy_sdk_build']=dict(command=link,commands=commands,original_light_bodies_sha256={n:hashlib.sha256(body).hexdigest() for n,body in bodies.items()},float_rewrite=stats,prior_material_proof_sha256=sha(proof),authored_source_sha256={str(p.relative_to(r)):sha(p) for p in [r/'outputs/sonic-adventure/native/jp_native_easy_sdk.c',r/'outputs/sonic-adventure/native/jp_native_easy_sdk.h']},runtime_verified=False,private_only=True)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Checked SDK Easy model entry and original lighting setters linked.')
if __name__=='__main__':main()
