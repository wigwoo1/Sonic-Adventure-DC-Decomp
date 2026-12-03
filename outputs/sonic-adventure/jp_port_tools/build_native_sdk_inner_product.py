"""Link the authored SDK FIPR boundary using the existing numerical provider."""
import argparse,copy,hashlib,json,re,shutil,subprocess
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
    link=b['camera_placement_build']['command'][:];kept={p:sha(p) for p in link if p.endswith('.obj')}
    providers={}
    for p in kept:
        for s in coff_symbols(Path(p)):
            if s['section']>0:providers.setdefault(s['name'],[]).append(p)
    assert 'njInnerProduct' not in providers
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';original=u/'sdk/ninja/njInnerProduct.c'
    assert original.read_bytes()==subprocess.check_output(['git','-C',str(u),'show',PIN+':sdk/ninja/njInnerProduct.c'])
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    sdk=b['event_queues_build']['compile_commands'][0];sdk=sdk[:sdk.index('-c')];commands=[]
    def run(cmd,label):
        x=subprocess.run(cmd,capture_output=True);(d/(label+'.log')).write_bytes(x.stderr);commands.append(cmd)
        assert not x.returncode and not x.stderr,(label,x.stderr.decode(errors='replace'))
    source=r/'outputs/sonic-adventure/native/jp_native_sdk_inner_product.c';obj=d/'sdk_inner_product.obj'
    run(sdk+['-c',str(source),'-o',str(obj)],'compile');ir=d/'inner_product.ll'
    run(sdk+['-S','-emit-llvm',str(source),'-o',str(ir)],'llvm')
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
    link.insert(link.index('-o'),str(obj));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    link+=['-Xlinker','/export:njInnerProduct']
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]));run([link[0],'@'+str(rsp)],'link')
    for p,h in kept.items():assert sha(p)==h
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    authored=[source,Path(__file__).resolve(),r/'outputs/sonic-adventure/jp_port_tools/verify_native_sdk_inner_product.py']
    out['authored_source_sha256'].update({p.relative_to(r).as_posix():sha(p) for p in authored})
    out['sdk_inner_product_build']=dict(command=link,commands=commands,upstream_commit=PIN,private_only=True,runtime_verified=False,
        baseline_metadata_sha256=sha(base/'build_verification.json'),kept_objects_sha256=kept,new_objects_sha256={str(obj):sha(obj)},
        original_sdk_source_sha256=sha(original),reused_FIPR_implementation='Existing static inline sh4_fipr value service; no numerical state owner',
        numeric_header_sha256=sha(r/'outputs/sonic-adventure/third_party/skmp-sh4-fpu/sh4_fpu_approx.h'),
        LLVM_sha256=sha(ir),fourth_components_zero=True,numerical_mode='RZ_DN1_value_only')
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('SDK njInnerProduct linked with existing FIPR provider; behavior qualification pending.')

if __name__=='__main__':main()
