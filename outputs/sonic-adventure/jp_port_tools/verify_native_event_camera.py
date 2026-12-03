"""Original camera movement, numeric edges and real fiber ownership/waits."""
import ctypes as C,hashlib,json,struct
from pathlib import Path
from native_packet_test_support import bind
I,U,P,F=C.c_int32,C.c_uint32,C.c_void_p,C.c_float


class Observation(C.Structure):
    _fields_=[('phase',I*2),('owner',I),('level',I),('path',I),('pos',F*3),('ang',I*3),('fov',I)]


def verify_in_game(f,d,check):
    size=bind(f,'jp_test_event_camera_bytes',U)();check(0<size<4096 and C.sizeof(Observation)==48,'Native event camera and observation layouts bounded')
    tracked=[(C.c_ubyte*size).in_dll(f,'event_camera'),(C.c_ubyte*20).in_dll(f,'_nj_screen_')]
    record_size=bind(f,'jp_test_camera_record_bytes',U,U)
    for i,n in enumerate(('camera_control_record','camera_adjust_record','camera_state_record')):tracked.append((C.c_ubyte*record_size(i)).in_dll(f,n))
    tracked += [P.in_dll(f,n) for n in ('camera_modes','camera_adjusts','camera_collisions','camera_collision_count','camera_work')]
    tracked += [I.in_dll(f,n) for n in ('camera_restore_mode','camera_restore_adjust','camera_restored_steps')]
    tracked += [C.c_int16.in_dll(f,n) for n in ('camera_mode_count','camera_adjust_count')]
    before=[bytes(x) for x in tracked]
    def heap():
        total=I();largest=I();bind(f,'jp_heap_statistics',None,P,P)(C.byref(total),C.byref(largest));return total.value,largest.value
    baseline=heap();begin=bind(f,'jp_test_event_camera_begin',I);end=bind(f,'jp_test_event_camera_end',I)
    sync=bind(f,'jp_test_event_camera_sync',I);count=bind(f,'jp_test_event_camera_checks',I)
    start=bind(f,'jp_test_event_camera_start',I,I);command=bind(f,'jp_test_event_camera_command',None,I);step=bind(f,'jp_test_event_camera_step',None)
    observe=bind(f,'jp_test_event_camera_observe',None,P)
    def obs():
        v=Observation();observe(C.byref(v));return v
    skip=I.in_dll(f,'event_skipping');owed=I.in_dll(f,'skip_owed');shown=C.c_int8.in_dll(f,'messages_shown');saved=(skip.value,owed.value,shown.value)
    check(bind(f,'jp_thread_bind_heap',I,P,P)(C.cast(f.jp_heap_allocate,P),C.cast(f.jp_heap_release,P))==0,'Camera scripts borrow actual native thread heap')
    bind(f,'thread_init',None)();yield_thread=bind(f,'thread_yield',None)
    check(begin()==1,'Bind original camera manager to actual task work and bounded fixture tables')
    scoped=heap();runs=[];timeline=[];mode_tasks=None
    try:
        skip.value=owed.value=shown.value=0
        for repeat in range(3):
            code=sync();runs.append(dict(result=code,native_assertions=count()))
            (d/'event_camera_progress.json').write_text(json.dumps(runs,indent=2)+'\n')
            check(code==0,'Original event camera movement/follow/orbit/aim/path/FOV fixture '+str(repeat)+' result '+str(code))
            check(heap()==scoped,'Camera state fixture preserves actual task heap '+str(repeat))
        ease_int=bind(f,'jp_test_event_camera_ease_int',I,I,I,I,I,I)
        ease_ang=bind(f,'jp_test_event_camera_ease_ang',I,I,I,I,I,I)
        ease_float=bind(f,'jp_test_event_camera_ease_float',F,I,I,I,F,F)
        def divide(n,d):return (-1 if n<0 else 1)*(abs(n)//d)
        numeric=0
        for a,b in ((0,16),(-8,8),(65520,16),(-32760,32760)):
            for n in (1,2,4,8):
                for i in range(n+1):
                    for ease in (0,255):
                        delta=(b-a+32768)%65536-32768
                        check(ease_int(ease,n,i,a,b)==divide((b-a)*i,n)+a,'Original linear/fallback integer easing and truncation');numeric+=1
                        check(ease_ang(ease,n,i,a,b)==divide(delta*i,n)+a,'Original short-angle wrapping and fallback easing');numeric+=1
        for a,b in ((0.,16.),(-8.,8.),(8.,-16.)):
            for i in range(9):
                expected=a+(b-a)*i/8
                check(struct.pack('<f',ease_float(0,8,i,a,b))==struct.pack('<f',expected),'Dyadic float easing matches exact independently specified positions');numeric+=1
        check(ease_int(1,2,1,0,16777219)==8388609,'Smooth half-step easing uses RZ for implicit int-to-float conversion beyond exact binary32 integers');numeric+=1
        # Bound scheduler observations; never use elapsed time as completion.
        def until(which,wanted):
            for _ in range(8):
                yield_thread()
                if obs().phase[which]==wanted:return
            raise AssertionError(('camera script phase',which,wanted,list(obs().phase)))
        check(start(0)==1,'Create native event camera owner A');until(0,1)
        check(obs().owner==1 and obs().level==2,'Original take assigns event A and actual EVENT camera level')
        check(start(1)==1,'Create native event camera owner B');until(1,1)
        check(obs().owner==2 and obs().level==2,'Original repeated take transfers ownership to event B')
        command(0);until(0,2);check(obs().owner==2 and obs().level==2,'Wrong event release cannot restore camera taken by another event')
        step();timeline.append(dict(case='owner B callback',owner=obs().owner,position=list(obs().pos)))
        command(1);until(1,2);check(obs().owner==0 and obs().level==0,'Actual owner release restores original NORMAL camera level')
        check(start(2)==1,'Create original camera-path wait on native event fiber');until(0,1)
        path_positions=[]
        for tick in range(2):
            step();path_positions.append(list(obs().pos));yield_thread()
            check(obs().phase[0]==(2 if tick==1 else 1),'Original camera path wait resumes after exact path-completion tick '+str(tick))
        check(path_positions==[[0.,0.,0.],[8.,0.,0.]] and obs().owner==0 and obs().level==0,'Camera path uses original endpoint timing and releases actual ownership')
        timeline.append(dict(case='path wait',positions=path_positions))
        check(start(3)==1,'Create original camera-path cancellation wait');until(0,1)
        bind(f,'event_camera_follow_clear',None)();yield_thread()
        check(obs().phase[0]==2 and obs().owner==0 and obs().level==0,'Clearing camera follow unblocks original path wait and releases camera')
        mode_tasks=end();check(mode_tasks==7,'Seven actual camera mode-change tasks retire through original deferred callbacks')
    finally:
        bind(f,'thread_destroy_all',None)();end();check(bind(f,'jp_scheduler_shutdown',I)()==0,'Camera scheduler releases borrowed root')
        skip.value,owed.value,shown.value=saved
    check(heap()==baseline and [bytes(x) for x in tracked]==before,'Event camera restores all camera/manager/screen records, pointers and full heap')
    (d/'event_camera.json').write_text(json.dumps(dict(status='original_event_camera_math_tracking_paths_FOV_and_native_fiber_ownership_verified',runs=runs,
        aggregate_native_assertions=sum(x['native_assertions'] for x in runs),scalar_easing_profile_checks=numeric,actual_mode_change_tasks=mode_tasks,
        fiber_timeline=timeline,actual_original_event_mode_callback=True,whole_camera_records_restored=True,
        stage_camera_task_or_real_camera_mode_tables_or_complete_cutscene_verified=False,playable=False,overall_completion_percent=10,
        verifier_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()),indent=2)+'\n')
