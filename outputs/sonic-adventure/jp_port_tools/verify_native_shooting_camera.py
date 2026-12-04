"""Check native Sky Chase follow/swing through the actual camera-mode table."""
import argparse,ctypes as C,hashlib,json,math,os,struct
from pathlib import Path
from native_packet_test_support import bind
P,I,U,F=C.c_void_p,C.c_int32,C.c_uint32,C.c_float
class Point(C.Structure):_fields_=[('x',F),('y',F),('z',F)]
class Mode(C.Structure):_fields_=[('step',P),('level',C.c_int8),('type',C.c_int8),('reserved',C.c_uint8*2),('pickable',I),('editor',P)]
class Task(C.Structure):_fields_=[(n,P) for n in ('next','prev','parent','child','step','draw','destructor','placement','work','motion','force','extra')]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    b=json.loads((a.build/'verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    directory=os.add_dll_directory(str(Path(b['frames_DLL']).parent));lib=C.CDLL(b['frames_DLL'])
    modes=(Mode*72).in_dll(lib,'camera_mode_list');checks=0
    def check(ok,label):
        nonlocal checks
        assert ok,label;checks+=1
    check(C.sizeof(Mode)==24 and modes[46].step==C.cast(lib.shooting_camera_swing,P).value and modes[47].step==C.cast(lib.shooting_camera_follow,P).value,'Original native mode table binds both actual Sky Chase callbacks')
    follow=C.CFUNCTYPE(None,P)(modes[47].step);swing=C.CFUNCTYPE(None,P)(modes[46].step)
    spacing=bind(lib,'shooting_camera_set_spacing',None,I)
    start=bind(lib,'shooting_camera_swing_start',None,P,F,F,I)
    init=bind(lib,'njInitMatrix',None,P,I,I);unit=bind(lib,'njUnitMatrix',None,P);active=bind(lib,'jp_ninja_current_matrix_storage',P)
    pad_on=bind(lib,'pad_enable',None);pad_off=bind(lib,'pad_disable',None);pad_state=bind(lib,'pad_is_enabled',I)
    camera=P.in_dll(lib,'camera_state');tasks=(P*8).in_dll(lib,'player_tasks');players=(P*8).in_dll(lib,'player_work')
    path=P.in_dll(lib,'shooting_path');count=I.in_dll(lib,'shooting_path_count');index=I.in_dll(lib,'shooting_path_index')
    flight=(C.c_ubyte*64).in_dll(lib,'shooting_flight');roll=I.in_dll(lib,'shooting_camera_ang_z')
    saved=(C.string_at(camera.value,84),bytes(tasks),bytes(players),path.value,count.value,index.value,bytes(flight),roll.value,pad_state())
    identity=struct.pack('<16f',1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1)
    stack=C.create_string_buffer(b'\xa7'*4096,4096);init(C.addressof(stack)+64,32,0)
    C.memmove((C.c_ubyte*64).in_dll(lib,'_unit_matrix_'),identity,64);unit(None)
    base=P.in_dll(lib,'_nj_base_matrix_ptr_');current=P.in_dll(lib,'_nj_current_matrix_ptr_');stack_size=I.in_dll(lib,'_stack_size_')
    def matrix_state():return (base.value,current.value,stack_size.value,C.string_at(active(),64))
    try:
        course=(Point*64)(*(Point(2.*i,3.*i,-4.*i) for i in range(64)))
        path.value=C.addressof(course);count.value=64
        work=C.create_string_buffer(bytes(88),88);task=Task();task.work=C.addressof(work)
        tasks[0]=C.addressof(task);players[0]=C.addressof(work)
        C.memset(flight,0,64);struct.pack_into('<3f',flight,0,2.,4.,6.);roll.value=777
        view=C.create_string_buffer(b'\x7b'*68,68);original_view=bytes(view)
        before=(bytes(course),bytes(work),bytes(task),bytes(flight));follow_calls=0
        for setting,ahead in ((0,10),(1,5),(77,5)):
            spacing(setting)
            for place in (0,9,10,30,63):
                index.value=place;C.memset(camera.value,0xa5,84);ms=matrix_state()
                follow(C.addressof(view)+16);record=C.string_at(camera.value,84)
                back=max(0,place-10);front=place+ahead if place+ahead<64 else 0
                expected=(2.*back,3.*back,-4.*back,2.*front+1.,3.*front+2.,-4.*front+3.)
                check(struct.unpack_from('<6f',record,12)==expected,'Follow uses actual bounded path samples and half-flight offset')
                check(struct.unpack_from('<f3i',record,8)[0]==80. and struct.unpack_from('<3i',record,36)==(0,0,777),'Follow preserves original distance and camera roll settings')
                check(record[:8]+record[48:]==b'\xa5'*44,'Follow leaves unrelated camera fields unchanged')
                check(bytes(view)==original_view and before==(bytes(course),bytes(work),bytes(task),bytes(flight)),'Follow preserves all borrowed inputs and view guards')
                check(matrix_state()==ms and bytes(stack[:64])+bytes(stack[-64:])==b'\xa7'*128,'Follow restores live matrix/pointers and stack guards')
                follow_calls+=1
        # Swing owns no copy of target work; update it while the table callback
        # runs to prove each phase keeps following the actual borrowed object.
        struct.pack_into('<3i',work,32,0,0x2000,0);struct.pack_into('<3f',work,44,10.,20.,30.)
        pad_on();start(work,15.,40.,60);check(pad_state()==0,'Original swing startup disables actual pad input')
        before_work=bytes(work);ms=matrix_state();headings=[]
        for tick in range(220):
            if tick==170:struct.pack_into('<3f',work,44,30.,40.,50.);before_work=bytes(work)
            swing(C.addressof(view)+16);record=C.string_at(camera.value,84);pose=struct.unpack_from('<6f',record,12)
            position=struct.unpack_from('<3f',work,44)
            check(pose[3:]==(position[0],position[1]+15.,position[2]),'Swing follows live work through close/turn/hold phases')
            check(all(math.isfinite(v) for v in pose),'Sampled swing pose is finite')
            check(bytes(work)==before_work and bytes(view)==original_view,'Swing preserves target work and view guards')
            check(matrix_state()==ms and bytes(stack[:64])+bytes(stack[-64:])==b'\xa7'*128,'Swing restores actual matrix stack and guards')
            headings.append(struct.unpack_from('<i',record,40)[0])
        check(headings[0]==0xa000 and headings[100]==0xa000,'Closing phase holds original starting heading')
        check(headings[140]>headings[120] and headings[-1]==headings[-2]==headings[-10],'Swing turns and then holds its final heading')
    finally:
        C.memmove(camera.value,saved[0],84);C.memmove(tasks,saved[1],len(saved[1]));C.memmove(players,saved[2],len(saved[2]))
        path.value,count.value,index.value=saved[3:6];C.memmove(flight,saved[6],64);roll.value=saved[7]
        (pad_on if saved[8] else pad_off)()
    report=dict(status='PASS_SCOPED_NATIVE_SKY_CHASE_CAMERA',checks=checks,follow_calls=follow_calls,swing_steps=220,
        callbacks_selected_from_actual_mode_table=True,central_camera_dispatcher_executed=False,
        borrowed_target_lifetime_exercised=True,matrix_stack_restored=True,
        frames_DLL_sha256=sha(b['frames_DLL']),build_metadata_sha256=sha(a.build/'verification.json'),verifier_sha256=sha(__file__),
        whole_original_camera_comparisons=0,numerical_equivalence_verified=False,live_sky_chase_gameplay_verified=False,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({n:report[n] for n in ('status','checks','follow_calls','swing_steps')}));directory.close()

if __name__=='__main__':main()
