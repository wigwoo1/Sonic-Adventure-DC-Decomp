"""Verify original stage task cleanup preserves persistent level seven."""
import argparse,ctypes as C,hashlib,json,os
from pathlib import Path
from native_task_test_support_v2 import Task,Callback
from verify_native_audio import bind
P=C.c_void_p;I=C.c_int
p=argparse.ArgumentParser();p.add_argument('--build',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
b=json.loads((a.build/'build_verification.json').read_bytes());dll=Path(b['frames_DLL'])
assert hashlib.sha256(dll.read_bytes()).hexdigest()==b['frames_DLL_sha256']
keep_dir=os.add_dll_directory(str(dll.parent));present=C.CDLL(b['present_DLL']);f=C.CDLL(str(dll))
bind(f,'jp_heap_reset',None)();bind(f,'task_init',None)()
steps=[];destroyed=[];levels={}
@Callback
def step(ptr):steps.append(levels[ptr])
@Callback
def destroy(ptr):destroyed.append(levels[ptr])
create=bind(f,'task_create',P,C.c_uint16,I,P)
for level in range(8):
    ptr=create(0,8 if level==7 else level,C.cast(step,P));assert ptr;levels[ptr]=level
    Task.from_address(ptr).destructor=C.cast(destroy,P).value
bind(f,'task_destroy_levels_0_to_6',None)()
assert sorted(destroyed)==list(range(7)),destroyed
bind(f,'task_step_all',None)();assert steps==[7],steps
bind(f,'task_destroy_levels_0_to_6',None)();assert len(destroyed)==7
bind(f,'task_destroy_all',None)();assert destroyed[-1]==7 and len(destroyed)==8
result={'status':'original_stage_task_cleanup_preserves_level_7_verified','destroyed_levels':destroyed,'surviving_steps':steps,'frames_DLL_sha256':b['frames_DLL_sha256'],'overall_completion_percent':10,'full_stage_stop_executed':False}
assert not a.output.exists();a.output.write_text(json.dumps(result,indent=2)+'\n');print(result['status'])
