"""Qualify original numeric texture selection against loaded regular textures."""
import ctypes as C,json
from native_texture_test_support import List,Record
from verify_native_audio import bind
P=C.c_void_p;U=C.c_uint32;I=C.c_int32
def verify_in_game(f,d,check):
    load=bind(f,'jp_regular_load',I,I);release=bind(f,'jp_regular_release',I)
    check(load(0)==0,'texture selector loads original regular texture set')
    listing=List.in_dll(f,'al_barria_texlist')
    lookup=bind(f,'jp_renderer_texture_lookup',P,P,U)
    index=U.in_dll(f,'_nj_current_texture');bank=U.in_dll(f,'_nj_current_texture_bank')
    select=bind(f,'njSetTextureNum',I,U)
    check(bind(f,'njSetTexture',I,P)(C.byref(listing))==1,'selector uses actual loaded list')
    try:
        record=Record.from_address(lookup(C.byref(listing),0))
        index.value=0xffffffff;bank.value=0xffffffff
        check(select(0)==1,'original texture-number selector accepts loaded native handle')
        check((index.value,bank.value)==(record.globalIndex,record.bank),'selector updates shared texture index and bank')
        check(select(0)==1,'repeat cached selection succeeds')
        before=(index.value,bank.value)
        check(select(listing.nbTexture)==-1 and (index.value,bank.value)==before,'invalid index rejects without corrupting cache')
        bind(f,'jp_textures_clear_error',None)()
        check(select(0)==1,'valid selection works after rejected index')
        (d/'texture_number.json').write_text(json.dumps(dict(global_index=record.globalIndex,bank=record.bank,texture_count=listing.nbTexture,valid_selection=True,render_verified=False),indent=2)+'\n')
    finally:
        check(release()==0,'selector texture ownership released')
