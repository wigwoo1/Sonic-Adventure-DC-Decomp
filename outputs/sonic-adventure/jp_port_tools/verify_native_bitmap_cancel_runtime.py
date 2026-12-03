"""Check selective cancellation, duplicates, surviving uploads and repeat release."""
import ctypes as C,json
from verify_native_audio import bind
from verify_native_bitmap_upload import Bitmap
from native_texture_test_support import Record
P=C.c_void_p;I=C.c_int32;U=C.c_uint32

def verify_in_game(f,d,check):
    queued=I.in_dll(f,'texture_queue_count');live=bind(f,'jp_textures_live_surfaces',U);before=live()
    check(queued.value==0,'cancel fixture starts with empty queue')
    bitmaps=[Bitmap() for _ in range(3)];pixels=[(C.c_uint16*64)(*([v]*64)) for v in (0xffff,0xfc00,0x83e0)]
    for i,b in enumerate(bitmaps):
        b.width=b.height=b.texture_width=b.texture_height=8;b.pixels=C.addressof(pixels[i]);b.index=61000+i
    queue=bind(f,'bitmap_queue_add',None,P);release=bind(f,'bitmap_release',None,P)
    for i in (0,1,0,2):queue(C.byref(bitmaps[i]))
    check(queued.value==4,'duplicate cancellation fixture queued')
    release(C.byref(bitmaps[0]));check(queued.value==2 and not bitmaps[0].pixels,'release removes all matching pending pointers')
    release(C.byref(bitmaps[0]));check(queued.value==2,'repeated release preserves unrelated pending pointers')
    bind(f,'bitmap_flush_queue',None)()
    check(queued.value==0 and bind(f,'jp_memory_status',I)()==0 and live()==before+2,'surviving uploads complete without cancelled bitmap')
    for i in (1,2):
        ptr=bind(f,'jp_renderer_texture_lookup',P,P,U)(C.byref(bitmaps[i].texlist),0);check(bool(ptr),'surviving texture resolves')
        record=Record.from_address(ptr);word=bind(f,'jp_texture_surface_word',U,P)(C.byref(record.texinfo.texsurface));data=bind(f,'jp_texture_surface_data',P,U)(word)
        check(C.string_at(data,128)==bytes(pixels[i]) and record.globalIndex==61000+i,'surviving upload retains its own pixels and identity')
        release(C.byref(bitmaps[i]))
    check(live()==before,'cancellation fixture returns all surfaces')
    (d/'bitmap_cancel.json').write_text(json.dumps(dict(duplicate_entries_removed=2,other_uploads_preserved=2,repeat_release_safe=True,surface_count_restored=True),indent=2)+'\n')
