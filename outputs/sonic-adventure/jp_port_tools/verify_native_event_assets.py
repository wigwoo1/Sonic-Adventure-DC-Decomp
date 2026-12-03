"""Exercise original script actor queues with real retained source/texture data."""
import ctypes as C,hashlib,json,threading
from pathlib import Path
from native_packet_test_support import bind
from verify_native_motion_data import Entry

I,U,Q,P=C.c_int32,C.c_uint32,C.c_uint64,C.c_void_p


class Info(C.Structure):
    _fields_=[(n,Q) for n in ('enqueues','clears','failed')]+[(n,U) for n in ('status','native_error','actors','banks','textures','orphans')]


def verify_in_game(b,f,d,check):
    motions=C.CDLL(b['motion_DLL']);snapshot=bind(f,'jp_event_assets_snapshot',I,P)
    def info():
        v=Info();assert snapshot(C.byref(v))==0;return v
    def heap():
        total=I();largest=I();bind(f,'jp_heap_statistics',None,P,P)(C.byref(total),C.byref(largest));return total.value,largest.value
    check(C.sizeof(Info)==48,'Event asset ownership diagnostic ABI')
    check(bind(f,'get_character',I)()==0,'Original event asset tests use actual current Sonic')
    check(bind(f,'jp_character_switch',I,I)(0)==0,'Original character switch establishes the game-owned Sonic texture reference')
    entry=bind(motions,'jp_motion_s_mot_entry',I,U,P);action=None
    for i in range(bind(motions,'jp_motion_s_mot_count',U)()):
        e=Entry();assert entry(i,C.byref(e))==0
        if e.name==b'sonic_updraft_action':action=e
    check(action is not None and action.kind==5,'Original updraft action descriptor found in actual source registry')
    listing=P();check(bind(f,'jp_character_textures_list',I,U,U,P)(0,0,C.byref(listing))==0,'Actual loaded Sonic texture list available')
    probe=bind(f,'jp_test_event_asset_lifetimes',I,P,P);count=bind(f,'jp_test_event_asset_checks',I)
    baseline=heap();runs=[];starting=info()
    for repeat in range(3):
        code=probe(action.data,listing);observed=info();runs.append(dict(result=code,checks=count(),counters={n:getattr(observed,n) for n,_ in Info._fields_}))
        (d/'event_asset_progress.json').write_text(json.dumps(runs,indent=2)+'\n')
        check(code==0,'Original script actor ownership/blend/destruction/error/capacity fixture '+str(repeat)+' result '+str(code))
        check(observed.enqueues-starting.enqueues==262*(repeat+1),'Exactly 262 successful original script enqueues per fixture '+str(repeat))
        check(not any((observed.status,observed.actors,observed.banks,observed.textures,observed.orphans)),'All automatic task assets retired after fixture '+str(repeat))
        check(heap()==baseline,'Original script queue cleanup restores full heap and largest free block '+str(repeat))
    before=bytes(info());sentinel=Info();C.memset(C.byref(sentinel),0xa5,C.sizeof(sentinel));prior=bytes(sentinel);foreign=[]
    action_call=bind(f,'event_play_action',None,P,P,P,C.c_float,I,I)
    motion_call=bind(f,'event_play_motion',None,P,P,P,P,C.c_float,I,I)
    def other():
        # The thread guard must run before these deliberately invalid pointers.
        action_call(1,1,1,1,0,0);motion_call(1,1,1,1,1,0,0)
        bind(f,'event_motions_clear',None,P)(1)
        foreign.extend((snapshot(C.byref(sentinel)),bind(f,'jp_event_assets_collect',I)(),bind(f,'jp_event_assets_clear_error',I)()))
    t=threading.Thread(target=other);t.start();t.join()
    check(foreign==[3,3,3] and bytes(sentinel)==prior and bytes(info())==before,'Foreign thread cannot dereference arguments or mutate queue ownership/output')
    check(bind(f,'jp_character_switch_retire',I)()==0,'Retire the game character reference established for event ownership tests')
    report=dict(status='original_script_actor_queues_blending_and_deferred_destruction_with_owned_sources_verified',runs=runs,
        aggregate_native_assertions=sum(x['checks'] for x in runs),automatic_asset_enqueues=info().enqueues-starting.enqueues,
        original_source_descriptor_copied_by_value=True,shared_motion_and_texture_leases=True,
        original_previous_blend_lifetime_verified=True,original_deferred_destruction_releases_assets=True,
        existing_heap_exhaustion_and_work_capacity_and_provider_error_recovery_verified=True,
        foreign_thread_rejection_verified=True,direct_low_level_enqueue_auto_retention=False,
        complete_scripted_scene_or_gameplay_verified=False,playable=False,overall_completion_percent=10,
        verifier_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    (d/'event_asset_lifetimes.json').write_text(json.dumps(report,indent=2)+'\n')
