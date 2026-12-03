"""Compile the unchanged stage-stop body and inventory teardown dependencies."""
import argparse,hashlib,json,subprocess
from pathlib import Path
from build_native_renderer_object_v3 import coff_symbols
from native_movie_plan import PIN
from build_native_texture_runtime import function
def main():
    p=argparse.ArgumentParser()
    p.add_argument('--source',default='src/stage/stage.c')
    p.add_argument('--private-includes',type=Path)
    for n in ('workspace','upstream','build','output'):p.add_argument('--'+n,type=Path,required=True)
    a=p.parse_args();r,u,bdir,d=(getattr(a,n).resolve() for n in ('workspace','upstream','build','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((bdir/'build_verification.json').read_bytes())
    raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+a.source])
    assert raw==(u/a.source).read_bytes()
    body=function(raw,'stage_stop')
    d.mkdir();source=d/'external_stage_stop.c'
    source.write_bytes(b'#include <ninja.h>\n#include \"sound/sound.h\"\n#include \"system/task.h\"\n#include \"system/thread.h\"\n#include \"effect/particle.h\"\n'+body+b'\nvoid jp_original_stage_stop(void){stage_stop();}\n')
    c=b['trial_times_build']['commands'][0]['command'][:]
    c[c.index('-c')+1]=str(source);c[c.index('-o')+1]=str(d/'story.obj')
    # Upstream documents unused idle-script data; retain it unchanged.
    c.append('-Wno-unused-variable')
    c.insert(1,'-I'+str(u/'modules'))
    c.insert(1,'-I'+str(u/'events'))
    c.insert(1,'-I'+str((u/a.source).parent))
    if a.private_includes:c.insert(1,'-I'+str(a.private_includes.resolve()))
    rsp=d/'compile.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in c[1:]))
    run=subprocess.run([c[0],'@'+str(rsp)],capture_output=True);(d/'compile.log').write_bytes(run.stdout+run.stderr)
    assert run.returncode==0,(run.stdout+run.stderr).decode()
    symbols=coff_symbols(d/'story.obj')
    refs=sorted({s['name'] for s in symbols if s['section']==0 and s['value']==0 and s['name']})
    result={'status':'original_stage_stop_compiled_dependencies_inventoried','original_sha256':hashlib.sha256(raw).hexdigest(),'object_sha256':hashlib.sha256((d/'story.obj').read_bytes()).hexdigest(),'compile_command':c,'undefined_symbols':refs,'script_dependencies':[n for n in refs if n.startswith('script_')],'linked':False,'runtime_verified':False,'dummy_callbacks_created':False,'overall_completion_percent':10}
    result['original_source']=a.source
    result['original_body_sha256']=hashlib.sha256(body).hexdigest()
    (d/'inventory.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'references':len(refs),'scripts':len(result['script_dependencies']),'undefined_symbols':refs}))
if __name__=='__main__':main()
