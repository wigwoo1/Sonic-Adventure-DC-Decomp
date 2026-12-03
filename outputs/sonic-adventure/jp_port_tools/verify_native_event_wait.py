"""Exercise original event waits on native fibers in the initialized game."""
import ctypes as C,json
from verify_native_audio import bind
P=C.c_void_p;I=C.c_int32

def verify_in_game(f,d,check):
    skip=I.in_dll(f,'event_skipping');owed=I.in_dll(f,'skip_owed');shown=C.c_int8.in_dll(f,'messages_shown')
    saved=(skip.value,owed.value,shown.value);stats=bind(f,'jp_heap_statistics',None,P,P)
    def heap():
        total=I();largest=I();stats(C.byref(total),C.byref(largest));return total.value,largest.value
    before=heap();observations=[]
    arrays=[(C.c_uint8*8).in_dll(f,'player_history_index'),(C.c_uint8*(256*8*12)).in_dll(f,'player_history_pos'),(C.c_uint8*(256*8*12)).in_dll(f,'player_history_ang')]
    saved_history=[bytes(x) for x in arrays]
    check(bind(f,'jp_test_event_skip_players',I)()==0,'original skip updates runner targets facing and selective history')
    check([bytes(x) for x in arrays]==saved_history,'skip fixture restores every player history byte')
    check(not any((P*8).in_dll(f,'player_tasks')),'event-wait fixture has no active player tasks')
    check(bind(f,'jp_thread_bind_heap',I,P,P)(C.cast(f.jp_heap_allocate,P),C.cast(f.jp_heap_release,P))==0,'event waits bind actual game heap')
    bind(f,'thread_init',None)();yield_thread=bind(f,'thread_yield',None)
    start=bind(f,'jp_test_event_wait_start',I,I);phase=bind(f,'jp_test_event_wait_phase',I)
    try:
        shown.value=0
        for steps,skipping,expected in [(0,0,[2]),(1,0,[1,2]),(3,0,[1,1,1,2]),(7,1,[1,2])]:
            skip.value=skipping;owed.value=0
            check(start(steps)==1,'original event wait native thread allocated')
            phases=[]
            for wanted in expected:
                yield_thread();phases.append(phase());check(phases[-1]==wanted,'original event wait yields expected frame count')
            if skipping:check(owed.value==steps-1,'original skip preserves owed movement steps')
            check(heap()==before,'event wait thread releases all heap allocations')
            observations.append(dict(steps=steps,skipping=skipping,phases=phases,skip_owed=owed.value))
    finally:
        bind(f,'thread_destroy_all',None)()
        check(bind(f,'jp_scheduler_shutdown',I)()==0,'event-wait scheduler releases borrowed root')
        skip.value,owed.value,shown.value=saved
    check(heap()==before,'event-wait fixture restores original heap')
    (d/'event_wait.json').write_text(json.dumps(dict(observations=observations,actual_native_fibers=True,active_runner_skip_tested=True,player_fixture_not_full_gameplay=True,full_event_playback=False),indent=2)+'\n')
