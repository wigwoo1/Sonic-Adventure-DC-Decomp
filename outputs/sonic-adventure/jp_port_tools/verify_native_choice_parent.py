"""Verify original event choice return and cleanup through a native parent thread."""
import ctypes as C,json,time,hashlib
from verify_native_audio import bind
from verify_native_input_backend import Peripheral
from native_present_test_support import Info
from native_gpu_test_support import Failure
from verify_native_gpu import png
P=C.c_void_p;I=C.c_int32;U=C.c_uint32

def verify_in_game(manifest,f,present,window,d,check):
    pad=Peripheral.from_address((P*4).in_dll(f,'per_info')[0]);shown=C.c_int8.in_dll(f,'messages_shown');skip=I.in_dll(f,'event_skipping');saved=(pad.press,shown.value,skip.value)
    stats=bind(f,'jp_heap_statistics',None,P,P)
    def heap():
        a=I();b=I();stats(C.byref(a),C.byref(b));return a.value,b.value
    before=heap();live=bind(f,'jp_textures_live_surfaces',U);surfaces=live();frames=0;capture=None
    gpu=C.CDLL(manifest['GPU_DLL']);phase=bind(f,'jp_test_choice_parent_phase',I)
    check(bind(f,'jp_thread_bind_heap',I,P,P)(C.cast(f.jp_heap_allocate,P),C.cast(f.jp_heap_release,P))==0,'choice parent binds game heap');bind(f,'thread_init',None)()
    def pump(button=0,capture_frame=False):
        nonlocal frames,capture
        pad.press=button;bind(f,'thread_yield',None)();frames+=1;assert frames<150
        bind(f,'bitmap_flush_queue',None)();check(bind(f,'jp_memory_status',I)()==0,'parent and child upload queue healthy')
        check(bind(present,'kmRender',U)()==0,'parent choice frame submitted')
        deadline=time.perf_counter()+10
        while True:
            rc=bind(present,'jp_present_poll',I)()
            if rc==0:break
            assert rc==12 and time.perf_counter()<deadline
            time.sleep(.001)
        if capture_frame:
            info=Info();check(bind(present,'jp_present_snapshot',I,P)(C.byref(info))==0 and info.ready,'parent choice capture ready')
            failure=Failure();pixels=C.create_string_buffer(640*480*4)
            check(bind(gpu,'jp_window_copy_job',I,P,C.c_uint64,P)(window,info.job,C.byref(failure))==0,'parent choice frame copied')
            check(bind(gpu,'jp_window_readback',I,P,P,C.c_size_t,P)(window,pixels,len(pixels),C.byref(failure))==0,'parent choice framebuffer captured')
            capture=hashlib.sha256(pixels.raw).hexdigest();png(d/'event-parent-choice.png',640,480,pixels.raw)
        check(bind(present,'kmFlipFrameBuffer',U)()==0,'parent choice frame presented');bind(present,'kmResetPointer',None)()
    try:
        shown.value=1;skip.value=0
        check(bind(f,'jp_test_choice_parent_start',I)()==1,'native event-message parent starts')
        while phase()!=2:pump()
        for i in range(21):pump()
        check(live()==surfaces+2,'parent message and choice have distinct live textures')
        pump(32,True);pump(4)
        while phase()!=4:pump()
        check(bind(f,'jp_test_choice_parent_result',I)()==2,'original event_message_choose returns second selection to parent')
        check(heap()==before and live()==surfaces,'parent completion reclaims both windows and child thread')
    finally:
        check(bind(f,'jp_scheduler_shutdown',I)()==0,'choice parent scheduler shutdown succeeds')
        pad.press,shown.value,skip.value=saved
    (d/'choice_parent.json').write_text(json.dumps(dict(selected=2,frames=frames,capture_sha256=capture,original_event_message_choose=True,physical_controller_test=False,full_cutscene=False),indent=2)+'\n')
