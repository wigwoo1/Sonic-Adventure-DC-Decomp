"""Verify original hold/step completion against independent alpha arithmetic."""
import ctypes as C
import json
from verify_native_audio import bind

def verify_in_game(logos,frames,present,output,check):
    start=bind(logos,'fade_out_start',None);step=bind(logos,'fade_out_step',C.c_int16)
    set_cover=bind(logos,'fade_set_cover',None,C.c_void_p)
    get_cover=bind(logos,'fade_get_cover',None,C.c_void_p)
    wait=bind(present,'frame_wait',None)
    saved=C.c_uint32();get_cover(C.byref(saved));cases=[]
    try:
        for alpha in (0,127,249,255):
            color=C.c_uint32((alpha<<24)|0x123456);set_cover(C.byref(color))
            start();wait()
            expected=3+max(0,(249-alpha+5)//6)
            results=[]
            for index in range(expected):
                result=step();results.append(result);wait()
                check(result==(-1 if index==expected-1 else 0),'original fade-out completion timing alpha '+str(alpha)+' step '+str(index))
            get_cover(C.byref(color))
            check(color.value==0xff000000,'fade-out completes with shared opaque black cover')
            check(bind(frames,'jp_queue_status',C.c_int)()==0 and bind(frames,'jp_render_state_status',C.c_int)()==0,
                  'fade-out draws preserve healthy native renderer')
            cases.append({'initial_alpha':alpha,'steps':results,'final_cover':color.value})
    finally:set_cover(C.byref(saved))
    (output/'fade_out.json').write_text(json.dumps({'cases':cases,'pixel_output_verified':False,'active_stream_teardown_verified':False},indent=2)+'\n')
