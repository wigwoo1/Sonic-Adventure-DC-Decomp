"""Inventory original Ninja Easy rendering for the genuine actor shadow path."""
import argparse,hashlib,json,re,subprocess
from pathlib import Path
from build_native_renderer_object_v3 import coff_symbols
from build_native_event_draw_bridge import inventory
from native_movie_plan import PIN
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    ap.add_argument('--inventory-unsafe-casts',action='store_true')
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';name='sdk/ninja/njModelE.c'
    raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+name]);assert raw==(u/name).read_bytes()
    d.mkdir();src=d/'external_njModelE.c';src.write_bytes(raw);obj=d/'easy_renderer.obj'
    cmd=b['event_queues_build']['compile_commands'][0][:];cmd[cmd.index('-c')+1]=str(src);cmd[cmd.index('-o')+1]=str(obj)
    if a.inventory_unsafe_casts:
        cmd+=['-Wno-pointer-to-int-cast','-Wno-int-to-pointer-cast','-Wno-int-to-void-pointer-cast']
    run=subprocess.run(cmd,capture_output=True);(d/'compile.log').write_bytes(run.stdout+run.stderr)
    report=dict(status='easy_renderer_compile_diagnostics',upstream_commit=PIN,original_source=name,original_source_sha256=sha(src),compile_command=cmd,compile_exit_code=run.returncode,diagnostics=(run.stdout+run.stderr).decode(errors='replace'),linked=False,executed=False,overall_completion_percent=10)
    if run.returncode==0:
        syms=coff_symbols(obj);refs=sorted({s['name'] for s in syms if s['section']==0 and s['name']});defs=sorted({s['name'] for s in syms if s['section']>0})
        _,providers=inventory(b['collision_records_build']['command'])
        report.update(status='original_easy_renderer_compiled_inventory_only',object_sha256=sha(obj),undefined_symbols=refs,defined_symbols=defs,current_object_providers={n:providers[n] for n in refs if n in providers},not_defined_in_current_objects=[n for n in refs if n not in providers])
    report['limitations']=['Compilation/export lookup does not verify native pointer safety, hardware independence or rendering behavior.','Simple and Easy pipelines must not be treated as equivalent without evidence.','Actor shadows and full create/step remain unconnected.']
    report['pointer_cast_diagnostics_suppressed_for_inventory_only']=a.inventory_unsafe_casts
    (d/'inventory.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({n:report[n] for n in ('status','compile_exit_code','diagnostics')}))
    if run.returncode==0:print(json.dumps(dict(not_defined_in_current_objects=report['not_defined_in_current_objects'])))
if __name__=='__main__':main()
