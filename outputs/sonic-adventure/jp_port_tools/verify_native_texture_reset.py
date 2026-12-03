"""Construct real loaded+cached records and exercise checked reset in game."""
import ctypes as C
import json,threading
from native_texture_test_support import Name,List,Record,Info
from verify_native_audio import bind
def verify_in_game(f,output,check):
    I=C.c_int32;U=C.c_uint32;P=C.c_void_p
    reset=bind(f,'jp_texture_reset_checked',I);surfaces=bind(f,'jp_textures_live_surfaces',U)
    table=P.in_dll(f,'_nj_texmemlist');size=U.in_dll(f,'_nj_texmemsize');identity=(table.value,size.value);baseline=surfaces()
    check(reset()==0 and (table.value,size.value)==identity and surfaces()==baseline,'empty reset retains record table and standalone surface')
    load=bind(f,'jp_regular_load',I,I);release=bind(f,'jp_regular_release',I)
    check(load(0)==0,'load regular consumers before reset rejection')
    before=surfaces();check(reset()==2 and surfaces()==before,'reset refuses active regular texture owner without mutation')
    check(release()==0,'retire regular consumers before isolated mixed record')
    storage=C.create_string_buffer(4160);base=(C.addressof(storage)+31)&~31
    check(bind(f,'jp_sdk_cache_initialize',I,P,U)(base,4096)==0,'initialize real cache for mixed record')
    pointer=bind(f,'jp_sdk_cache_allocate',P,U)(128);check(bool(pointer),'allocate actual cached payload')
    filename=C.create_string_buffer(b'al_barria');name=Name(C.cast(filename,P),0,0);listing=List(C.pointer(name),1)
    check(bind(f,'jp_assets_load_texture_file',I,C.c_char_p,P)(b'AL_BARRIA.PVR',C.byref(listing))==1,'upload actual texture for loaded/cached record')
    bound=bind(f,'jp_memory_owner_bound',P,P);address=bound(C.byref(name,Name.texaddr.offset));check(bool(address),'mixed fixture uses real record')
    record=Record.from_address(address);record.texinfo.texaddr=pointer;record.texaddr|=1
    record.texinfo.texaddr=1;before=C.string_at(table.value,size.value*C.sizeof(Record))
    check(reset()==3 and C.string_at(table.value,len(before))==before and surfaces()==baseline+1,
          'invalid cache pointer preflight preserves entire record table and loaded surface')
    record.texinfo.texaddr=pointer
    check(reset()==0,'reset handles real mixed loaded/cached flags')
    check((table.value,size.value)==identity and surfaces()==baseline and not bound(C.byref(name,Name.texaddr.offset)),
          'mixed reset preserves table but retires surface and name binding')
    check(bind(f,'jp_sdk_cache_live',U)()==0 and bind(f,'jp_sdk_cache_close',I)()==0,'mixed reset frees cache allocation')
    check(bind(f,'jp_sdk_cache_initialize',I,P,U)(base,4096)==0,'cache reopens for multi-record reset')
    cached=[]
    for index in range(2):
        payload=bind(f,'jp_sdk_cache_allocate',P,U)(128);entry=Name();info=Info();info.texaddr=payload
        bind(f,'njEntryTexMemList',None,P,P,U,U,U)(C.byref(entry,Name.texaddr.offset),C.byref(info),900000+index,1,0xffffffff)
        address=bound(C.byref(entry,Name.texaddr.offset));check(bool(address),'cached-only record entered through original SDK')
        cached.append((entry,Record.from_address(address),payload))
    cached[1][1].texinfo.texaddr=cached[0][2]
    before=C.string_at(table.value,size.value*C.sizeof(Record))
    check(reset()==3 and C.string_at(table.value,len(before))==before and bind(f,'jp_sdk_cache_live',U)()==2,
          'duplicate cached ownership rejected before any record or cache mutation')
    cached[1][1].texinfo.texaddr=cached[1][2]
    check(bind(f,'jp_assets_load_texture_file',I,C.c_char_p,P)(b'AL_BARRIA.PVR',C.byref(listing))==1,
          'loaded-only record coexists with cached-only records')
    foreign=[];worker=threading.Thread(target=lambda:foreign.append(reset()));worker.start();worker.join(5)
    check(not worker.is_alive() and foreign==[2] and surfaces()==baseline+1,'foreign-thread reset preserves real resources')
    scratch=C.create_string_buffer(64)
    check(bind(f,'jp_memory_bind_source',I,P,C.c_size_t)(scratch,len(scratch))==0,'bind active memory loader input')
    check(reset()==2 and surfaces()==baseline+1,'active memory loader blocks reset')
    check(bind(f,'jp_memory_unbind_source',I)()==0,'memory loader input retired')
    check(reset()==0 and bind(f,'jp_sdk_cache_live',U)()==0 and surfaces()==baseline,
          'one reset retires cached-only and loaded-only records together')
    check(all(not bound(C.byref(entry,Name.texaddr.offset)) for entry,_,_ in cached),
          'reset invalidates every cached-only field binding')
    check(bind(f,'jp_sdk_cache_close',I)()==0,'all cached-only allocations retired before close')
    check(bind(f,'jp_assets_load_texture_file',I,C.c_char_p,P)(b'AL_BARRIA.PVR',C.byref(listing))==1,
          'load actual standalone texture before retained-frame reset')
    record=Record.from_address(bound(C.byref(name,Name.texaddr.offset)));word=record.texparambuffer&0x1fffff
    nbytes=bind(f,'jp_texture_surface_bytes',C.c_size_t,U)(word)
    pixels=bind(f,'jp_texture_surface_data',P,U)(word);expected=C.string_at(pixels,nbytes)
    check(bind(f,'jp_frames_prepare_texture',I,U)(word)==0,'pin actual texture before SDK reset')
    frame=C.c_uint64();check(bind(f,'jp_frames_submit',I,P)(C.byref(frame))==0,'retained frame owns texture before reset')
    bind(f,'njExitTexture',None)()
    check(surfaces()==baseline and bind(f,'jp_frames_orphaned_bytes',C.c_size_t)()==nbytes,
          'legacy SDK reset retires record while deferring retained payload')
    length=C.c_size_t();view=bind(f,'jp_frame_surface',P,C.c_uint64,U,P)(frame.value,word,C.byref(length))
    check(view and length.value==nbytes and C.string_at(view,nbytes)==expected,
          'frame texture remains byte-exact after legacy SDK reset')
    check(bind(f,'jp_frame_release',I,C.c_uint64)(frame.value)==0 and bind(f,'jp_frames_orphaned_bytes',C.c_size_t)()==0,
          'last frame release frees reset payload')
    check(load(0)==0 and release()==0 and reset()==0,'texture owner reloads after complete reset')
    (output/'texture_reset.json').write_text(json.dumps(dict(table_preserved=True,mixed_record_retired=True,
        invalid_pointer_atomic=True,standalone_surface_preserved=True,cached_only_and_loaded_only=True,
        duplicate_cache_atomic=True,foreign_thread_rejected=True,active_memory_rejected=True,
        legacy_reset_retained_frame=True),indent=2)+'\n')
