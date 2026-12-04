"""Scoped native camera transitions; this is not an original-machine oracle."""
import argparse, ctypes as C, hashlib, json, math, os, struct
from pathlib import Path
from native_packet_test_support import bind
I,U,P,F=C.c_int32,C.c_uint32,C.c_void_p,C.c_float
class Point(C.Structure): _fields_=[('x',F),('y',F),('z',F)]
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve()
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    b=json.loads((a.build/'verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    directory=os.add_dll_directory(str(Path(b['frames_DLL']).parent));lib=C.CDLL(b['frames_DLL'])
    reset=bind(lib,'e101_r_camera_reset',None);start=bind(lib,'e101_r_camera_start',None,P)
    step=bind(lib,'e101_r_camera_step',None,P);mode=bind(lib,'e101_r_camera_set_mode',None,I)
    wide=bind(lib,'e101_r_camera_set_wide',None,I);rise=bind(lib,'e101_r_camera_set_target_rise',None,F)
    aim=bind(lib,'e101_r_camera_set_aim',None,I,F);blast=bind(lib,'e101_r_camera_set_blast_size',None,F)
    heading=bind(lib,'e101_r_camera_get_heading',I);turn=bind(lib,'e101_r_camera_get_turn',I)
    init=bind(lib,'njInitMatrix',None,P,I,I);unit=bind(lib,'njUnitMatrix',None,P)
    active=bind(lib,'jp_ninja_current_matrix_storage',P)
    camera=P.in_dll(lib,'camera_state');players=(P*8).in_dll(lib,'player_work')
    # This original binding is a const pointer to the shared state record.
    # Exercise that actual owner rather than attempting to rebind the pointer.
    state=(C.c_ubyte*84).from_address(camera.value)
    saved_camera=bytes(state);saved_players=bytes(players);checks=0;scenarios=[]
    def check(ok,label):
        nonlocal checks
        assert ok,label;checks+=1
    # Actual host task and camera ABI, independent of the guest layouts.
    layout=(U*10)();bind(lib,'jp_test_camera_placement_layout',None,P)(layout)
    check(list(layout[:7])==[88,32,44,56,72,80,84],'Qualified host task-work layout')
    identity=struct.pack('<16f',1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1)
    stack=C.create_string_buffer(b'\xa7'*4096,4096)
    init(C.addressof(stack)+64,32,0);C.memmove((C.c_ubyte*64).in_dll(lib,'_unit_matrix_'),identity,64);unit(None)
    try:
        for selected in range(8):
            for expanded in (0,1):
                player=C.create_string_buffer(b'\x5c'*88,88)
                struct.pack_into('<3f',player,44,10.,20.,-30.)
                players[0]=C.addressof(player);before_player=bytes(player)
                boss=Point(150.,65.,80.);before_boss=bytes(boss)
                C.memset(camera.value,0xa5,84)
                view=C.create_string_buffer(b'\x7b'*68,68);before_view=bytes(view)
                reset();start(C.byref(boss));aim(12345,1.25);wide(expanded);rise(30.);mode(selected)
                previous_heading=heading();check(0<=turn()<=32768,'Heading-to-aim reports bounded difference')
                values=[]
                for tick in range(32):
                    before_matrix=C.string_at(active(),64);before_stack=bytes(stack)
                    step(C.addressof(view)+16)
                    pose=struct.unpack_from('<6f',state,12)
                    check(all(math.isfinite(v) for v in pose),'Camera produces finite sampled pose')
                    check(bytes(state[:12])+bytes(state[36:])==b'\xa5'*60,'All camera state outside position/target preserved')
                    check(bytes(player)==before_player and bytes(boss)==before_boss,'Player and borrowed boss point remain read-only')
                    check(bytes(view)==before_view,'Camera leaves complete supplied view and guards unchanged')
                    check(C.string_at(active(),64)==before_matrix and bytes(stack)==before_stack,'Camera preserves initialized matrix/stack')
                    if selected in (6,7):
                        check(struct.pack('<3f',*pose[3:])==before_boss,'Orbit target follows actual borrowed boss position')
                    values.append(pose)
                if selected==5:check(heading()==previous_heading,'Behind mode leaves heading unchanged')
                scenarios.append(dict(mode=selected,wide=expanded,steps=32,first=list(values[0]),last=list(values[-1])))
        # FOLLOW ignores changes to player height for its stored target height;
        # its own camera height does follow the player, as the source specifies.
        reset();player=Point(0,0,0);boss=Point(0,0,100)
        work=C.create_string_buffer(bytes(88),88);players[0]=C.addressof(work)
        start(C.byref(boss));step(None)
        first=struct.unpack_from('<6f',state,12);struct.pack_into('<f',work,48,100.)
        step(None);second=struct.unpack_from('<6f',state,12)
        check(first[4]==second[4]==20.,'Follow target keeps start height')
        check(second[1]-first[1]==100.,'Follow camera follows player height')
        # The caller retains the boss point. Mutation is visible on next orbit
        # step, and ORBIT clears the blast-size setting before using it.
        reset();start(C.byref(boss));mode(6);blast(500.);step(None);snapshot=C.string_at(camera.value,84)
        reset();start(C.byref(boss));mode(6);blast(0.);step(None)
        # Compare position/target only; unrelated camera-state sentinel bytes persist.
        check(C.string_at(camera.value+12,24)==snapshot[12:36],'Orbit ignores blast value cleared by original step')
        boss.x=50.;boss.y=60.;boss.z=70.;step(None)
        check(C.string_at(camera.value+24,12)==bytes(boss),'Borrowed boss movement reaches camera target')
    finally:
        C.memmove(camera.value,saved_camera,len(saved_camera));C.memmove(players,saved_players,len(saved_players))
    result=dict(status='PASS_SCOPED_NATIVE_CAMERA_TRANSITIONS',checks=checks,scenarios=scenarios,
        camera_mode_steps=512,all_eight_modes_exercised=True,borrowed_state_and_guards_preserved=True,
        original_machine_comparisons=0,whole_camera_numerical_equivalence_verified=False,
        frames_DLL_sha256=sha(b['frames_DLL']),build_metadata_sha256=sha(a.build/'verification.json'),
        verifier_sha256=sha(__file__),gameplay_verified=False,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(status=result['status'],checks=checks,camera_mode_steps=512)));directory.close()


if __name__=='__main__':main()
