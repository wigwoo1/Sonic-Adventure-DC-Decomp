"""Fixture owners for original stage_stop in an initialized game runtime."""
import ctypes as C,json
from native_task_test_support_v2 import Task,Callback
from verify_native_audio import bind
P=C.c_void_p;I=C.c_int32;U=C.c_uint32

def verify_in_game(f,d,check):
    stats=bind(f,'jp_heap_statistics',None,P,P)
    def heap():
        total=I();largest=I();stats(C.byref(total),C.byref(largest));return total.value,largest.value
    before=heap();destroyed=[];levels={}
    @Callback
    def step(ptr):pass
    @Callback
    def destroy(ptr):destroyed.append(levels[ptr])
    create=bind(f,'task_create',P,C.c_uint16,I,P)
    for level in (0,6,7):
        ptr=create(0,8 if level==7 else level,C.cast(step,P));check(bool(ptr),'stage fixture task allocated')
        levels[ptr]=level;Task.from_address(ptr).destructor=C.cast(destroy,P).value
    check(bind(f,'jp_thread_bind_heap',I,P,P)(C.cast(f.jp_heap_allocate,P),C.cast(f.jp_heap_release,P))==0,'stage threads bind actual game heap')
    bind(f,'thread_init',None)()
    thread=bind(f,'thread_create',P,P,P,I)(C.cast(step,P),None,0);check(bool(thread),'stage fixture thread allocated')
    ended=[]
    @C.CFUNCTYPE(None)
    def thread_end():ended.append('thread')
    bind(f,'thread_set_destructor',None,P,P)(thread,C.cast(thread_end,P))
    # Eight qualified 96-byte native particle records, pointer-aligned.
    particles=(C.c_uint64*96)();anim=(C.c_uint64*4)()
    bind(f,'particle_init',None,P,U)(particles,8)
    pool=bind(f,'particle_pool_create',P,P,U)(anim,64);check(bool(pool),'stage fixture particle pool allocated')
    check(bool(bind(f,'particle_alloc',P,P,P)(pool,None)),'stage fixture particle allocated')
    bind(f,'jp_original_stage_stop',None)()
    check(ended==['thread'],'original stage stop destroys thread once')
    check(sorted(destroyed)==[0,6],'original stage stop preserves level seven')
    bind(f,'jp_original_stage_stop',None)()
    check(ended==['thread'] and sorted(destroyed)==[0,6],'original stage stop repeat is safe')
    bind(f,'task_destroy',None,P)(next(ptr for ptr,level in levels.items() if level==7))
    check(sorted(destroyed)==[0,6,7],'fixture persistent task reclaimed separately')
    check(bind(f,'jp_scheduler_shutdown',I)()==0,'stage scheduler releases borrowed root safely')
    check(heap()==before,'original stage stop restores fixture heap allocations')
    (d/'stage_stop.json').write_text(json.dumps(dict(thread_destructors=ended,task_destructors=destroyed,heap_before_after=before,original_stage_stop_executed=True),indent=2)+'\n')
