"""Inventory full original event control without executing Dreamcast hardware paths."""
import argparse,hashlib,json,re,subprocess
from pathlib import Path
from native_movie_plan import PIN
from build_native_renderer_object_v3 import coff_symbols

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review'
    raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':src/event/play.c']);assert raw==(u/'src/event/play.c').read_bytes()
    marker=b'/* where an event';assert raw.count(marker)==1
    adapted=raw.replace(marker,b'#include "gcc/src/system/port.h"\n#define GCC 1\n'+marker)
    d.mkdir();src=d/'external_event_control_inventory.c';src.write_bytes(adapted);obj=d/'event_control.obj'
    cmd=b['event_dialogue_build']['compile_command'][:];cmd[cmd.index('-c')+1]=str(src);cmd[cmd.index('-o')+1]=str(obj)
    cmd.insert(1,'-I'+str(u));cmd+=['-Wno-pointer-to-int-cast','-Wno-int-to-pointer-cast']
    run=subprocess.run(cmd,capture_output=True);(d/'compile.log').write_bytes(run.stdout+run.stderr)
    result=dict(original_sha256=hashlib.sha256(raw).hexdigest(),pinned_revision=PIN,compile_command=cmd,compile_exit_code=run.returncode,diagnostics=(run.stdout+run.stderr).decode(),inventory_only=True,unsafe_pointer_casts_not_repaired=True,retail_module_address_not_adapted=True,executed=False,overall_completion_percent=10)
    if run.returncode==0:
        refs=sorted({s['name'] for s in coff_symbols(obj) if s['section']==0 and s['value']==0 and s['name']})
        tool=Path(cmd[0]).with_name('llvm-readobj.exe');providers={};hashes={}
        for dll in Path(b['frames_DLL']).parent.glob('*.dll'):
            exports=subprocess.check_output([str(tool),'--coff-exports',str(dll)],text=True)
            hashes[dll.name]=sha(dll)
            for name in re.findall(r'^  Name: (.+)$',exports,re.M):providers.setdefault(name,[]).append(dll.name)
        result.update(status='full_event_control_compiled_inventory_only',object_sha256=sha(obj),undefined_symbols=refs,exported_providers={n:providers[n] for n in refs if n in providers},not_exported=[n for n in refs if n not in providers],provider_sha256=hashes)
    else:result['status']='full_event_control_compile_diagnostics'
    (d/'inventory.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:result[k] for k in ('status','compile_exit_code','diagnostics')}))
    if run.returncode==0:print(json.dumps(dict(references=len(refs),not_exported=result['not_exported'])))
if __name__=='__main__':main()
