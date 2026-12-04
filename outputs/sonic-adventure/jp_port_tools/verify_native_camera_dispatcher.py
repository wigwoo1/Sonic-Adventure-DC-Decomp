"""Scoped control-flow checks of the real camera dispatcher with fixture callbacks."""
import argparse,ctypes as C,hashlib,json,os,struct
from pathlib import Path
from native_packet_test_support import bind
P,I,U=C.c_void_p,C.c_int32,C.c_uint32
class Control(C.Structure):
    _fields_=[('changed',I),('collision',C.c_int16),('mode',C.c_int8),('type',C.c_int8),('level',C.c_int8),('adjust',C.c_int8),('unknown',C.c_uint8),('flags',C.c_int8),('step',P),('adjust_step',P),('steps',I)]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    b=json.loads((a.build/'verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    directory=os.add_dll_directory(str(Path(b['frames_DLL']).parent));lib=C.CDLL(b['frames_DLL']);run=bind(lib,'camera_run_mode',None,P)
    control=Control.in_dll(lib,'camera_control_record');cp=C.addressof(control)
    state=P.in_dll(lib,'camera_state').value
    def address(n):return C.addressof((C.c_ubyte*1).in_dll(lib,n))
    view=address('camera_step_view');override=address('camera_override_view');last=address('camera_last_record');adjust=address('camera_adjust_record');editor=address('cam_edited')
    collisions=P.in_dll(lib,'camera_collisions');steps=U.in_dll(lib,'camera_steps')
    regions=[(cp,224),(state,84),(view,36),(override,36),(last,88),(adjust,24),(editor,64)]
    saved=[(p,C.string_at(p,n)) for p,n in regions];oldcollisions=collisions.value;oldsteps=steps.value
    checks=0;cases=0;events=[]
    def check(ok,label):
        nonlocal checks
        assert ok,label;checks+=1
    mode_proto=C.CFUNCTYPE(None,P);adjust_proto=C.CFUNCTYPE(None,P,P,P)
    @mode_proto
    def mode(v):
        events.append(('mode',C.string_at(v,36),C.string_at(state+12,12)))
    @adjust_proto
    def adjustment(w,l,a):events.append(('adjust',C.string_at(l,88),a))
    work=C.create_string_buffer(b'\x5c'*88,88);struct.pack_into('<3f',work,44,1.,2.,3.)
    original=bytes(work)
    collision=C.create_string_buffer(bytes(64),64)
    struct.pack_into('<HH6ff',collision,32,123,456,7.,8.,9.,10.,11.,12.,99.)
    override_bytes=struct.pack('<hh7fi',-11,22,1.,2.,3.,4.,5.,6.,77.,1234)
    try:
        check(Control.step.offset==16 and Control.adjust_step.offset==24 and Control.steps.offset==32,'Native shared control prefix ABI')
        for source in ('given','collision','editor'):
          for waiting in (0,1):
           for mode_steps in (0,1):
            for total in (60,61):
                events.clear();C.memset(cp,0,224);C.memset(state,0,84);C.memset(view,0x7b,36);C.memset(adjust,0,24)
                C.memmove(override,override_bytes,36);C.memmove(editor,collision,64);collisions.value=C.addressof(collision)
                control.level=5 if source=='editor' else 0;control.flags=(2 if source=='given' else 0)|waiting
                control.collision=0;control.type=0;control.steps=mode_steps
                control.step=C.cast(mode,P).value;control.adjust_step=C.cast(adjustment,P).value;steps.value=total
                C.memmove(last,b'\xa5'*88,88);run(work)
                expected_adjust=total>60 and (mode_steps!=0 or waiting==0)
                check([v[0] for v in events]==(['mode','adjust'] if expected_adjust else ['mode']),'Original mode/adjust order and 60-step wait boundary')
                seen=events[0][1]
                if source=='given':expected=override_bytes[:32]+struct.pack('<i',mode_steps)
                else:
                    expected=struct.pack('<HH6f',123,456,10.,11.,12.,7.,8.,9.)
                    expected+=(b'\x7b'*8 if source=='editor' else struct.pack('<fi',99.,mode_steps))
                check(seen==expected,'Complete original view selection/copy including retained editor distance/steps')
                check(events[0][2]==struct.pack('<3f',1.,2.,3.),'Dispatcher seeds camera position before mode callback')
                check(C.string_at(last,88)==original and bytes(work)==original,'Original full task copy and BY_STEP preservation')
                check(struct.unpack('<i',C.string_at(adjust+20,4))[0]==int(expected_adjust),'Adjustment record step increments exactly when called')
                if expected_adjust:check(events[1][1]==original and events[1][2]==adjust,'Adjustment receives real saved work and shared adjust owner')
                cases+=1
        for kind,name in ((1,'camera_place_from_target'),(2,'camera_place_look_at'),(3,'camera_place_at_angles')):
            seed=bytearray(84);struct.pack_into('<7f3i',seed,8,30.,1.,2.,3.,4.,5.,6.,1000,2000,3000)
            expected_work=C.create_string_buffer(original,88);C.memmove(state,bytes(seed),84)
            bind(lib,name,None,P)(expected_work);expected_state=C.string_at(state,84)
            C.memmove(state,bytes(seed),84);C.memmove(work,original,88);events.clear()
            control.type=kind;control.level=0;control.flags=2;control.steps=0;steps.value=0
            run(work)
            check(bytes(work)==bytes(expected_work) and C.string_at(state,84)==expected_state,'Dispatcher routes through actual placement provider '+name)
            check(len(events)==1 and C.string_at(last,88)==original,'Placement follows one mode call with original work saved')
        C.memmove(work,original,88)
        # A null original mode callback returns before copying any work/state.
        control.step=None;before=[C.string_at(p,n) for p,n in regions];events.clear();run(work)
        check(before==[C.string_at(p,n) for p,n in regions] and not events,'Null mode early exit preserves all shared records')
    finally:
        for p,raw in saved:C.memmove(p,raw,len(raw))
        collisions.value=oldcollisions;steps.value=oldsteps
    for p,h in b['kept_objects_sha256'].items():check(sha(p)==h,'Preserved baseline object '+Path(p).name)
    report=dict(status='PASS_SCOPED_ORIGINAL_NATIVE_MODE_DISPATCH',checks=checks,dispatch_cases=cases,actual_placement_routes_checked=3,
        fixture_callbacks_used=True,production_mode_callbacks_replaced=False,full_camera_task_started=False,
        original_instruction_comparisons=0,frames_DLL_sha256=b['frames_DLL_sha256'],build_receipt_sha256=sha(a.build/'verification.json'),verifier_sha256=sha(__file__),
        playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(dict(status=report['status'],checks=checks,cases=cases)));directory.close()
if __name__=='__main__':main()
