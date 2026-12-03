"""Link the pinned original Easy traversal behind checked native registries."""
import argparse,copy,hashlib,json,shutil,subprocess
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
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':sdk/ninja/njModelE.c']);assert raw==(u/'sdk/ninja/njModelE.c').read_bytes()
    original=function(raw,'_njEasyDrawObject');adapted=original.replace(b'_njEasyDrawObject',b'jp_easy_object_original')
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    external=d/'external_easy_object.c';external.write_bytes(b'#include "jp_native_easy_object.h"\nvoid _njEasyDrawModel(NJS_MODEL *);\n#define EVAL_UNIT (NJD_EVAL_UNIT_POS|NJD_EVAL_UNIT_ANG|NJD_EVAL_UNIT_SCL)\n'+adapted)
    template=b['event_queues_build']['compile_commands'][0];sdk=template[:template.index('-c')];commands=[]
    def run(cmd,name):
        done=subprocess.run(cmd,capture_output=True);(d/(name+'.log')).write_bytes(done.stderr);assert done.returncode==0,done.stderr.decode();commands.append(cmd)
    sources=[external,r/'outputs/sonic-adventure/native/jp_native_easy_object.c'];objects=[]
    for src in sources:
        obj=d/(src.stem+'.obj');run(sdk+['-c',str(src),'-o',str(obj)],src.stem);objects.append(obj)
    link=b['easy_sdk_build']['command'][:]
    for obj in objects:link.insert(link.index('-o'),str(obj))
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for name in ('njEasyDrawObject','_njEasyDrawObject','jp_easy_object_scope_begin','jp_easy_object_scope_status','jp_easy_object_scope_end'):link+=['-Xlinker','/export:'+name]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]));run([link[0],'@'+str(rsp)],'link')
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['easy_object_build']=dict(command=link,commands=commands,original_traversal_sha256=hashlib.sha256(original).hexdigest(),adapted_traversal_sha256=hashlib.sha256(adapted).hexdigest(),adaptation='rename self-recursive entry only',authored_source_sha256={str(p.relative_to(r)):sha(p) for p in [sources[1],r/'outputs/sonic-adventure/native/jp_native_easy_object.h']},runtime_verified=False,private_only=True)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original Easy object traversal linked behind checked scopes.')
if __name__=='__main__':main()
