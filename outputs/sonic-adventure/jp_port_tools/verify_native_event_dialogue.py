"""Qualify native window alignment and original event-message lifecycle."""
import ctypes as C,json,time,hashlib
from verify_native_audio import bind
from verify_native_bitmap_upload import Bitmap
from native_present_test_support import Info
from native_gpu_test_support import Failure
from verify_native_gpu import png
P=C.c_void_p;I=C.c_int32;U=C.c_uint32

def verify_in_game(manifest,f,present,window,d,check):
    init=bind(f,'bitmap_init',P,P,I,I,I,I,I,P)
    for offset in range(32):
        arena=C.create_string_buffer(b'\xa5'*(128+96),128+96);addr=C.addressof(arena)+32+offset;aligned=(addr+31)&~31
        bitmap=Bitmap();init(C.byref(bitmap),0,0,8,8,60001,addr)
        check(bitmap.pixels==aligned and C.string_at(aligned,128)==bytes(128),'native bitmap alignment and clear '+str(offset))
        start=aligned-C.addressof(arena);check(arena.raw[:start]==b'\xa5'*start and arena.raw[start+128:]==b'\xa5'*(len(arena)-start-128),'bitmap alignment preserves guards')
    gpu=C.CDLL(manifest['GPU_DLL']);skip=I.in_dll(f,'event_skipping');shown=C.c_int8.in_dll(f,'messages_shown');saved=(skip.value,shown.value)
    stats=bind(f,'jp_heap_statistics',None,P,P)
    def heap():
        a=I();b=I();stats(C.byref(a),C.byref(b));return a.value,b.value
    before=heap();live=bind(f,'jp_textures_live_surfaces',U);surfaces=live();observations=[]
    check(bind(f,'jp_thread_bind_heap',I,P,P)(C.cast(f.jp_heap_allocate,P),C.cast(f.jp_heap_release,P))==0,'event dialogue binds game heap');bind(f,'thread_init',None)()
    try:
        shown.value=1;bind(f,'njFogDisable',None)();bind(f,'njSetBackColor',None,U,U,U)(0xff203040,0xff203040,0xff203040)
        for skipping,expected in [(0,74),(1,2)]:
            skip.value=skipping;captures={};frames=0
            check(bind(f,'jp_test_event_dialogue_start',I)()==1,'original dialogue fixture thread starts')
            while True:
                bind(f,'thread_yield',None)();phase=bind(f,'jp_test_event_dialogue_phase',I)()
                if phase==6:break
                frames+=1;assert frames<=80
                bind(f,'bitmap_flush_queue',None)();check(bind(f,'jp_memory_status',I)()==0,'event dialogue upload queue healthy')
                check(bind(present,'kmRender',U)()==0,'event dialogue frame submitted')
                deadline=time.perf_counter()+10
                while True:
                    rc=bind(present,'jp_present_poll',I)()
                    if rc==0:break
                    assert rc==12 and time.perf_counter()<deadline
                    time.sleep(.001)
                if not skipping and phase in (2,3) and phase not in captures:
                    info=Info();check(bind(present,'jp_present_snapshot',I,P)(C.byref(info))==0 and info.ready,'dialogue capture job ready')
                    failure=Failure();pixels=C.create_string_buffer(640*480*4)
                    check(bind(gpu,'jp_window_copy_job',I,P,C.c_uint64,P)(window,info.job,C.byref(failure))==0,'dialogue frame copied')
                    check(bind(gpu,'jp_window_readback',I,P,P,C.c_size_t,P)(window,pixels,len(pixels),C.byref(failure))==0,'dialogue pixels captured')
                    captures[phase]=hashlib.sha256(pixels.raw).hexdigest();png(d/('event-dialogue-'+str(phase)+'.png'),640,480,pixels.raw)
                check(bind(present,'kmFlipFrameBuffer',U)()==0,'event dialogue frame presented');bind(present,'kmResetPointer',None)()
            check(frames==expected,'original dialogue lifecycle yield count')
            check(bind(f,'jp_test_event_dialogue_released',I)()==1,'original message close releases window and texture')
            check(heap()==before and live()==surfaces,'event dialogue returns heap and surfaces')
            if not skipping:check(len(captures)==2 and captures[2]!=captures[3],'message replacement changes actual rendered frame')
            observations.append(dict(skipping=skipping,yields=frames,capture_sha256=captures))
    finally:
        bind(f,'thread_destroy_all',None)();check(bind(f,'jp_scheduler_shutdown',I)()==0,'dialogue releases borrowed fiber root')
        skip.value,shown.value=saved;bind(f,'njFogEnable',None)();bind(f,'njSetBackColor',None,U,U,U)(0,0,0)
    (d/'event_dialogue.json').write_text(json.dumps(dict(observations=observations,alignment_offsets_tested=32,original_message_calls=True,full_cutscene=False),indent=2)+'\n')
