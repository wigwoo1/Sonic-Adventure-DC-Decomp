"""Fresh-process actual-triangle/world/camera integration check, not bit proof."""
import argparse,ctypes as C,hashlib,json
from pathlib import Path
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    b=json.loads((a.build/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    for n,h in b['authored_source_sha256'].items():assert sha(r/n)==h,n
    f=C.CDLL(b['frames_DLL']);run=f.jp_test_polygon_sweep;run.restype=C.c_int;run.argtypes=[]
    count=f.jp_test_polygon_sweep_checks;count.restype=C.c_int;count.argtypes=[]
    values=(C.c_float*12)();observe=f.jp_test_polygon_sweep_observe;observe.restype=None;observe.argtypes=[C.c_void_p]
    result=run();observe(values)
    report=dict(status='PASS' if result==0 else 'FAIL',result=result,native_checks=count(),observations=list(values),
        build_metadata_sha256=sha(a.build/'build_verification.json'),frames_DLL_sha256=sha(b['frames_DLL']),verifier_sha256=sha(__file__),
        fresh_process_only=True,original_instruction_or_general_collision_qualification=False,
        triangle_draw_debug_path_exercised=False,production_camera_task_verified=False,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report));assert result==0,('Native triangle sweep fixture failed at C line',result)
if __name__=='__main__':main()
