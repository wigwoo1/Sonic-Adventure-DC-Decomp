"""Read original bitmap drawing output from the initialized game's GPU."""
import ctypes as C
import hashlib,json,time
from native_texture_test_support import List
from verify_native_bitmap_upload import Bitmap
from native_gpu_test_support import Failure
from native_present_test_support import Info
from verify_native_audio import bind
from verify_native_gpu import png

def verify_in_game(manifest,f,present,window,output,check):
    I=C.c_int32;U=C.c_uint32;P=C.c_void_p
    gpu=C.CDLL(manifest['GPU_DLL']);shown=C.c_int8.in_dll(f,'messages_shown');saved=shown.value
    bitmap=Bitmap();bitmap.x=192;bitmap.y=176;bitmap.width=256;bitmap.height=128
    bitmap.texture_width=256;bitmap.texture_height=256
    draw=bind(f,'bitmap_draw',None,P);observations=[];loaded=False
    check(C.sizeof(Bitmap)==80 and Bitmap.texlist.offset==48,'original bitmap native structure layout')
    try:
        bind(f,'njFogDisable',None)();bind(f,'njSetBackColor',None,U,U,U)(0xff000000,0xff000000,0xff000000)
        for name,mode,visible,alpha,textured in [('hidden',1,0,255,False),('plain',0,0,255,False),('half',1,1,128,False),('texture',1,1,0,True)]:
            bitmap.mode=mode;shown.value=visible;bitmap.back_color=(alpha<<24)|0xff0000
            bitmap.text_color=0
            if textured:
                check(bind(f,'jp_regular_load',I,I)(0)==0,'bitmap test loads actual regular textures');loaded=True
                bitmap.texlist=List.in_dll(f,'al_barria_texlist');bitmap.text_color=0xffffffff
            draw(C.byref(bitmap))
            check(bind(f,'jp_queue_status',I)()==0,'bitmap draw emits valid packets '+name)
            check(bind(present,'kmRender',U)()==0,'bitmap GPU submission '+name)
            deadline=time.perf_counter()+10
            while True:
                rc=bind(present,'jp_present_poll',I)()
                if rc==0:break
                assert rc==12 and time.perf_counter()<deadline
                time.sleep(.001)
            info=Info();check(bind(present,'jp_present_snapshot',I,P)(C.byref(info))==0 and info.ready,'bitmap completed GPU job '+name)
            failure=Failure();pixels=C.create_string_buffer(640*480*4)
            check(bind(gpu,'jp_window_copy_job',I,P,C.c_uint64,P)(window,info.job,C.byref(failure))==0,'bitmap job copied '+name)
            check(bind(gpu,'jp_window_readback',I,P,P,C.c_size_t,P)(window,pixels,len(pixels),C.byref(failure))==0,'bitmap pixels captured '+name)
            raw=pixels.raw;png(output/('bitmap-'+name+'.png'),640,480,raw)
            if not textured:
                error=0
                for y in range(480):
                    red=alpha if name!='hidden' and 172<=y<308 else 0
                    for x in range(640):
                        offset=(y*640+x)*4
                        error=max(error,abs(raw[offset]-red),raw[offset+1],raw[offset+2])
                check(error<=1,'bitmap band RGB matches all pixels '+name)
                observations.append(dict(case=name,maximum_rgb_error=error))
            else:
                colors=len({raw[i:i+3] for i in range(0,len(raw),4)})
                check(colors>8,'bitmap original texture path produces nonuniform pixels')
                check(all(raw[(y*640+x)*4:(y*640+x)*4+3]==bytes(3) for y in range(480) for x in range(640) if x<192 or x>=448 or y<176 or y>=432),'bitmap texture stays inside original rectangle')
                observations.append(dict(case=name,distinct_rgb_colors=colors,pixel_sha256=hashlib.sha256(raw).hexdigest()))
            check(bind(present,'kmFlipFrameBuffer',U)()==0,'bitmap frame presented '+name)
            bind(present,'kmResetPointer',None)()
    finally:
        if loaded:check(bind(f,'jp_regular_release',I)()==0,'bitmap fixture textures released')
        shown.value=saved;bind(f,'njFogEnable',None)();bind(f,'njSetBackColor',None,U,U,U)(0,0,0)
    (output/'bitmap_draw.json').write_text(json.dumps(dict(observations=observations,scene='isolated bitmap fixtures in initialized game, not gameplay',retail_pixels_published=False),indent=2)+'\n')
