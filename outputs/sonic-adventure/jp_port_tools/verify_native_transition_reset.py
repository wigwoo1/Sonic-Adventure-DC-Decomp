"""Exercise the original main.c reset order with actual live resource owners.

The caller has drained logo presentations and retired task/draw consumers.
This qualifies the boundary sequence, not the complete game_mode_step body.
"""
import ctypes as C
import json
from verify_native_audio import bind
from verify_native_character_textures import Info

def verify_in_game(f,output,check):
    I=C.c_int32;U=C.c_uint32;P=C.c_void_p
    check(bind(f,'jp_character_switch',I,I)(0)==0,'transition setup owns Sonic through original character switch')
    check(bind(f,'jp_regular_load',I,I)(0)==0,'transition setup loads full regular texture set')
    surfaces=bind(f,'jp_textures_live_surfaces',U)
    before=surfaces()
    check(before>1,'transition begins with actual resident textures')
    order=['texture_release_regular','texture_release_characters','njExitTexture','display_reset_full']
    for name in order:bind(f,name,None)()
    character=Info()
    check(bind(f,'jp_character_textures_snapshot',I,P)(C.byref(character))==0 and not any(character.users) and character.loaded_lists==0,
          'ordered reset leaves character owner initialized and empty')
    check(bind(f,'jp_regular_list_count',U)()==0 and surfaces()==1,
          'ordered reset retires regular and character surfaces while retaining print surface')
    for name in ('jp_queue_status','jp_textures_status','jp_render_state_status'):
        check(bind(f,name,I)()==0,'ordered reset preserves healthy '+name)
    table=C.addressof((C.c_byte*1).in_dll(f,'texmemlist'))
    check(P.in_dll(f,'_nj_texmemlist').value==table and U.in_dll(f,'_nj_texmemsize').value==2048,
          'renderer reset selects genuine main-owned record table')
    check(U.in_dll(f,'_rnext').value==0xdead0cab,'renderer reset executes original random seed')
    check(bind(f,'jp_regular_load',I,I)(0)==0,'same owners reload full regular set after ordered reset')
    check(bind(f,'jp_character_switch',I,I)(0)==0,'same owners reload game-owned Sonic after ordered reset')
    for name in order:bind(f,name,None)()
    check(surfaces()==1,'second complete transition reset retires reloaded surfaces')
    (output/'transition_reset.json').write_text(json.dumps({'order':order,'surfaces_before':before,'surfaces_after':surfaces(),'full_dispatcher_executed':False},indent=2)+'\n')
