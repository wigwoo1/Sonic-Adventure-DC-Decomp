"""Run real JP camera files through the original scheduled camera and loader.

Player records are explicit typed snapshots; full Sonic initialization/physics
and terrain rendering are not claimed by this camera integration test.
"""
import argparse,ctypes as C,faulthandler,hashlib,json,math,struct,threading,time
from pathlib import Path
from native_packet_test_support import bind
from native_task_test_support import Task,Work,Matrix
from native_clock_test_support import Clock
from verify_native_read_queue import Disc,Info
from verify_native_camera_dispatcher import Control
P,I,U,F,S=C.c_void_p,C.c_int32,C.c_uint32,C.c_float,C.c_size_t
class View(C.Structure):_fields_=[('data',P),('bytes',S)]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','parent','track','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    fault=(d/'native_fault.txt').open('w');faulthandler.enable(file=fault,all_threads=True)
    b=json.loads((a.build/'verification.json').read_bytes());m=json.loads((a.parent/'build_verification.json').read_bytes())
    assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    for n,h in b['authored_source_sha256'].items():assert sha(r/n)==h,n
    # Explicit absolute DLL loads can create a second Windows module instance.
    # Initialize the same dependency bundle that the tested Frame imports.
    bundle=Path(b['frames_DLL']).resolve().parent;runtime_dependencies={}
    assert Path(m['frames_DLL']).resolve()==Path(b['frames_DLL']).resolve(),'Prepare camera-extension metadata for this build before testing'
    for key in ('GDFS_DLL','read_queue_DLL','present_DLL'):
        path=Path(m[key]).resolve()
        assert path.parent==bundle,'Mixed runtime bundles: '+key
        actual=sha(path);assert actual==m[key+'_sha256'],key
        runtime_dependencies[key]=dict(path=str(path),sha256=actual)
    f=C.CDLL(b['frames_DLL']);fs=C.CDLL(m['GDFS_DLL']);queue=C.CDLL(m['read_queue_DLL']);clock=Clock(m['present_DLL'])
    def fn(n,result,*args):return bind(f,n,result,*args)
    labels=[];observations=[];failures=[]
    def phase(name):
        (d/'phase.json').write_text(json.dumps(dict(phase=name,checks=len(labels)),indent=2)+'\n');print(name,flush=True)
    def check(ok,label):
        assert ok,label;labels.append(label);(d/'progress.json').write_text(json.dumps(dict(checks=len(labels),last=label),indent=2)+'\n')
    def heap():
        total=I();largest=I();fn('jp_heap_statistics',None,P,P)(C.byref(total),C.byref(largest));return total.value,largest.value
    open_=fn('jp_stage_resources_open',I,I);close=fn('jp_stage_resources_close',I);select=fn('jp_stage_resources_select_act',I,U)
    get=fn('jp_stage_resources_get',I,U,P);start=fn('jp_stage_camera_task_start',I);stop=fn('jp_stage_camera_task_stop',I);live=fn('jp_stage_camera_task_live',I)
    owner=fn('jp_camera_task_owner',P);generation=fn('jp_camera_task_generation',C.c_uint64);kind=fn('jp_camera_task_kind',I)
    create=fn('task_create',P,C.c_uint16,I,P);destroy=fn('task_destroy',None,P)
    fixture_begin=fn('jp_test_stage_camera_player_begin',I,P);fixture_move=fn('jp_test_stage_camera_player_move',I,P);fixture_end=fn('jp_test_stage_camera_player_end',I)
    step=fn('task_step_level',None,I);draw=fn('task_draw_level',None,I);reset=fn('jp_queue_reset_frame',I);status=fn('jp_queue_status',I)
    camera=P.in_dll(f,'camera_work');count=P.in_dll(f,'camera_collision_count');rows=P.in_dll(f,'camera_collisions');control=Control.in_dll(f,'camera_control_record')
    stack=(Matrix*64)();fn('njInitMatrix',None,P,I,I)(stack,64,0);initial_depth=I.in_dll(f,'_stack_size_').value
    initial_pointer=P.in_dll(f,'_nj_current_matrix_ptr_').value;identity=struct.pack('<16f',*[1. if i%5==0 else 0. for i in range(16)])
    C.memmove(fn('jp_ninja_current_matrix_storage',P)(),identity,64)
    view=(C.c_ubyte*120).in_dll(f,'view');pose=bytearray(120);pose[:64]=identity
    struct.pack_into('<6fi6fi',pose,64,0,0,0,0,0,-1,0,0,0,0,0,0,-1,0x10);C.memmove(view,bytes(pose),120)
    (F*5).in_dll(f,'_nj_screen_')[:]=[500,640,480,320,240]
    for n in ('_nj_scr_aspect_x_','_nj_scr_aspect_y_','port_draw_aspect'):F.in_dll(f,n).value=1
    F.in_dll(f,'_nj_near_clip_').value=-1;F.in_dll(f,'_nj_far_clip_').value=-10000
    fn('jp_test_camera_light_seed',None,I,I,P)(0,0,(F*6)(.8,1,.25,.75,.5,1))
    fn('jp_heap_reset',None)();fn('task_init',None)();baseline=heap()
    check(fn('jp_queue_initialize',I,S)(16<<20)==0,'Native graphics queue initialized')
    check(start()==-1 and stop()==0 and live()==0,'Absent stage/player rejects camera attachment without creating work')
    disc=Disc(a.track);files=disc.files();areas=[];records=[]
    for n in ('CAM0100S.BIN','CAM0101S.BIN','CAM0102S.BIN'):
        fad,size,isdir=files[n];check(not isdir,'Actual camera file '+n)
        raw=disc.sectors(fad,(size+2047)//2048)[:size];areas.append(raw)
        records.append(dict(name=n,bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest(),count=struct.unpack_from('<i',raw)[0],default_mode=raw[64]))
    disc.f.close()
    Idle=C.CFUNCTYPE(I,P,U)
    @Idle
    def idle(ctx,ms):
        if ms:time.sleep(ms/1000)
        return 1
    check(clock.init(None,None,0)==0 and bind(clock.lib,'jp_wait_initialize',I,U,U,U,P,P)(60,1,8,C.cast(idle,P),None)==0,'Real wait/clock service starts')
    phase('configuring real GDFS')
    check(bind(fs,'jp_gdfs_configure',I,C.c_wchar_p,U,U,U,U)(str(a.track.resolve()),45150,2352,1,5000)==0,'Real GDFS configures supplied JP track')
    phase('initializing real GDFS')
    check(bind(fs,'jp_gdfs_initialize',I,U,U)(24,1920)==0,'Real GDFS initializes supplied JP track')
    check(bind(fs,'gdFsChangeDir',I,C.c_char_p)(b'SONICADV')==0,'Real GDFS selects SONICADV directory')
    check(bind(queue,'jp_read_queue_initialize',I)()==0,'Existing read queue initialized')
    phase('loading real stage')
    check(open_(1)==0,'Existing ten-file loader opens Emerald Coast')
    check(start()==-1 and not owner() and not camera.value,'Loaded stage still rejects an absent player snapshot')
    first=struct.unpack_from('<3f',areas[0],100);feet=(F*3)(first[0],first[1]-7.5,first[2])
    check(fixture_begin(feet)==0,'Typed Sonic-constant player snapshot installed in the actual shared slots')
    fixture_heap=heap()
    # The original factory used to dereference null on failed task/work
    # allocation. Exercise both real allocator failures before a camera starts.
    phase('task pool exhaustion')
    tasks=[]
    while True:
        p=create(0,7,None)
        if not p:break
        tasks.append(p)
    check(len(tasks)==4095,'Remaining real task pool slots exhausted')
    before=heap();check(start()==-1 and not owner() and not camera.value and heap()==before,'Pool exhaustion leaves camera and heap unchanged')
    for p in tasks:destroy(p)
    check(heap()==fixture_heap,'Exhausted task pool recovered')
    total,largest=heap();filler=fn('jp_heap_allocate',P,I)(largest-48)
    check(bool(filler),'Real heap filled leaving too little camera work space')
    check(start()==-1 and not owner() and not camera.value,'Work-allocation failure rolls back the task and camera handle')
    fn('jp_heap_release',None,P)(filler);check(heap()==fixture_heap,'Failed work allocation leaves no heap loss')
    phase('starting original scheduled camera')
    check(start()==0 and live()==1 and owner() and kind()==1 and not camera.value,'Camera attaches before INIT with a real owned task')
    handle=owner();gen=generation();task=Task.from_address(handle)
    check(task.step==C.cast(f.camera_task_step,P).value,'Original scheduled step callback retained')
    check(close()==-1 and owner()==handle and live()==1,'Stage files cannot close before camera INIT')
    check(fixture_end()==-1,'Player snapshot cannot retire while camera owns it')
    check(start()==-1 and owner()==handle and generation()==gen,'Duplicate attachment preserves existing handle/generation')
    # No replacement camera is created through the legacy factory either.
    fn('camera_create',None)();fn('camera_create_advertise',None)()
    check(owner()==handle and generation()==gen,'Both legacy factories respect the existing camera owner')
    phase('camera INIT and START on real act zero')
    step(0);check(camera.value==task.work and Work.from_address(task.work).mode==1,'INIT binds the owned real camera work')
    step(0);check(Work.from_address(task.work).mode==2,'START executes the real act-zero mode')
    for act in (0,1,2,0):
        phase('scheduled real act '+str(act))
        check(select(act)==0,'Act selection synchronizes loader and original camera '+str(act))
        check(C.c_int16.in_dll(f,'camera_act').value==act and C.c_int16.in_dll(f,'act_current').value==act,'Original camera and stage act owners agree')
        check(count.value and rows.value==count.value+64 and C.string_at(count.value,len(areas[act]))==areas[act],'Camera borrows exact retained camera-file bytes')
        target=struct.unpack_from('<3f',areas[act],100)
        modes=[]
        for i in range(72):
            pos=(F*3)(target[0]+math.sin(i/12)*2,target[1]-7.5,target[2]+math.cos(i/12)*2)
            check(fixture_move(pos)==0 and reset()==0,'Update typed player history and reset frame '+str(i))
            step(0);draw(0);w=Work.from_address(task.work)
            check(status()==0 and all(math.isfinite(v) for v in (w.pos.x,w.pos.y,w.pos.z)),'Original scheduled mode produces finite view '+str(i))
            check(I.in_dll(f,'_stack_size_').value==initial_depth and P.in_dll(f,'_nj_current_matrix_ptr_').value==initial_pointer,'Scheduled mode balances real matrix stack '+str(i))
            check(owner()==handle and generation()==gen and live()==1,'Original task/handle persists across acts '+str(i));modes.append(control.mode)
        observations.append(dict(act=act,steps=72,modes=sorted(set(modes)),position=[w.pos.x,w.pos.y,w.pos.z],angles=[w.ang.x,w.ang.y,w.ang.z]))
        before=(owner(),generation(),camera.value,count.value,rows.value,control.mode,C.c_int16.in_dll(f,'camera_act').value)
        check(select(3)==-1 and before==(owner(),generation(),camera.value,count.value,rows.value,control.mode,C.c_int16.in_dll(f,'camera_act').value),'Invalid act preserves active camera state')
        check(close()==-1 and before==(owner(),generation(),camera.value,count.value,rows.value,control.mode,C.c_int16.in_dll(f,'camera_act').value),'Active camera prevents decoded file retirement')
    results=[]
    thread=threading.Thread(target=lambda:results.extend((start(),stop(),live(),close(),select(1))))
    thread.start();thread.join();check(results==[-1]*5 and live()==1,'Foreign thread cannot attach/detach/change/close the live camera')
    phase('retiring camera before stage resources')
    check(stop()==0 and stop()==0 and not owner() and not camera.value and live()==0,'Owned camera destruction retires borrower and is repeatable')
    check(fixture_end()==0 and heap()==baseline,'Player snapshot retires after camera; full task/work heap restored')
    check(close()==0 and not count.value and not rows.value,'Stage resources release only after camera borrower retires')
    # Retain the creator generation across a complete close/reopen cycle.
    check(open_(1)==0 and fixture_begin(feet)==0 and start()==0,'Stage/player/camera can restart after complete retirement')
    check(generation()>gen and live()==1 and close()==-1,'Restart has a fresh generation and pre-INIT borrower protection')
    # External scheduler destruction must not cause a second free on stop.
    destroy(owner());check(not owner() and not camera.value and live()==0 and stop()==0,'Attachment observes external original task destruction safely')
    check(fixture_end()==0 and close()==0 and heap()==baseline,'Restart/external destruction returns all owned memory')
    bind(queue,'jp_read_queue_shutdown',I)();bind(fs,'jp_gdfs_shutdown',I)();bind(clock.lib,'jp_wait_shutdown',I)();clock.shutdown();fn('jp_queue_shutdown',None)()
    for p,h in b['kept_objects_sha256'].items():check(sha(p)==h,'Preserved object '+Path(p).name)
    result=dict(status='PASS_REAL_JP_STAGE_CAMERA_TASK_LIFECYCLE',checks=len(labels),actual_camera_files=records,acts=observations,
        scheduled_run_steps=288,real_GDFS_queue_loader_used=True,original_camera_task_and_mode_callbacks_used=True,
        task_pool_and_work_allocation_failures_checked=True,creator_thread_and_generation_checked=True,
        typed_player_snapshot_used=True,full_player_lifecycle_integrated=False,stage_terrain_collision_or_rendering_tested=False,
        frames_DLL_sha256=b['frames_DLL_sha256'],verifier_sha256=sha(__file__),playable=False,overall_completion_percent=10)
    result['runtime_dependencies']=runtime_dependencies
    result['parent_metadata_sha256']=sha(a.parent/'build_verification.json')
    (d/'verification.json').write_text(json.dumps(result,indent=2)+'\n');phase('verified '+str(len(labels))+' checks')

if __name__=='__main__':main()
