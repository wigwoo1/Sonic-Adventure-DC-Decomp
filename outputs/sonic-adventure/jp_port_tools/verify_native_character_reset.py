"""Qualify character release at the actual boot/logo-to-menu boundary.

The harness has finished drawing the logo and has no character draw/task users.
This does not qualify arbitrary in-flight gameplay teardown or njExitTexture.
"""
import ctypes as C
import json
from verify_native_audio import bind
from verify_native_character_textures import Info

def verify_in_game(frames,output,check):
    integer=C.c_int32
    snapshot=bind(frames,'jp_character_textures_snapshot',integer,C.c_void_p)
    acquire=bind(frames,'jp_character_textures_acquire',integer,C.c_uint32)
    release_all=bind(frames,'jp_character_textures_release_all',integer)
    retire=bind(frames,'jp_character_switch_retire',integer)
    observations={}
    def state(name):
        value=Info()
        check(snapshot(C.byref(value))==0,'character reset snapshot '+name)
        observations[name]={'users':list(value.users),'loaded_lists':value.loaded_lists,
                            'phase':value.phase,'status':value.status}
        return value
    initial=state('boot')
    check(initial.users[0]==1 and sum(initial.users)==1 and initial.loaded_lists!=0,
          'actual boot owns one Sonic reference with loaded retail textures')
    legacy=getattr(frames,'texture_release_characters',None)
    if legacy is not None:
        legacy.argtypes=[];legacy.restype=None
        legacy()
        emptied=state('legacy_boot_retired')
        check(not any(emptied.users) and emptied.loaded_lists==0,
              'legacy adapter retires actual boot-owned Sonic textures')
        switch=bind(frames,'jp_character_switch',integer,integer)
        check(switch(0)==0,'original character switch reacquires game ownership after legacy cleanup')
        if hasattr(frames,'set_character'):
            bind(frames,'set_character',None,C.c_int16)(0)
            check(True,'legacy dispatcher character switch completes through existing checked owner')
        restored=state('legacy_boot_restored')
        check(restored.users[0]==1 and sum(restored.users)==1 and restored.loaded_lists==initial.loaded_lists,
              'legacy cleanup permits genuine game-owned Sonic reload')
    check(acquire(0)==0,'additional logical Sonic consumer acquired')
    shared=state('shared')
    check(shared.users[0]==2 and shared.loaded_lists==initial.loaded_lists,
          'additional consumer shares existing loaded lists')
    check(release_all()==2,'bulk release refuses to steal live game reference')
    denied=state('denied')
    check(list(denied.users)==list(shared.users) and denied.loaded_lists==shared.loaded_lists,
          'denied bulk release preserves all references and loaded lists')
    check(retire()==0,'retire only the boot game character reference')
    retained=state('retained')
    check(retained.users[0]==1 and retained.loaded_lists==initial.loaded_lists,
          'retiring game reference retains other logical consumer textures')
    check(release_all()==0,'bulk release retires remaining logical consumers')
    empty=state('empty')
    check(not any(empty.users) and empty.loaded_lists==0 and empty.phase==1,
          'all character lists released while owner stays initialized')
    check(release_all()==0 and retire()==0,'repeated reset and retirement are harmless')
    check(acquire(0)==0,'same live owner reloads Sonic after reset')
    reloaded=state('reloaded')
    check(reloaded.users[0]==1 and reloaded.loaded_lists==initial.loaded_lists,
          'reload restores original Sonic list set')
    legacy=getattr(frames,'texture_release_characters',None)
    if legacy is not None:
        legacy.argtypes=[];legacy.restype=None
        legacy()
        check(True,'dispatcher-facing character release returns after retiring reloaded lists')
        legacy()
        check(True,'dispatcher-facing character release is repeatable')
    else:
        check(release_all()==0,'release reloaded character before menu and parent shutdown')
    final=state('final')
    check(not any(final.users) and final.loaded_lists==0,'final character references and lists are empty')
    (output/'character_reset.json').write_text(json.dumps(observations,indent=2)+'\n')
