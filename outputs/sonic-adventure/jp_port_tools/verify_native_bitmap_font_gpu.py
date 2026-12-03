"""Verify original printed glyphs through the real bitmap queue and GPU."""
import ctypes as C,json,hashlib,time
from verify_native_bitmap_upload import Bitmap
from native_texture_test_support import Record
from native_gpu_test_support import Failure
from native_present_test_support import Info
from verify_native_audio import bind
from verify_native_gpu import png
P=C.c_void_p;I=C.c_int32;U=C.c_uint32

def verify_in_game(manifest,f,present,window,d,check):
    gpu=C.CDLL(manifest['GPU_DLL']);bitmap=Bitmap();pixels=(C.c_uint16*(512*64))()
    bitmap.x=64;bitmap.y=200;bitmap.width=500;bitmap.height=52
    bitmap.texture_width=512;bitmap.texture_height=64;bitmap.pixels=C.addressof(pixels)
    bitmap.ink=0xffff;bitmap.letter_spacing=2;bitmap.line_spacing=4;bitmap.text_color=0xffffffff;bitmap.index=60000
    clear=bind(f,'bitmap_clear',None,P);print_text=bind(f,'bitmap_print',None,P,C.c_char_p)
    live=bind(f,'jp_textures_live_surfaces',U);before=live();observations=[]
    check(I.in_dll(f,'texture_queue_count').value==0,'glyph fixture begins with empty upload queue')
    try:
        bind(f,'njFogDisable',None)();bind(f,'njSetBackColor',None,U,U,U)(0xff000000,0xff000000,0xff000000)
        for name,text in [('first',b'SONIC ADVENTURE\nNative dialogue: '+bytes.fromhex('82a082a282a4')),('updated',b'Updated text\n'+bytes.fromhex('889f')+b' 123')]:
            clear(C.byref(bitmap));print_text(C.byref(bitmap),text)
            ink=sum(x!=0 for x in pixels);check(ink>100,'original font produced visible glyphs '+name)
            bind(f,'bitmap_queue_add',None,P)(C.byref(bitmap));bind(f,'bitmap_flush_queue',None)()
            check(I.in_dll(f,'texture_queue_count').value==0 and bind(f,'jp_memory_status',I)()==0,'original bitmap queue uploads glyphs '+name)
            check(live()==before+1,'glyph reupload owns exactly one surface '+name)
            ptr=bind(f,'jp_renderer_texture_lookup',P,P,U)(C.byref(bitmap.texlist),0);check(bool(ptr),'glyph texture handle resolves')
            record=Record.from_address(ptr);word=bind(f,'jp_texture_surface_word',U,P)(C.byref(record.texinfo.texsurface))
            data=bind(f,'jp_texture_surface_data',P,U)(word)
            check(C.string_at(data,C.sizeof(pixels))==bytes(pixels),'uploaded glyph surface equals original bitmap bytes')
            bind(f,'bitmap_draw',None,P)(C.byref(bitmap))
            check(bind(present,'kmRender',U)()==0,'glyph GPU frame submitted')
            deadline=time.perf_counter()+10
            while True:
                rc=bind(present,'jp_present_poll',I)()
                if rc==0:break
                assert rc==12 and time.perf_counter()<deadline
                time.sleep(.001)
            info=Info();check(bind(present,'jp_present_snapshot',I,P)(C.byref(info))==0 and info.ready,'glyph GPU job ready')
            failure=Failure();readback=C.create_string_buffer(640*480*4)
            check(bind(gpu,'jp_window_copy_job',I,P,C.c_uint64,P)(window,info.job,C.byref(failure))==0,'glyph frame copied before flip')
            check(bind(gpu,'jp_window_readback',I,P,P,C.c_size_t,P)(window,readback,len(readback),C.byref(failure))==0,'glyph frame captured')
            raw=readback.raw;png(d/('dialogue-glyphs-'+name+'.png'),640,480,raw)
            mismatch=0;lit=0
            for y in range(480):
                for x in range(640):
                    expected=(64<=x<576 and 200<=y<264 and pixels[(y-200)*512+x-64]!=0)
                    offset=(y*640+x)*4;actual=any(raw[offset:offset+3]);lit+=actual;mismatch+=actual!=expected
            observations.append(dict(case=name,ink_pixels=ink,lit_pixels=lit,mask_mismatches=mismatch,pixel_sha256=hashlib.sha256(raw).hexdigest()))
            (d/'bitmap_font_gpu.json').write_text(json.dumps(dict(observations=observations,full_dialogue_playback=False),indent=2)+'\n')
            check(mismatch==0,'all framebuffer glyph locations match original bitmap '+name)
            check(bind(present,'kmFlipFrameBuffer',U)()==0,'glyph frame presented');bind(present,'kmResetPointer',None)()
    finally:
        bind(f,'bitmap_clear_queue',None)()
        if bitmap.texlist.textures:check(bind(f,'njReleaseTexture',I,P)(C.byref(bitmap.texlist))==1,'glyph texture released')
        bind(f,'njFogEnable',None)();bind(f,'njSetBackColor',None,U,U,U)(0,0,0)
    check(live()==before,'glyph fixture restores surface count')
