"""Exercise actual file-backed barrier upload inside the initialized game."""
import ctypes as C
import json,struct
from verify_native_audio import bind
from native_texture_test_support import Name,List,Record

def verify_in_game(frames,assets,output,check):
    I=C.c_int32;U=C.c_uint32;P=C.c_void_p
    load=bind(frames,'jp_assets_load_texture_file',I,C.c_char_p,P)
    release=bind(frames,'njReleaseTexture',I,P)
    bound=bind(frames,'jp_memory_owner_bound',P,P)
    live=bind(frames,'jp_textures_live_surfaces',U)
    clear=bind(frames,'jp_assets_clear_error',None)
    filename=C.create_string_buffer(b'al_barria')
    name=Name(C.cast(filename,P),0,0);listing=List(C.pointer(name),1)
    before=live();raw=(assets/'AL_BARRIA.PVR').read_bytes()
    at=8+struct.unpack_from('<I',raw,4)[0] if raw[:4]==b'GBIX' else 0
    width,height=struct.unpack_from('<HH',raw,at+12)
    check(load(b'AL_BARRIA.PVR',C.byref(listing))==1,'actual standalone barrier file uploads')
    pointer=bound(C.byref(name,Name.texaddr.offset))
    check(bool(pointer),'file texture has a real field-owned record')
    record=Record.from_address(pointer)
    check(record.texinfo.texsurface.nWidth==width and record.texinfo.texsurface.nHeight==height and record.count==1,
          'uploaded barrier dimensions and reference count agree with local PVR')
    check(live()==before+1 and name.filename==C.cast(filename,P).value and name.attr==0,
          'upload owns a surface while preserving original filename and file attributes')
    prior=bytes(name)
    check(load(b'AL_BARRIA.PVR',C.byref(listing))==-1 and bytes(name)==prior and live()==before+1,
          'duplicate file load rejects replacing a live binding')
    clear()
    check(release(C.byref(listing))==1 and live()==before and not bound(C.byref(name,Name.texaddr.offset)),
          'original release retires file binding and surface')
    check(load(b'AL_BARRIA.PVR',C.byref(listing))==1 and live()==before+1,
          'standalone barrier reloads after original release')
    check(release(C.byref(listing))==1 and live()==before,'reloaded barrier releases without leaked surface')
    prior=bytes(name)
    check(load(b'ABSENT_TEST.PVR',C.byref(listing))==-1 and bytes(name)==prior and live()==before,
          'missing texture file preserves destination and surface count')
    clear()
    (output/'asset_texture_file.json').write_text(json.dumps(dict(width=width,height=height,
        baseline_surfaces=before,final_surfaces=live(),actual_upload_verified=True,
        general_filename_dispatch_verified=False),indent=2)+'\n')
