"""Run original event queue ownership checks in the initialized game heap."""
import ctypes as C,json
from verify_native_audio import bind

def verify_in_game(f,d,check):
    stats=bind(f,'jp_heap_statistics',None,C.c_void_p,C.c_void_p)
    def heap():
        total=C.c_int32();largest=C.c_int32();stats(C.byref(total),C.byref(largest));return total.value,largest.value
    before=heap();probe=bind(f,'jp_test_event_queues',C.c_int32)
    for i in range(3):
        result=probe();check(result==0,'original event queue fields and ownership pass '+str(i)+' result '+str(result))
        check(heap()==before,'event queues and task destruction restore full heap '+str(i))
    (d/'event_queues.json').write_text(json.dumps(dict(repetitions=3,heap_before_after=before,original_allocation_and_enqueue=True,existing_cleanup_owner_reused=True,motion_rendering_and_path_movement_verified=False),indent=2)+'\n')
