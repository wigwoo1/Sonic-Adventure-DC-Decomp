"""Build and execute the authored native stack backend test without retail data."""
import argparse,hashlib,json,subprocess
from pathlib import Path
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    p=argparse.ArgumentParser()
    p.add_argument('--scheduler',action='store_true')
    for n in ('workspace','compiler','output'):p.add_argument('--'+n,type=Path,required=True)
    a=p.parse_args();r,c,d=(getattr(a,n).resolve() for n in ('workspace','compiler','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    src=r/'outputs/sonic-adventure/native';names=['jp_native_context_win32.c','test_native_context.c']
    if a.scheduler:names=['jp_native_context_win32.c','jp_native_scheduler.c','test_native_scheduler.c']
    cmd=[str(c),'--target=x86_64-pc-windows-msvc','-std=c17','-O2','-Wall','-Wextra','-Werror',*[str(src/n) for n in names],'-o',str(d/'context_test.exe')]
    build=subprocess.run(cmd,capture_output=True);(d/'build.log').write_bytes(build.stdout+build.stderr)
    assert build.returncode==0 and not build.stdout and not build.stderr
    run=subprocess.run([str(d/'context_test.exe')],capture_output=True,timeout=30)
    (d/'runtime.log').write_bytes(run.stdout+run.stderr)
    assert run.returncode==0 and run.stdout.startswith(b'VERIFIED:') and not run.stderr
    result={'status':'native_context_handoff_and_cancellation_verified','compile_command':cmd,'build_exit':build.returncode,'runtime_exit':run.returncode,'runtime_output':run.stdout.decode().strip(),'compiler_sha256':sha(c),'source_sha256':{n:sha(src/n) for n in names+['jp_native_context.h']},'executable_sha256':sha(d/'context_test.exe'),'game_scheduler_integrated':False,'overall_completion_percent':10}
    if a.scheduler:
        result['status']='native_scheduler_tree_order_and_retirement_verified'
        result['source_sha256']['jp_native_scheduler.h']=sha(src/'jp_native_scheduler.h')
    (d/'verification.json').write_text(json.dumps(result,indent=2)+'\n');print(result['runtime_output'])
if __name__=='__main__':main()
