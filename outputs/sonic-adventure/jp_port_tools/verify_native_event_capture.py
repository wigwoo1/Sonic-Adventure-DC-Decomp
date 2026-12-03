"""Late event faults must not validate partial recordings or destroy old frames."""
import ctypes as C,hashlib,json
from native_packet_test_support import bind
from verify_native_event_assets import Info as AssetInfo
I,U,Q,P,S=C.c_int32,C.c_uint32,C.c_uint64,C.c_void_p,C.c_size_t


class Info(C.Structure):
    _fields_=[(n,Q) for n in ('rejections','resets','failure_checkpoint')]+[(n,U) for n in ('tainted','reserved')]


def verify_recording(f,d,check,mode,action,list_pointer,redraw):
    submit=bind(f,'jp_frames_submit',I,P);snapshot=bind(f,'jp_event_capture_snapshot',I,P)
    asset_snapshot=bind(f,'jp_event_assets_snapshot',I,P);clear=bind(f,'jp_event_assets_clear_error',I)
    frame_clear=bind(f,'jp_frames_clear_error',None);queue_clear=bind(f,'jp_queue_clear_error',None)
    reset=bind(f,'jp_queue_reset_frame',I);release=bind(f,'jp_frame_release',I,Q)
    live=bind(f,'jp_frames_live_count',U);pinned=bind(f,'jp_frames_pinned_bytes',S)
    queue_bytes=bind(f,'jp_queue_committed_bytes',S,U);queue_data=bind(f,'jp_queue_data',P,U)
    def state():
        value=Info();assert snapshot(C.byref(value))==0;return value
    def assets():
        value=AssetInfo();assert asset_snapshot(C.byref(value))==0;return value
    def recording():return [C.string_at(queue_data(i),queue_bytes(i)) if queue_bytes(i) else b'' for i in range(5)]
    held=Q();view=bind(f,'jp_frame_list',P,Q,U,P)
    def held_digest():
        h=hashlib.sha256()
        for i in range(5):
            n=S();pointer=view(held.value,i,C.byref(n));assert pointer or not n.value
            h.update(n.value.to_bytes(8,'little'));h.update(C.string_at(pointer,n.value) if n.value else b'')
        return h.hexdigest()
    name=('sticky error and failed reset','orphan and collected recovery','error cleared before first capture')[mode]
    check(C.sizeof(Info)==32 and live()==0,'Event capture case starts without earlier frame ownership '+name)
    check(submit(C.byref(held))==0 and bool(held.value) and live()==1,'Retain an actual complete Sonic frame before later script failure '+name)
    digest=held_digest();redraw();prefix=recording();initial=state();initial_assets=assets();events=[]
    check(sum(map(len,prefix))>0 and pinned()>688,'Late script failure follows real textured actor geometry '+name)
    rc=bind(f,'jp_test_event_capture_failure',I,U,P,P)(1 if mode==1 else 0,action,list_pointer)
    check(rc==(7 if mode==1 else 5) and assets().failed==initial_assets.failed+1,'Actual script/task owner records the intended late failure '+name)
    if mode==2:check(clear()==0 and not assets().status,'Clear script error before the first capture attempt')
    def rejects(label,expected_recording=None):
        sentinel=Q(0x7a6b5c4d3e2f1908);before=state().rejections
        check(submit(C.byref(sentinel))==2 and sentinel.value==0x7a6b5c4d3e2f1908,'Event capture rejects without changing caller ID '+label)
        current=state();check(current.tainted==1 and current.rejections==before+1,'Rejected event recording remains latched '+label)
        check(live()==1 and held_digest()==digest,'Earlier complete frame remains intact and owned '+label)
        if expected_recording is not None:check(recording()==expected_recording,'Rejected capture preserves all recording bytes '+label)
        events.append(label)
    rejects(name,prefix)
    check(clear()==0,'Clear event error for explicit recovery '+name);frame_clear()
    if mode==0:
        rejects('cleared errors do not validate a partial recording',prefix);frame_clear();queue_clear()
        start=bind(f,'njStartVertexNonTexOpaque',P);check(bool(start()),'Open a real queue batch while the rejected recording remains latched')
        resets=state().resets
        check(reset()==2 and state().resets==resets and state().tainted==1,'Failed full reset cannot acknowledge a partial recording')
        queue_clear();check(bind(f,'jp_queue_discard_active',I)()==0,'Abort only the newly opened batch');frame_clear()
        rejects('batch abort does not retire the earlier recording',prefix)
    elif mode==1:
        check(assets().orphans==1 and assets().status==0,'Clearing an event error retains the unreleased texture orphan')
        queue_clear();check(reset()==0 and state().tainted==0 and state().failure_checkpoint==assets().failed,'Successful reset establishes checkpoint but does not collect orphan')
        frame_clear();rejects('uncollected orphan blocks an otherwise fresh recording',[b'']*5)
        bind(f,'jp_textures_clear_error',None)();check(bind(f,'jp_event_assets_collect',I)()==0 and clear()==0 and not assets().orphans,'Recover real texture provider and collect the owned orphan')
        frame_clear();rejects('orphan collection does not silently validate its rejected recording',[b'']*5)
    else:
        rejects('historical failure remains rejected after another explicit error clear',prefix)
    queue_clear();check(reset()==0,'Successfully retire rejected recording '+name);frame_clear();check(clear()==0,'Finish explicit event error recovery '+name)
    final=state();check(not final.tainted and final.failure_checkpoint==assets().failed and not any(map(len,recording())),
        'Only full successful recording retirement establishes a clean checkpoint '+name)
    check(live()==1 and held_digest()==digest,'Full queue retirement preserves the earlier owned frame '+name)
    check(release(held.value)==0 and live()==0 and pinned()==0 and bind(f,'jp_frames_orphaned_bytes',S)()==0,'Release earlier frame after rejected recording retirement '+name)
    redraw();check(not state().tainted and not assets().status,'Original actor redraw is eligible for normal GPU submission '+name)
    report_path=d/'event_capture_guard.json'
    report=json.loads(report_path.read_bytes()) if report_path.exists() else dict(cases=[],playable=False,overall_completion_percent=10)
    report['cases'].append(dict(kind=name,recorded_bytes=[len(x) for x in prefix],prior_frame_lists_sha256=digest,
        rejection_checks=events,failed_before=initial_assets.failed,failed_after=assets().failed,
        previous_frame_preserved=True,output_id_preserved=True,recording_explicitly_retired=True,
        capture_before={n:getattr(initial,n) for n,_ in Info._fields_},capture_after={n:getattr(final,n) for n,_ in Info._fields_}))
    report_path.write_text(json.dumps(report,indent=2)+'\n')


