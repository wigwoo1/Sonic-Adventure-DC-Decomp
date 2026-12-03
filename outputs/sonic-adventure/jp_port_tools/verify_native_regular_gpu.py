"""Render the real regular barrier texture, including release after submission."""
import ctypes as C
import hashlib,json,time
from native_texture_test_support import List
from verify_native_sprites import Sprite,Frame,Point
from native_gpu_test_support import Failure
from native_present_test_support import Info
from verify_native_audio import bind
from verify_native_gpu import png

def verify_in_game(manifest,f,present,window,output,check):
    I=C.c_int32;U=C.c_uint32;P=C.c_void_p;S=C.c_size_t
    gpu=C.CDLL(manifest['GPU_DLL']);load=bind(f,'jp_regular_load',I,I);release=bind(f,'jp_regular_release',I)
    render=bind(present,'kmRender',U);poll=bind(present,'jp_present_poll',I)
    flip=bind(present,'kmFlipFrameBuffer',U);reset=bind(present,'kmResetPointer',None)
    snapshots=[]
    for retire in (False,True):
        check(load(0)==0,'regular textures loaded for GPU draw')
        listing=List.in_dll(f,'al_barria_texlist')
        animation=Frame(256,256,128,128,0,0,255,255,0,0)
        sprite=Sprite(Point(320,240,0),1,1,0,C.addressof(listing),C.addressof(animation))
        bind(f,'njSetBackColor',None,U,U,U)(0,0,0)
        check(bind(f,'jp_queue_reserve',I,U,U)(0,8)==0,'reserve original textured sprite batch')
        bind(f,'njDrawSprite2D',None,P,I,C.c_float,U)(C.byref(sprite),0,-1.01,0)
        check(bind(f,'jp_queue_status',I)()==0,'original sprite emits native texture packets')
        check(render()==0,'textured sprite submitted to actual GPU')
        if retire:check(release()==0,'regular manager releases immediately after GPU submission')
        deadline=time.perf_counter()+10
        while True:
            rc=poll()
            if rc==0:break
            check(rc==12 and time.perf_counter()<deadline,'GPU texture draw completes within deadline')
            time.sleep(.001)
        state=Info();check(bind(present,'jp_present_snapshot',I,P)(C.byref(state))==0 and state.ready,'GPU result ready')
        failure=Failure();pixels=C.create_string_buffer(640*480*4)
        check(bind(gpu,'jp_window_copy_job',I,P,C.c_uint64,P)(window,state.job,C.byref(failure))==0,'completed textured job copied before flip')
        check(bind(gpu,'jp_window_readback',I,P,P,S,P)(window,pixels,len(pixels),C.byref(failure))==0,'actual textured framebuffer captured')
        snapshots.append(pixels.raw)
        check(flip()==0,'textured GPU job presented');reset()
        if not retire:check(release()==0,'comparison draw releases textures after completion')
    check(snapshots[0]==snapshots[1],'release after GPU submission preserves every rendered pixel')
    colors=len(set(snapshots[1][i:i+4] for i in range(0,len(snapshots[1]),4)))
    check(colors>8,'real regular texture produces nonuniform framebuffer pixels')
    png(output/'regular-barrier-gpu.png',640,480,snapshots[1])
    (output/'regular_gpu.json').write_text(json.dumps(dict(pixel_sha256=hashlib.sha256(snapshots[1]).hexdigest(),
        distinct_colors=colors,release_after_submission_pixel_exact=True,scene='single real barrier texture test; not gameplay'),indent=2)+'\n')
