"""Exercise original timed dialogue against the actual shared play-time counter."""
import ctypes as C,json,time
from verify_native_audio import bind
P=C.c_void_p;I=C.c_int32;U=C.c_uint32

def verify_in_game(f,present,d,check):
    elapsed=I.in_dll(f,'play_time');steps=I.in_dll(f,'frame_step_count');skip=I.in_dll(f,'event_skipping');shown=C.c_int8.in_dll(f,'messages_shown')
    saved=(elapsed.value,steps.value,skip.value,shown.value);observations=[]
    stats=bind(f,'jp_heap_statistics',None,P,P)
    def heap():
        a=I();b=I();stats(C.byref(a),C.byref(b));return a.value,b.value
    before=heap();live=bind(f,'jp_textures_live_surfaces',U);surfaces=live()
    check(bind(f,'jp_thread_bind_heap',I,P,P)(C.cast(f.jp_heap_allocate,P),C.cast(f.jp_heap_release,P))==0,'timed messages bind actual heap');bind(f,'thread_init',None)()
    try:
        steps.value=1;skip.value=0;shown.value=1
        for requested,duration in [(5,20),(30,30),(40,40)]:
            elapsed.value=5000;frames=0;returned_at=None
            check(bind(f,'jp_test_event_timed_start',I,I)(requested)==1,'timed message native thread allocated')
            while True:
                bind(f,'thread_yield',None)();phase=bind(f,'jp_test_event_dialogue_phase',I)()
                if phase==6:break
                if phase==2 and returned_at is None:returned_at=elapsed.value-5000
                frames+=1;assert frames<100
                bind(f,'bitmap_flush_queue',None)();check(bind(f,'jp_memory_status',I)()==0,'timed dialogue upload healthy')
                check(bind(present,'kmRender',U)()==0,'timed dialogue frame submitted')
                deadline=time.perf_counter()+10
                while True:
                    rc=bind(present,'jp_present_poll',I)()
                    if rc==0:break
                    assert rc==12 and time.perf_counter()<deadline
                    time.sleep(.001)
                check(bind(present,'kmFlipFrameBuffer',U)()==0,'timed dialogue frame presented');bind(present,'kmResetPointer',None)()
                bind(f,'play_time_count',None)()
            check(returned_at==duration,'timed message accounts for opening fade elapsed time')
            check(frames==duration+23 and elapsed.value==5000+frames,'timed message plus explicit hold and close preserve shared clock')
            check(bind(f,'jp_test_event_dialogue_released',I)()==1 and heap()==before and live()==surfaces,'timed dialogue restores heap and texture ownership')
            observations.append(dict(requested=requested,message_returned_after=returned_at,total_yields=frames,play_time=elapsed.value))
    finally:
        bind(f,'thread_destroy_all',None)();check(bind(f,'jp_scheduler_shutdown',I)()==0,'timed dialogue releases borrowed root')
        elapsed.value,steps.value,skip.value,shown.value=saved
    (d/'event_timed.json').write_text(json.dumps(dict(observations=observations,clock='original play_time_count called once per fixture-rendered step',full_dispatcher_clock_integration=False),indent=2)+'\n')
