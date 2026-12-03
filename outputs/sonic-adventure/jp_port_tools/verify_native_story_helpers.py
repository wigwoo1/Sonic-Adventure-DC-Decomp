"""Verify original helpers against the initialized game's real story record."""
import ctypes as C
from verify_native_audio import bind
def verify_in_game(f,check):
    ptr=C.c_void_p.in_dll(f,'player_record');delay=C.c_int32.in_dll(f,'story_event_delay')
    saved_pointer=ptr.value
    if not ptr.value:ptr.value=C.addressof((C.c_byte*12).in_dll(f,'story_records'))
    check(bool(ptr.value),'story helper fixture selects real shared story record')
    address=ptr.value;before=C.string_at(address,12);saved_delay=delay.value
    set_time=bind(f,'story_set_time',None,C.c_int8);get_time=bind(f,'story_get_time',C.c_int)
    advance=bind(f,'story_next_seq',None)
    try:
        for value in (0,1,2):
            set_time(value);check(get_time()==value and C.c_int8.from_address(address).value==value,'story time writes shared record')
        seq=C.c_int16.from_address(address+2)
        for initial,hold,expected in ((-1,0,-1),(0,0,1),(12,1,12),(12,-1,12),(12,0,13)):
            seq.value=initial;delay.value=hold;advance()
            check(seq.value==expected,'story sequence respects delay and inactive sentinel')
        if hasattr(f,'story_wait_at'):
            wait=bind(f,'story_wait_at',C.c_int,C.c_int,C.c_int)
            stage=C.c_int16.in_dll(f,'stage_current').value
            act=C.c_int16.in_dll(f,'act_current').value
            pending=C.c_uint16.from_address(address+10);pending.value=0xabcd
            unchanged=C.string_at(address,12)
            check(wait(stage,act)==1 and C.string_at(address,12)==unchanged,
                  'matching shared stage returns ready without changing story record')
            target=(stage+1)&255
            check(wait(target,act)==0 and pending.value==((target<<8)|act),
                  'unmatched stage stores actual packed wait target')
            check(C.string_at(address,10)==unchanged[:10],
                  'stage wait preserves every unrelated story record field')
            check(wait(stage,act)==1 and pending.value==((target<<8)|act),
                  'matching stage preserves prior wait target as original code does')
        ptr.value=None;set_time(2);check(get_time()==0,'missing story record defaults to daytime without write')
    finally:
        C.memmove(address,before,12);delay.value=saved_delay;ptr.value=saved_pointer
    check(C.string_at(address,12)==before,'story helper fixture restores full original record')
