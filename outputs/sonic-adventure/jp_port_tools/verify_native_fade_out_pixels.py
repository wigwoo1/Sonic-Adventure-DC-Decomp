"""Read actual fade-out GPU output before flip; compare alpha blending."""
import ctypes as C
import json,time
from native_packet_test_support import bind
from native_gpu_test_support import Failure
from native_present_test_support import Info
from verify_native_gpu import png

def verify_in_game(b,f,logos,present,window,output,check):
    U=C.c_uint32;I=C.c_int;P=C.c_void_p
    gpu=C.CDLL(b['GPU_DLL']);saved=U()
    get=bind(logos,'fade_get_cover',None,P);set_cover=bind(logos,'fade_set_cover',None,P)
    get(C.byref(saved));observations=[]
    try:
        bind(f,'njFogDisable',None)()
        bind(f,'njSetBackColor',None,U,U,U)(0xff5078a0,0xff5078a0,0xff5078a0)
        for alpha in (0,127,255):
            color=U(alpha<<24);set_cover(C.byref(color))
            bind(logos,'fade_out_start',None)()
            check(bind(present,'kmRender',U)()==0,'fade-out GPU submission')
            deadline=time.perf_counter()+5
            while True:
                rc=bind(present,'jp_present_poll',I)()
                if rc==0:break
                assert rc==12 and time.perf_counter()<deadline
                time.sleep(.001)
            info=Info();check(bind(present,'jp_present_snapshot',I,P)(C.byref(info))==0 and info.ready,'fade-out completed GPU job')
            failure=Failure();pixels=C.create_string_buffer(640*480*4)
            check(bind(gpu,'jp_window_copy_job',I,P,C.c_uint64,P)(window,info.job,C.byref(failure))==0,'fade-out job copied before flip')
            check(bind(gpu,'jp_window_readback',I,P,P,C.c_size_t,P)(window,pixels,len(pixels),C.byref(failure))==0,'fade-out GPU pixels read')
            a=alpha/255
            expected=[round(c*(1-a)) for c in (80,120,160)]+[round((a*a+1-a)*255)]
            error=max(abs(v-expected[i%4]) for i,v in enumerate(pixels.raw))
            observations.append({'alpha':alpha,'expected_rgba':expected,'maximum_channel_error':error})
            png(output/f'fade-out-{alpha}.png',640,480,pixels.raw)
            check(error<=1,'fade-out blend matches all 307200 pixels alpha '+str(alpha))
            check(bind(present,'kmFlipFrameBuffer',U)()==0,'fade-out frame presented')
            bind(present,'kmResetPointer',None)()
    finally:
        bind(logos,'fade_stop',None)()
        set_cover(C.byref(saved))
        bind(f,'njFogEnable',None)()
        bind(f,'njSetBackColor',None,U,U,U)(0,0,0)
    (output/'fade_out_pixels.json').write_text(json.dumps({'observations':observations,'pixels_per_case':307200,'fog_disabled_for_blend_isolation':True},indent=2)+'\n')
