"""Link native event threads and the unchanged original stage-stop body."""
import argparse,copy,hashlib,json,shutil,subprocess
from pathlib import Path
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    cmd=b['particle_runtime_build']['command'][:]
    upstream=r/'work/sonic-adventure/reshaped-sonic-adventure-review'
    objects=[];source_hashes={};compile_commands=[]
    for name in ('jp_native_context_win32.c','jp_native_scheduler.c','jp_native_thread_state.c'):
        source=r/'outputs/sonic-adventure/native'/name;obj=d/(source.stem+'.obj')
        compile=[cmd[0],'--target=x86_64-pc-windows-msvc','-std=c17','-O2','-Wall','-Wextra','-Werror','-I'+str(upstream/'src'),'-c',str(source),'-o',str(obj)]
        run=subprocess.run(compile,capture_output=True);(d/(source.stem+'.log')).write_bytes(run.stdout+run.stderr)
        assert run.returncode==0 and not run.stdout and not run.stderr
        objects.append(obj);source_hashes[name]=sha(source);compile_commands.append(compile)
    audit=r/'work/sonic-adventure/jp-native-stage-stop-audit-v1'
    proof=json.loads((audit/'inventory.json').read_bytes());obj=audit/'story.obj'
    assert sha(obj)==proof['object_sha256'];objects.append(obj)
    for obj in objects:cmd.insert(cmd.index('-o'),str(obj))
    cmd[cmd.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    names=('thread_init','thread_create','thread_create_child','thread_insert_before','thread_yield','thread_start','thread_destroy','thread_destroy_all','thread_exit','thread_get_data','thread_get_status','thread_set_status','thread_get_unk_1c','thread_set_unk_1c','thread_set_destructor','jp_thread_bind_heap','jp_thread_initialize_checked','jp_scheduler_shutdown','jp_original_stage_stop')
    for name in names:cmd += ['-Xlinker','/export:'+name]
    cmd += ['-Xlinker','/export:thread_current,DATA']
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in cmd[1:]))
    run=subprocess.run([cmd[0],'@'+str(rsp)],capture_output=True)
    (d/'link.log').write_bytes(run.stdout+run.stderr)
    assert run.returncode==0 and not run.stdout and not run.stderr
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['stage_stop_build']={'command':cmd,'exit_code':run.returncode,'builder_sha256':sha(__file__),'source_sha256':source_hashes,'compile_commands':compile_commands,'stage_stop_object_sha256':proof['object_sha256'],'private_only':True,'runtime_verified':False}
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n')
    print('Original stage stop and native event threads linked into coherent bundle.')
if __name__=='__main__':main()
