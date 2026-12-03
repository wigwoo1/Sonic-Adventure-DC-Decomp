"""Exercise native fibers against the private original-game heap runtime."""
import argparse,ctypes as C,hashlib,json,subprocess,sys
from pathlib import Path
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','compiler','heap','output'):ap.add_argument('--'+n,type=Path,required=True)
    ap.add_argument('--child',action='store_true');a=ap.parse_args()
    r,c,h,d=(getattr(a,n).resolve() for n in ('workspace','compiler','heap','output'))
    manifest=h/'build_verification.json';b=json.loads(manifest.read_bytes())
    heap=Path(b['private_DLL']);assert sha(heap)==b['DLL_sha256']
    if a.child:
        lib=C.CDLL(str(heap));lib.jp_heap_reset()
        test=C.CDLL(str(d/'scheduler_heap.dll'))
        fn=test.jp_test_scheduler_heap;fn.argtypes=[C.c_void_p]*3;fn.restype=C.c_int
        count=fn(C.cast(lib.jp_heap_allocate,C.c_void_p),C.cast(lib.jp_heap_release,C.c_void_p),C.cast(lib.jp_heap_statistics,C.c_void_p))
        assert count>0;print(json.dumps({'exhaustion_thread_count':count,'status':'verified'}));return
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    src=r/'outputs/sonic-adventure/native'
    names=['jp_native_context_win32.c','jp_native_scheduler.c','jp_native_thread_state.c','test_native_scheduler_heap.c']
    upstream=r/'work/sonic-adventure/reshaped-sonic-adventure-review'
    header=upstream/'src/system/thread.h'
    original=subprocess.check_output(['git','-C',str(upstream),'show','25a3d3154dbe657325e97dbe8c5291086f6af5c0:src/system/thread.h'])
    assert original==header.read_bytes()
    cmd=[str(c),'--target=x86_64-pc-windows-msvc','-std=c17','-O2','-Wall','-Wextra','-Werror','-shared','-I'+str(upstream/'src'),*[str(src/n) for n in names],'-o',str(d/'scheduler_heap.dll')]
    for name in ('thread_get_data','thread_set_status','thread_get_status','thread_set_unk_1c','thread_get_unk_1c','thread_set_destructor','thread_yield','thread_start','thread_destroy','thread_destroy_all','thread_exit','thread_create','thread_create_child','thread_insert_before','thread_init'):cmd += ['-Xlinker','/export:'+name]
    cmd += ['-Xlinker','/export:thread_current,DATA']
    build=subprocess.run(cmd,capture_output=True);(d/'build.log').write_bytes(build.stdout+build.stderr)
    assert build.returncode==0 and not build.stdout and not build.stderr
    run=subprocess.run([sys.executable,'-B',__file__,'--workspace',str(r),'--compiler',str(c),'--heap',str(h),'--output',str(d),'--child'],capture_output=True,timeout=30)
    (d/'runtime.log').write_bytes(run.stdout+run.stderr)
    assert run.returncode==0 and not run.stderr,(run.returncode,run.stderr.decode(errors='replace'))
    result={'status':'native_scheduler_original_heap_verified','runtime':json.loads(run.stdout),'build_exit':build.returncode,'runtime_exit':run.returncode,'compile_command':cmd,'compiler_sha256':sha(c),'heap_manifest_sha256':sha(manifest),'heap_DLL_sha256':sha(heap),'test_DLL_sha256':sha(d/'scheduler_heap.dll'),'source_sha256':{n:sha(src/n) for n in names+['jp_native_context.h','jp_native_scheduler.h','jp_native_thread_init.h']},'verifier_sha256':sha(__file__),'overall_completion_percent':10,'game_event_playback_integrated':False}
    result['original_thread_header_sha256']=sha(header)
    result['original_thread_state_entry_points_verified']=True
    (d/'verification.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result['runtime']))
if __name__=='__main__':main()