def verify_terminal(f,present,d,check):
    """Actual kmRender terminal propagation; call after all normal presents.

    A diagnostic fatal observer records the real native notification. The
    caller must keep it alive until the normal parent shutdown drains Present.
    This does not qualify the original game's fatal UI or automatic recovery.
    """
    from native_present_test_support import Info as PresentInfo
    class Callbacks(C.Structure):
        _fields_=[('eov',Q),('fatal',Q),('last_fatal',U),('reserved',U)]
    present_snapshot=bind(present,'jp_present_snapshot',I,P)
    callbacks=bind(present,'jp_present_callback_snapshot',I,P)
    before=PresentInfo();before_calls=Callbacks()
    check(present_snapshot(C.byref(before))==0 and callbacks(C.byref(before_calls))==0 and before.status==0 and not before.frame and not before.job,
        'Actual presentation owner is healthy and idle before terminal event test')
    observed=[];Callback=C.CFUNCTYPE(None,P)
    @Callback
    def fatal(code):observed.append(code)
    check(bind(present,'kmfSetFatalErrorCallback',U,P)(C.cast(fatal,P))==0,'Install diagnostic observer for actual native fatal notification')
    check(bind(f,'jp_test_event_capture_failure',I,U,P,P)(0,None,None)==5,'Inject actual script asset failure before native kmRender')
    check(bind(present,'kmRender',U)()!=0,'Actual kmRender propagates event capture rejection')
    after=PresentInfo();after_calls=Callbacks()
    check(present_snapshot(C.byref(after))==0 and after.status==5 and not after.frame and not after.job,
        'Terminal presenter retains no fabricated captured frame or GPU job')
    check(after.submissions==before.submissions and after.presentations==before.presentations and callbacks(C.byref(after_calls))==0 and after_calls.eov==before_calls.eov,
        'Rejected scene produces no native GPU submission, presentation or EOV callback')
    check(observed==[0x10005] and after_calls.fatal==before_calls.fatal+1 and after_calls.last_fatal==0x10005,
        'Actual fatal observer receives native frame-failure code exactly once')
    check(bind(present,'kmRender',U)()!=0 and bind(present,'jp_present_poll',I)()==5 and observed==[0x10005],
        'Repeated native render/poll preserve terminal error without duplicate fatal dispatch')
    check(bind(f,'jp_queue_reset_frame',I)()==0,'Retire caller-owned recording before terminal parent shutdown')
    bind(f,'jp_frames_clear_error',None)();check(bind(f,'jp_event_assets_clear_error',I)()==0,'Clear producer errors for orderly owner shutdown')
    (d/'event_capture_present_terminal.json').write_text(json.dumps(dict(
        actual_kmRender_executed=True,presenter_status=5,fatal_code=0x10005,fatal_dispatches=len(observed),
        frame_or_GPU_job_created=False,submission_count_unchanged=True,present_count_unchanged=True,
        EOV_count_unchanged=True,diagnostic_fatal_observer=True,original_fatal_UI_verified=False,
        automatic_terminal_recovery_verified=False,parent_shutdown_requires_successful_outer_result=True,
        playable=False,overall_completion_percent=10),indent=2)+'\n')
    return fatal
