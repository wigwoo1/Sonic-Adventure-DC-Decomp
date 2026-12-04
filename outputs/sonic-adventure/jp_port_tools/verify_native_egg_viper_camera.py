"""Exercise native Egg Viper camera phases and shared boss flags, scoped only."""
import argparse,ctypes as C,hashlib,json,math,os,struct
from pathlib import Path
from native_packet_test_support import bind
P,I,U=C.c_void_p,C.c_int32,C.c_uint32
class Task(C.Structure):_fields_=[(n,P) for n in ('next','prev','parent','child','step','draw','destructor','placement','work','motion','force','extra')]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    b=json.loads((a.build/'verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    directory=os.add_dll_directory(str(Path(b['frames_DLL']).parent));lib=C.CDLL(b['frames_DLL'])
    reset=bind(lib,'egg_viper_camera_reset',None);step=bind(lib,'eggmobile3_camera_step',None,P);shake=bind(lib,'egg_viper_camera_shake',None)
    camera=P.in_dll(lib,'camera_state');players=(P*8).in_dll(lib,'player_work');boss_owner=P.in_dll(lib,'egg_viper_task')
    next_flag=I.in_dll(lib,'egg_viper_camera_next');ready=I.in_dll(lib,'egg_viper_camera_ready')
    saved=(C.string_at(camera.value,84),bytes(players),boss_owner.value,next_flag.value,ready.value)
    checks=0;scenarios=[]
    def check(ok,label):
        nonlocal checks
        assert ok,label;checks+=1
    layout=(U*10)();bind(lib,'jp_test_camera_placement_layout',None,P)(layout)
    check(list(layout[:7])==[88,32,44,56,72,80,84] and Task.work.offset==64 and C.sizeof(Task)==96,'Actual host task/work layouts')
    try:
        for side in (-1.,1.):
            for phase in range(12):
                for fallen in (False,True):
                    player=C.create_string_buffer(b'\x5c'*88,88);boss=C.create_string_buffer(b'\x6d'*88,88)
                    struct.pack_into('<3f',player,44,250.*side,-60. if fallen else 10.,50.)
                    struct.pack_into('<3f',boss,44,-250.*side,60.,-50.)
                    boss[0]=bytes([phase]);task=Task();task.work=C.addressof(boss)
                    players[0]=C.addressof(player);boss_owner.value=C.addressof(task)
                    original_player=bytes(player);original_boss=bytes(boss);original_task=bytes(task)
                    reset();next_flag.value=0;ready.value=0
                    view=C.create_string_buffer(b'\xa7'*68,68);original_view=bytes(view)
                    # Camera phase may change; all other non-pose fields must stay.
                    C.memset(camera.value,0x5a,84);steady=None
                    for tick in range(48):
                        if tick in (8,16,24,32,40):next_flag.value=1
                        step(C.addressof(view)+16);record=C.string_at(camera.value,84);pose=struct.unpack_from('<6f',record,12)
                        check(record[1]==(11 if fallen else phase),'Original player-height threshold selects camera phase')
                        check(all(math.isfinite(v) for v in pose),'Sampled camera pose remains finite')
                        check(record[:1]+record[2:12]+record[36:]==b'\x5a'*59,'Camera preserves state outside phase and pose')
                        check(bytes(player)==original_player and bytes(boss)==original_boss and bytes(task)==original_task,'Camera leaves real player/boss task/work data unchanged')
                        check(bytes(view)==original_view,'Unused camera view/guards unchanged')
                        check(next_flag.value in (0,1) and ready.value in (0,1),'Shared boss/camera flags remain Boolean')
                        steady=pose
                    scenarios.append(dict(side=side,boss_phase=phase,fallen=fallen,steps=48,last_pose=list(steady)))
        # A phase with no callback isolates shake/restore/save behavior.
        player[0]=b'\0';struct.pack_into('<f',player,48,10.);boss[0]=b'\0';reset();step(None)
        steady=C.string_at(camera.value+12,24);base_pose=struct.unpack('<6f',steady)
        shake();step(None);check(C.string_at(camera.value+12,24)==steady,'Shake request starts after the requesting frame')
        heights=(10.,10.,-10.,-10.,10.,10.,-9.,-9.,9.,9.,-8.,-8.,7.,7.,-6.,-6.,5.,5.,-4.,-4.,3.,3.,-2.,-2.,1.,1.,0.,0.)
        for height in heights:
            step(None);pose=struct.unpack('<6f',C.string_at(camera.value+12,24))
            check(pose[1]==base_pose[1]+height and pose[4]==base_pose[4]+height,'Original shake offsets both view heights without cumulative drift')
            check((pose[0],pose[2],pose[3],pose[5])==(base_pose[0],base_pose[2],base_pose[3],base_pose[5]),'Shake preserves horizontal position/target')
    finally:
        C.memmove(camera.value,saved[0],84);C.memmove(players,saved[1],len(saved[1]));boss_owner.value=saved[2];next_flag.value=saved[3];ready.value=saved[4]
    report=dict(status='PASS_SCOPED_NATIVE_EGG_CAMERA_TRANSITIONS',checks=checks,scenarios=scenarios,phase_steps=2304,
        shake_steps=28,all_12_phase_indices_exercised=True,fallen_override_exercised=True,borrowed_player_boss_and_view_inputs_preserved=True,
        shared_camera_flags_checked_boolean_and_restored=True,
        frames_DLL_sha256=sha(b['frames_DLL']),build_metadata_sha256=sha(a.build/'verification.json'),verifier_sha256=sha(__file__),
        whole_original_camera_comparisons=0,numerical_equivalence_verified=False,live_boss_gameplay_verified=False,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({n:report[n] for n in ('status','checks','phase_steps','shake_steps')}));directory.close()

if __name__=='__main__':main()
