"""Qualify regular texture payload ownership in a retained native frame."""
import ctypes as C
import hashlib,json
from native_texture_test_support import List,Name,Record
from verify_native_audio import bind

def verify_in_game(f,output,check):
    I=C.c_int32;U=C.c_uint32;Q=C.c_uint64;S=C.c_size_t;P=C.c_void_p
    load=bind(f,'jp_regular_load',I,I);release=bind(f,'jp_regular_release',I)
    live=bind(f,'jp_textures_live_surfaces',U)
    pinned=bind(f,'jp_frames_pinned_bytes',S);orphaned=bind(f,'jp_frames_orphaned_bytes',S)
    check(pinned()==0 and orphaned()==0,'regular frame test begins without retained texture payloads')
    baseline=live();check(load(0)==0,'load original regular set for retention test')
    listing=List.in_dll(f,'al_barria_texlist');name=listing.textures[0]
    address=bind(f,'jp_memory_owner_bound',P,P)(C.byref(name,Name.texaddr.offset))
    check(bool(address),'actual regular barrier has native record')
    record=Record.from_address(address);word=record.texparambuffer&0x1fffff
    size=bind(f,'jp_texture_surface_bytes',S,U)(word)
    pixels=bind(f,'jp_texture_surface_data',P,U)(word)
    check(bool(pixels) and size>0,'actual encoded regular texture payload available')
    expected=C.string_at(pixels,size)
    check(bind(f,'jp_frames_prepare_texture',I,U)(word)==0 and pinned()==size,'recording retains exact regular texture payload')
    frame=Q()
    check(bind(f,'jp_frames_submit',I,P)(C.byref(frame))==0,'native frame snapshot owns prepared texture')
    check(release()==0 and live()==baseline and orphaned()==size,'regular release defers payload freeing while frame owns it')
    length=S();view=bind(f,'jp_frame_surface',P,Q,U,P)(frame.value,word,C.byref(length))
    check(view and length.value==size and C.string_at(view,length.value)==expected,'retained frame preserves every byte after manager release')
    check(bind(f,'jp_frame_release',I,Q)(frame.value)==0 and pinned()==0 and orphaned()==0,'last frame release frees deferred payload')
    check(load(0)==0 and release()==0 and live()==baseline,'regular manager reloads normally after retained frame retirement')
    (output/'regular_frame_retention.json').write_text(json.dumps(dict(bytes=size,payload_sha256=hashlib.sha256(expected).hexdigest(),
        final_pinned_bytes=pinned(),final_orphaned_bytes=orphaned(),gpu_draw_executed=False),indent=2)+'\n')
