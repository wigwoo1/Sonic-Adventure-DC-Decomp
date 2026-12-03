"""Verify original dialogue fade timing and actual GPU band output on native fibers."""
import ctypes as C,json,time
from verify_native_audio import bind
from native_gpu_test_support import Failure
from native_present_test_support import Info
from verify_native_gpu import png
P=C.c_void_p;I=C.c_int32;U=C.c_uint32

def verify_in_game(manifest,f,present,window,d,check):
    stats=bind(f,'jp_heap_statistics',None,P,P)
    def heap():
        total=I();largest=I();stats(C.byref(total),C.byref(largest));return total.value,largest.value
    before=heap();gpu=C.CDLL(manifest['GPU_DLL']);observations=[]
    check(bind(f,'jp_thread_bind_heap',I,P,P)(C.cast(f.jp_heap_allocate,P),C.cast(f.jp_heap_release,P))==0,'dialogue fades bind actual game heap')
    bind(f,'thread_init',None)();step=bind(f,'thread_yield',None)
    start=bind(f,'jp_test_bitmap_fade_start',I,I,I,I);state=bind(f,'jp_test_bitmap_fade_state',I)
    cases=[
        ('window_in',0,80,90,[(12*i,0) for i in range(1,11)]+[(128,24*i) for i in range(1,11)],(128,255)),
        ('window_out',1,128,255,[(128,255-24*i) for i in range(1,11)]+[(128-12*i,0) for i in range(1,11)]+[(0,0)]*2,(0,0)),
        ('text_in',2,64,0,[(64,min(255,32*i)) for i in range(1,9)],(64,255)),
        ('text_out',3,64,255,[(64,max(0,255-32*i)) for i in range(1,9)]+[(64,0)]*2,(64,0)),
        ('wait',4,96,45,[(96,45)]*3,(96,45)),
        ('clamped_out',1,3,2,[(3,0)]*10+[(0,0)]*12,(0,0))]
    try:
        bind(f,'njFogDisable',None)();bind(f,'njSetBackColor',None,U,U,U)(0xff000000,0xff000000,0xff000000)
        for name,kind,back,text,expected,final in cases:
            check(start(kind,back,text)==1,'dialogue fade native thread allocated '+name)
            sequence=[]
            for index,(ba,ta) in enumerate(expected):
                step();value=state();sequence.append([value>>16,(value>>8)&255,value&255])
                check(sequence[-1]==[1,ba,ta],'original fade alpha and yield step '+name+' '+str(index))
                check(bind(present,'kmRender',U)()==0,'dialogue fade frame submitted')
                deadline=time.perf_counter()+10
                while True:
                    rc=bind(present,'jp_present_poll',I)()
                    if rc==0:break
                    assert rc==12 and time.perf_counter()<deadline
                    time.sleep(.001)
                info=Info();check(bind(present,'jp_present_snapshot',I,P)(C.byref(info))==0 and info.ready,'dialogue fade GPU job ready')
                failure=Failure();pixels=C.create_string_buffer(640*480*4)
                check(bind(gpu,'jp_window_copy_job',I,P,C.c_uint64,P)(window,info.job,C.byref(failure))==0,'dialogue fade copied before flip')
                check(bind(gpu,'jp_window_readback',I,P,P,C.c_size_t,P)(window,pixels,len(pixels),C.byref(failure))==0,'dialogue fade GPU readback')
                raw=pixels.raw;inside=(240*640+320)*4
                check(abs(raw[inside]-ba)<=1 and raw[inside+1:inside+3]==bytes(2) and raw[:3]==bytes(3),'dialogue fade GPU band matches current alpha')
                if name=='window_in' and index==9:png(d/'dialogue-window-fade.png',640,480,raw)
                check(bind(present,'kmFlipFrameBuffer',U)()==0,'dialogue fade presented');bind(present,'kmResetPointer',None)()
            step();check(state()==((2<<16)|(final[0]<<8)|final[1]),'original fade completes with expected final colors '+name)
            check(heap()==before,'dialogue fade thread returns all game heap allocations '+name)
            observations.append(dict(case=name,yields=len(expected),alpha_sequence=sequence,final_colors=final))
    finally:
        bind(f,'thread_destroy_all',None)();check(bind(f,'jp_scheduler_shutdown',I)()==0,'dialogue fade releases borrowed fiber root')
        bind(f,'njFogEnable',None)();bind(f,'njSetBackColor',None,U,U,U)(0,0,0)
    (d/'bitmap_fade.json').write_text(json.dumps(dict(observations=observations,GPU_band_sample_checked_every_yield=True,text_alpha_state_verified=True,textured_glyph_pixels_verified=False,full_dialogue_playback=False),indent=2)+'\n')
