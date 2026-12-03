"""Exercise original choice child threads with explicit shared-pad test inputs."""
import ctypes as C,json,time
from verify_native_audio import bind
from verify_native_input_backend import Peripheral
P=C.c_void_p;I=C.c_int32;U=C.c_uint32

def verify_in_game(f,present,d,check):
    pad=Peripheral.from_address((P*4).in_dll(f,'per_info')[0]);saved=pad.press
    stats=bind(f,'jp_heap_statistics',None,P,P)
    def heap():
        a=I();b=I();stats(C.byref(a),C.byref(b));return a.value,b.value
    before=heap();live=bind(f,'jp_textures_live_surfaces',U);surfaces=live();observations=[]
    check(bind(f,'jp_thread_bind_heap',I,P,P)(C.cast(f.jp_heap_allocate,P),C.cast(f.jp_heap_release,P))==0,'choice threads bind actual game heap');bind(f,'thread_init',None)()
    def pump(button):
        pad.press=button;bind(f,'thread_yield',None)();bind(f,'bitmap_flush_queue',None)()
        check(bind(f,'jp_memory_status',I)()==0,'choice bitmap upload healthy')
        check(bind(present,'kmRender',U)()==0,'choice frame submitted')
        deadline=time.perf_counter()+10
        while True:
            rc=bind(present,'jp_present_poll',I)()
            if rc==0:break
            assert rc==12 and time.perf_counter()<deadline
            time.sleep(.001)
        check(bind(present,'kmFlipFrameBuffer',U)()==0,'choice frame presented');bind(present,'kmResetPointer',None)()
    choose=bind(f,'bitmap_choose',P,C.c_char_p);status=bind(f,'thread_get_status',I,P)
    try:
        for directions,confirm,expected in [([32],4,2),([32]*5,1,3),([16]*3,4,1)]:
            pad.press=0;child=choose(b'First choice\nSecond choice\nThird choice')
            check(bool(child) and status(child)==0,'original choice child starts pending')
            for i in range(20):pump(0)
            for button in directions:pump(button)
            check(status(child)==0,'navigation does not confirm choice')
            pump(confirm)
            for i in range(24):
                if status(child):break
                pump(0)
            check(status(child)==expected,'original choice returns clamped one-based selection')
            pump(0);check(status(child)==expected,'chosen child preserves result until owner destroys it')
            bind(f,'thread_destroy',None,P)(child)
            check(heap()==before and live()==surfaces,'choice destructor releases bitmap pixels texture and thread')
            observations.append(dict(button_presses=directions,confirm=confirm,selected=expected))
    finally:
        check(bind(f,'jp_scheduler_shutdown',I)()==0,'choice scheduler releases root children and borrowed fiber');pad.press=saved
    (d/'event_choices.json').write_text(json.dumps(dict(observations=observations,original_choice_threads=True,controller_source='fixture writes shared per_info press; not physical controller testing',event_message_choose_parent_tested=False),indent=2)+'\n')
