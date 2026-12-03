"""Original script controls, native wait completion, skip and cancellation."""
import ctypes as C,hashlib,json
from pathlib import Path
from native_packet_test_support import bind
from verify_native_motion_data import Entry
from verify_native_event_assets import Info as AssetInfo
I,U,P,F=C.c_int32,C.c_uint32,C.c_void_p,C.c_float


class Observation(C.Structure):
    _fields_=[(n,I) for n in ('phase','paths','motions','previous')]+[('pos',F*3),('path_frame',F),('motion_frame',F)]


def verify_in_game(b,f,d,check):
    stats=bind(f,'jp_heap_statistics',None,P,P)
    def heap():
        total=I();largest=I();stats(C.byref(total),C.byref(largest));return total.value,largest.value
    baseline=heap();sync=bind(f,'jp_test_event_positions',I);count=bind(f,'jp_test_event_position_checks',I);counts=[]
    arrays=[(C.c_uint8*8).in_dll(f,'player_history_index'),(C.c_uint8*(256*8*12)).in_dll(f,'player_history_pos'),(C.c_uint8*(256*8*12)).in_dll(f,'player_history_ang'),(P*8).in_dll(f,'player_tasks'),(P*8).in_dll(f,'player_work')]
    prior=[bytes(x) for x in arrays]
    for repeat in range(3):
        code=sync();counts.append(count());check(code==0,'Original player lookup/position/history control fixture '+str(repeat)+' result '+str(code))
        check([bytes(x) for x in arrays]==prior and heap()==baseline,'Original controls restore all player/history bytes and heap '+str(repeat))
    motions=C.CDLL(b['motion_DLL']);action=None;get=bind(motions,'jp_motion_s_mot_entry',I,U,P)
    for i in range(bind(motions,'jp_motion_s_mot_count',U)()):
        e=Entry();assert get(i,C.byref(e))==0
        if e.name==b'sonic_updraft_action':action=e.data
    check(bool(action),'Native wait fixture uses genuine original Sonic action')
    skip=I.in_dll(f,'event_skipping');owed=I.in_dll(f,'skip_owed');shown=C.c_int8.in_dll(f,'messages_shown');phase=I.in_dll(f,'frame_step')
    saved=skip.value,owed.value,shown.value,phase.value
    check(bind(f,'jp_thread_bind_heap',I,P,P)(C.cast(f.jp_heap_allocate,P),C.cast(f.jp_heap_release,P))==0,'Actor controls borrow actual native thread heap')
    bind(f,'thread_init',None)();yield_thread=bind(f,'thread_yield',None)
    start=bind(f,'jp_test_event_controls_start',I,I,I,P);observe=bind(f,'jp_test_event_controls_observe',None,P)
    step=bind(f,'jp_test_event_controls_step',None);stop=bind(f,'jp_test_event_controls_stop',None);clear=bind(f,'jp_test_event_controls_clear',None)
    asset_snapshot=bind(f,'jp_event_assets_snapshot',I,P)
    def owners():
        x=AssetInfo();assert asset_snapshot(C.byref(x))==0;return x
    def observation():
        x=Observation();observe(C.byref(x));return x
    scenarios=[('path completion',0,0,0,3,False),('relative path completion',0,2,0,3,False),
        ('motion completion',1,0,0,4,False),('empty path wait',2,0,0,0,False),('empty motion wait',3,0,0,0,False),
        ('path cancellation',0,1,0,2,True),('motion cancellation',1,1,0,2,True),
        ('path skip',0,0,1,1,False),('motion skip',1,0,1,1,False)]
    runs=[]
    try:
        shown.value=0;phase.value=1
        for name,kind,flags,skipping,ticks,cancelling in scenarios:
            skip.value=skipping;owed.value=0;before=owners();check(not before.status and not before.actors,'Actor control case starts without retained tasks '+name)
            check(start(kind,flags,action)==1,'Original actor/queue/fiber created '+name)
            check(observation().phase==0,'Native script has not run before scheduler yield '+name)
            yield_thread();current=observation();check(current.phase==(2 if ticks==0 else 1),'Original wait enters correct immediate/yield state '+name)
            positions=[];phases=[current.phase]
            for tick in range(ticks):
                step();current=observation();positions.append(list(current.pos))
                if cancelling and tick==ticks-1:clear()
                yield_thread();current=observation();phases.append(current.phase)
                check(current.phase==(2 if tick==ticks-1 else 1),'Native original wait resumes on expected actor tick '+name+' '+str(tick+1))
            current=observation()
            if kind==0 and not skipping and not cancelling:
                origin=(10,20,30) if flags&2 else (0,0,0)
                expected=[[origin[j]+2*tick+j+1 for j in range(3)] for tick in range(3)]
                check(positions==expected and not current.paths and current.path_frame==0,'Original absolute/relative path positions and queue completion '+name)
            if kind==1 and not cancelling:
                state=owners();check(state.actors==1 and state.banks==2 and not state.status,'Original motion wait retains active or previous blend data '+name)
                check((current.motions,current.previous)==((1,0) if skipping else (0,1)),'Skip/completion preserves original queued/previous motion distinction '+name)
            if skipping:check((current.paths if kind==0 else current.motions)==1,'Original GCC skip returns with work still queued '+name)
            if cancelling:check(not current.paths and not current.motions and not current.previous,'Original queue clear releases wait condition '+name)
            stop();state=owners();check(not any((state.status,state.actors,state.banks,state.textures,state.orphans)) and heap()==baseline,'Actual actor destruction restores ownership and complete heap '+name)
            runs.append(dict(name=name,actor_ticks=ticks,script_phases=phases,positions=positions,ended_with_previous=bool(current.previous),skip_owed=owed.value))
    finally:
        bind(f,'thread_destroy_all',None)();stop();check(bind(f,'jp_scheduler_shutdown',I)()==0,'Actor control scheduler releases its borrowed root')
        skip.value,owed.value,shown.value,phase.value=saved
    check(heap()==baseline and [bytes(x) for x in arrays]==prior,'Actor controls restore complete heap and player/history state')
    (d/'event_controls.json').write_text(json.dumps(dict(status='original_script_lookup_position_paths_and_native_fiber_waits_verified',position_checks=counts,
        cases=runs,actual_native_fibers=True,actual_original_actor_steps=True,original_GCC_skip_branches=True,
        motion_sources_automatically_retained=True,path_source_lifetime='Static native test module remains loaded; no automatic dynamic path owner added.',
        original_player_callback_or_full_scene_verified=False,playable=False,overall_completion_percent=10,
        verifier_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()),indent=2)+'\n')
