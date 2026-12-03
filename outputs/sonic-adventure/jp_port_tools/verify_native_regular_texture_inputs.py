"""Load the seven original regular lists through actual shared native providers.

This verifies resources and ownership, not the original regular manager's loop.
"""
import ctypes as C
import hashlib,json
from native_texture_test_support import Name,List
from native_asset_test_support import Assets
from verify_native_audio import bind

def verify_in_game(frames,inputs,assets,output,check):
    manifest=json.loads((inputs/'inputs.json').read_bytes())
    for name,row in manifest['files'].items():
        check(hashlib.sha256((assets/name).read_bytes()).hexdigest()==row['sha256'],
              'actual regular asset hash '+name)
    owner=Assets(frames)
    load_file=bind(frames,'jp_assets_load_texture_file',C.c_int32,C.c_char_p,C.c_void_p)
    # Original list release decrements record counts, but shared native records
    # also need their individual field bindings retired before a list reloads.
    release=bind(frames,'jp_pvm_release_loaded',C.c_int32,C.c_void_p)
    count=bind(frames,'jp_pvm_loaded_count',C.c_uint32,C.c_void_p)
    surfaces=bind(frames,'jp_textures_live_surfaces',C.c_uint32)
    bound=bind(frames,'jp_memory_owner_bound',C.c_void_p,C.c_void_p)
    entries=[];keep=[];observations=[]
    for row in manifest['lists']:
        names=(Name*row['count'])()
        for i,n in enumerate(row['names']):
            text=C.create_string_buffer(n['filename'].encode('ascii'));keep.append(text)
            names[i]=Name(C.cast(text,C.c_void_p),n['flags'],n['initial_handle'])
        entries.append((row,List(names,len(names)),names))
    before=surfaces();initial=owner.snapshot()
    files=('OBJ_REGULAR.PRS','EFF_REGULAR.PRS','CON_REGULAR.PRS','EXTRA.PRS','HINT.PRS','EME_KIRAN.PRS','AL_BARRIA.PVR')
    for cycle,indices in [('full',range(7)),('shooting',(1,2)),('full_reload',range(7))]:
        for i in indices:
            row,listing,names=entries[i]
            old_pointers=[n.filename for n in names]
            status=(load_file if i==6 else owner.game)(files[i].encode(),C.byref(listing))
            check(status==1,'actual '+cycle+' regular load '+row['name'])
            check(count(C.byref(listing))==row['count'], 'all original entries bound '+row['name'])
            check(all(bound(C.byref(n,Name.texaddr.offset)) for n in names), 'every entry has real record '+row['name'])
            check(old_pointers==[n.filename for n in names], 'original filename pointers preserved '+row['name'])
        live=surfaces();state=owner.snapshot()
        check(not state.pending_refs and not state.decoded_bytes,'regular load leaves no pending input or failed bindings '+cycle)
        for i in indices:
            row,listing,names=entries[i]
            check(release(C.byref(listing))==1 and count(C.byref(listing))==0,
                  'checked release retires complete list and bindings '+row['name'])
        after=owner.snapshot()
        check(after.resident_refs==initial.resident_refs and surfaces()==before,
              'regular cycle returns surface and resident counts to baseline '+cycle)
        observations.append(dict(cycle=cycle,loaded_surfaces=live,final_surfaces=surfaces(),resident_refs=after.resident_refs))
    (output/'regular_texture_inputs.json').write_text(json.dumps(dict(cycles=observations,
        original_manager_executed=False,texture_entries=319),indent=2)+'\n')
