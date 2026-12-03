"""Add bounded native translation of Easy projection and verify ABI layouts."""
import argparse,copy,hashlib,json,re,shutil,subprocess
from pathlib import Path
from native_movie_plan import PIN
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
FIELDS=['light_direction','negative_diffuse','point_count','queue_points','points','normals','ambient','projection_x','projection_y','center_x','center_y','cache_points']
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':sdk/ninja/njModelE.c']);assert raw==(u/'sdk/ninja/njModelE.c').read_bytes()
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    source=r/'outputs/sonic-adventure/native/jp_native_easy_projection.c';header=source.with_suffix('.h')
    template=b['event_queues_build']['compile_commands'][0];sdk=template[:template.index('-c')];commands=[]
    def run(cmd,name):
        result=subprocess.run(cmd,capture_output=True);(d/(name+'.log')).write_bytes(result.stdout+result.stderr);assert result.returncode==0,(result.stdout+result.stderr).decode();commands.append(cmd)
    obj=d/'easy_projection.obj';run(sdk+['-c',str(source),'-o',str(obj)],'compile')
    ir=d/'easy_projection.ll';run(sdk+['-S','-emit-llvm',str(source),'-o',str(ir)],'llvm')
    assert not re.search(r'\b(?:fadd|fsub|fmul|fdiv|fcmp)\b',ir.read_text())
    layout=d/'layout.c';layout.write_text('#include "jp_native_easy_projection.h"\nconst unsigned easy_layout[]={sizeof(struct jp_easy_calc_work),'+','.join('__builtin_offsetof(struct jp_easy_calc_work,'+n+')' for n in FIELDS)+'};\n')
    layouts={}
    for name,target in [('native','x86_64-pc-windows-msvc'),('original_LP32','i686-pc-windows-msvc')]:
        flags=[('--target='+target) if x.startswith('--target=') else x for x in sdk];out=d/(name+'_layout.ll')
        run(flags+['-S','-emit-llvm',str(layout),'-o',str(out)],name+'_layout')
        row=re.search(r'@easy_layout\s*=.*?constant \[\d+ x i32\] \[(.*?)\]',out.read_text(),re.S);assert row
        values=list(map(int,re.findall(r'i32 (\d+)',row[1])));assert len(values)==13
        layouts[name]=dict(zip(['sizeof']+FIELDS,values))
    assert layouts['native']['sizeof']==80 and layouts['original_LP32']['sizeof']==56
    link=b['easy_emit_build']['command'][:];link.insert(link.index('-o'),str(obj));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll');link+=['-Xlinker','/export:jp_easy_project']
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]))
    run([link[0],'@'+str(rsp)],'link')
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['easy_projection_build']=dict(command=link,commands=commands,upstream_commit=PIN,original_source_sha256=hashlib.sha256(raw).hexdigest(),layouts=layouts,authored_source_sha256={str(p.relative_to(r)):sha(p) for p in (source,header,r/'outputs/sonic-adventure/native/jp_native_easy_emit.h')},object_sha256=sha(obj),llvm_sha256=sha(ir),native_FP_operations=0,runtime_verified=False,hardware_cache_effects_emulated=False,private_only=True)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Easy projection linked; native 80-byte and original 56-byte layouts verified.')
if __name__=='__main__':main()
