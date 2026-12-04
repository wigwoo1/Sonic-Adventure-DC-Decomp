"""Run the real scheduled camera with bounded player/layout/water fixtures.

Uses the real heap, scheduler, mode/adjust callbacks, view/light, collision
world and SDK packet writers. This is integration evidence, not a game boot.
"""
import argparse,ctypes as C,faulthandler,hashlib,json,math,struct
from pathlib import Path
from native_packet_test_support import bind
from native_task_test_support import Task,Work,Matrix
from verify_native_camera_dispatcher import Control
from verify_native_model_heights import Mesh,Model,Object
P,I,U,F=C.c_void_p,C.c_int32,C.c_uint32,C.c_float
class Mode(C.Structure):
    _fields_=[('step',P),('level',C.c_int8),('kind',C.c_int8),('unknown',C.c_uint8*2),('pickable',I),('editor',P)]

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','output'):ap.add_argument('--'+n,type=Path,required=True)
    ap.add_argument('--camera-build',type=Path)
    ap.add_argument('--owned-camera-build',type=Path)
    ap.add_argument('--production-world-remove',action='store_true')
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve()
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    fault=(d/'native_fault.txt').open('w');faulthandler.enable(file=fault,all_threads=True)
    b=json.loads((a.build/'verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    camera_build=a.camera_build or a.build;camera_receipt=json.loads((camera_build/'verification.json').read_bytes())
    assert not camera_receipt['missing']
    assert sha(r/'outputs/sonic-adventure/jp_port_tools/build_native_camera_task.py')==camera_receipt['authored_builder_sha256']
    camera_object=camera_build.resolve()/'camera_task.obj';assert sha(camera_object)==camera_receipt['object_sha256']
    if a.owned_camera_build:
        owned=json.loads((a.owned_camera_build/'verification.json').read_bytes())
        assert owned['prior_camera_receipt_sha256']==sha(camera_build/'verification.json')
        assert owned['reused_qualified_source_sha256']==camera_receipt['generated_source_sha256']['native.c']
        owned_object=a.owned_camera_build.resolve()/'camera_task.obj'
        assert sha(owned_object)==owned['object_sha256']==b['kept_objects_sha256'][str(owned_object)]
    elif a.camera_build:assert b['kept_objects_sha256'][str(camera_object)]==camera_receipt['object_sha256']
    f=C.CDLL(b['frames_DLL']);labels=[];observations=[]
    def check(ok,label):
        assert ok,label;labels.append(label)
        (d/'progress.json').write_text(json.dumps(dict(checks=len(labels),last=label),indent=2)+'\n')
    def call(n,result,*types):return bind(f,n,result,*types)
    reset_heap=call('jp_heap_reset',None);task_init=call('task_init',None)
    create=call('task_create',P,C.c_uint16,I,P);destroy=call('task_destroy',None,P)
    step=call('task_step_level',None,I);draw=call('task_draw_level',None,I)
    stats=call('jp_heap_statistics',None,P,P)
    def heap():
        total=I();largest=I();stats(C.byref(total),C.byref(largest));return total.value,largest.value
    initqueue=call('jp_queue_initialize',I,C.c_size_t);resetqueue=call('jp_queue_reset_frame',I)
    used=call('jp_queue_committed_bytes',C.c_size_t,U);data=call('jp_queue_data',P,U);status=call('jp_queue_status',I)
    load=call('jp_camera_area_import',I,U,P,C.c_size_t);clear=call('jp_camera_areas_clear',None)
    makecamera=call('camera_create',None);change=call('camera_change_act',None,C.c_int16)
    enabled=call('camera_collisions_enabled',I);disable=call('camera_disable_collisions',None);enable=call('camera_enable_collisions',None)
    worldadd=call('world_add',None,I,P,P);collect=call('world_collect_all',None)
    players=(P*8).in_dll(f,'player_work');camera=P.in_dll(f,'camera_work');control=Control.in_dll(f,'camera_control_record')
    stage=C.c_int16.in_dll(f,'stage_current');act=C.c_int16.in_dll(f,'act_current')
    dry=I.in_dll(f,'camera_in_dry_box');ticks=U.in_dll(f,'camera_steps');restored=U.in_dll(f,'camera_restored_steps')
    step_count=I.in_dll(f,'camera_step_count');adjust=(C.c_ubyte*24).in_dll(f,'camera_adjust_record')
    stack=(Matrix*64)();call('njInitMatrix',None,P,I,I)(stack,64,0)
    stack_depth=I.in_dll(f,'_stack_size_').value
    stack_pointer=P.in_dll(f,'_nj_current_matrix_ptr_').value
    identity=struct.pack('<16f',*[1. if i%5==0 else 0. for i in range(16)])
    C.memmove(call('jp_ninja_current_matrix_storage',P)(),identity,64)
    view=(C.c_ubyte*120).in_dll(f,'view')
    # Same canonical view representation as the separately qualified view
    # provider. No dependency callbacks are replaced to make the task run.
    pose=bytearray(120);pose[:64]=identity
    struct.pack_into('<6fi6fi',pose,64,0,0,0,0,0,-1,0,0,0,0,0,0,-1,0x10);C.memmove(view,bytes(pose),120)
    (F*5).in_dll(f,'_nj_screen_')[:]=[500.,640.,480.,320.,240.]
    for n in ('_nj_scr_aspect_x_','_nj_scr_aspect_y_','port_draw_aspect'):F.in_dll(f,n).value=1.
    F.in_dll(f,'_nj_near_clip_').value=-1.;F.in_dll(f,'_nj_far_clip_').value=-10000.
    call('jp_test_camera_light_seed',None,I,I,P)(0,0,(F*6)(.8,1.,.25,.75,.5,1.))
    check(C.sizeof(Task)==96 and C.sizeof(Work)==88,'Fixture ABI matches previously qualified native task records')
    reset_heap();task_init();baseline=heap();check(baseline==(196576,196576),'Actual task pool consumes the expected heap bytes')
    check(initqueue(16<<20)==0,'Actual native graphics queue initialized')
    player=Work();player.pos.x=3.;player.pos.y=0.;player.pos.z=7.;player.flags=1;players[0]=C.addressof(player)
    stage.value=1;act.value=0
    fixture=bytearray(128);struct.pack_into('<i',fixture,0,1);fixture[64]=28 # original FIXED mode
    for area in (0,1):
        blob=C.create_string_buffer(bytes(fixture),len(fixture));check(load(area,blob,len(fixture))==0,'Bounded native fixture area imported '+str(area))
    override=(C.c_ubyte*36).in_dll(f,'camera_override_view')
    struct.pack_into('<hh7fi',override,0,0,0,0.,20.,50.,0.,5.,0.,50.,0)
    anchor=create(0,0,None);check(bool(anchor),'Actual level-zero anchor allocated')
    makecamera();camera_task=Task.from_address(anchor).prev
    check(camera_task and camera_task!=anchor,'Camera factory schedules a new level-zero task')
    t=Task.from_address(camera_task);work=Work.from_address(t.work)
    check(t.step==C.cast(f.camera_task_step,P).value and t.draw==C.cast(f.camera_task_draw,P).value and
          t.destructor==C.cast(f.camera_task_destroy,P).value,'Factory installs original task callbacks')
    # This original callback is local to its compiled mode translation unit;
    # compare its real table pointer rather than requiring a new public export.
    mode_table=P.in_dll(f,'camera_modes').value
    check(work.mode==0 and control.mode==28 and control.step==Mode.from_address(mode_table+28*C.sizeof(Mode)).step,
          'Factory selects original fixed mode without replacing its callback')
    check(control.adjust_step and not camera.value,'Factory leaves work binding to the first scheduled step')
    print('factory ready',flush=True)
    disable();check(enabled()==0,'Collision toggle disabled')
    step(0);check(camera.value==t.work and work.mode==1 and enabled()==1,'INIT binds actual task work and reenables collisions')
    check(ticks.value==1 and restored.value==1,'INIT counts one camera step')
    check(resetqueue()==0,'Reset before START');step(0)
    check(work.mode==2 and t.draw==C.cast(f.camera_task_draw_tint,P).value,'START runs original mode/view and installs tint draw callback')
    check((work.pos.x,work.pos.y,work.pos.z)==(0.,20.,50.) and ticks.value==1,'START fixed mode produces expected camera pose and restarts counter')
    print('START passed',flush=True)
    first=step_count.value
    for i in range(72):
        check(resetqueue()==0,'Reset RUN queue '+str(i));step(0);draw(0)
        check(work.mode==2 and camera.value==t.work and control.mode==28,'RUN retains original scheduled mode '+str(i))
        check(all(math.isfinite(v) for v in (work.pos.x,work.pos.y,work.pos.z)) and
              (work.pos.x,work.pos.y,work.pos.z)==(0.,20.,50.),'RUN finite expected pose '+str(i))
        check(status()==0 and all(used(j)==0 for j in range(5)),'Dry empty world emits no tint '+str(i))
        check(step_count.value==first+i+1,'RUN counter increments once '+str(i))
    check(ticks.value==73 and I.from_buffer(adjust,20).value==0,'Original still-camera settling resets the no-adjust counter')
    struct.pack_into('<f',override,4,1.);step(0)
    check(work.pos.x==1. and ticks.value==74 and I.from_buffer(adjust,20).value==1,
          'Moving camera retains one real adjustment step after the 60-step gate')
    struct.pack_into('<f',override,4,0.)
    check(I.in_dll(f,'camera_player_still').value==1,'RUN observes stationary grounded player through real tracking helper')
    check(I.in_dll(f,'_stack_size_').value==stack_depth and P.in_dll(f,'_nj_current_matrix_ptr_').value==stack_pointer,
          'Full step/draw paths balance the matrix stack')
    print('72 RUN steps passed',flush=True)
    change(1);check(C.c_int16.in_dll(f,'camera_act').value==1 and control.mode==28 and ticks.value==0,'Actual camera act change rebinds the second imported area')
    # Real world registration and height queries exercise the complete tint
    # path. Geometry is authored fixture data, never a published retail asset.
    points=(F*12)(-100,30,-100,-100,30,100,100,30,-100,100,30,100)
    indices=(C.c_uint16*6)(0,1,2,1,3,2);mesh=Mesh();mesh.count=2;mesh.indices=C.addressof(indices)
    model=Model();model.points=C.addressof(points);model.point_count=4;model.meshes=C.addressof(mesh);model.mesh_count=1;model.radius=200.
    obj=Object();obj.flags=7;obj.model=C.addressof(model);obj.scale[:]=[1.,1.,1.]
    owner_work=Work();owner=Task();owner.work=C.addressof(owner_work)
    owner_address=create(2,7,None) if a.production_world_remove else C.addressof(owner)
    check(bool(owner_address),'Water fixture owner is live before registration')
    worldadd(2,owner_address,C.byref(obj));collect()
    check(C.c_int16.in_dll(f,'world_count').value==1,'Real world collector exposes registered water geometry')
    water_sizes=[]
    for i in range(4):
        check(resetqueue()==0,'Reset water queue '+str(i));draw(0)
        check(status()==0 and used(1)==320 and all(used(j)==0 for j in (0,2,3,4)),
              'Tint emits exactly one line and one four-vertex quad '+str(i))
        raw=C.string_at(data(1),320);water_sizes.append(len(raw))
        # Two headers and eight vertices; the formerly overflowing call
        # contributes exactly four, all with its two supplied colors.
        for offset in (32,64,96,128):check(struct.unpack_from('<I',raw,offset+24)[0]==0xff88,'Line reads only the two supplied tint colors')
        check(struct.unpack_from('<I',raw,128)[0]==0xf0000000,'Line ends after its fourth vertex')
        check(I.in_dll(f,'_stack_size_').value==stack_depth and P.in_dll(f,'_nj_current_matrix_ptr_').value==stack_pointer,
              'Water tint restores matrix stack depth and pointer')
        observations.append(dict(draw=i,bytes=320,queue_sha256=hashlib.sha256(raw).hexdigest()))
    dry.value=1;check(resetqueue()==0,'Reset dry-box queue');draw(0)
    check(dry.value==0 and used(1)==0,'Original dry-box flag is consumed and suppresses tint')
    if a.production_world_remove:
        call('world_remove',None,P,P)(owner_address,C.byref(obj));collect()
        check(C.c_int16.in_dll(f,'world_count').value==0,'Original removal and recollection retire the water registration')
        destroy(owner_address)
        check(heap()[0]<baseline[0],'Camera remains allocated after its water owner is safely freed')
    # Older builds lack world_remove. In that mode the borrowed stack fixture
    # stays live until this isolated process ends; no removal is claimed.
    destroy(camera_task);check(not camera.value and Task.from_address(anchor).prev is None,'Original destructor clears camera borrower and scheduler link')
    destroy(anchor);clear();check(heap()==baseline,'All scheduled camera work returns to the heap')
    check(not P.in_dll(f,'camera_collisions').value and not P.in_dll(f,'camera_collision_count').value,'Area release retires camera layout borrowers')
    call('jp_queue_shutdown',None)();players[0]=None
    for p,h in b['kept_objects_sha256'].items():check(sha(p)==h,'Preserved object '+Path(p).name)
    result=dict(status='PASS_SCOPED_REAL_CAMERA_TASK_LIFECYCLE',checks=len(labels),scheduled_run_steps=73,
        real_scheduler_used=True,real_heap_used=True,production_callbacks_replaced=False,
        authored_player_layout_water_fixtures=True,retail_stage_loaded=False,water_draws=observations,production_world_remove_tested=a.production_world_remove,
        borrowed_water_fixture_lifetime='retired by original world_remove and recollected before freeing actual heap/task owner' if a.production_world_remove else 'isolated verifier process; owner and geometry retained until exit',
        original_tint_count_fixed=camera_receipt['native_tint_line_count_repair'],frames_DLL_sha256=b['frames_DLL_sha256'],
        camera_build_receipt_sha256=sha(camera_build/'verification.json'),
        build_receipt_sha256=sha(a.build/'verification.json'),verifier_sha256=sha(__file__),
        original_instruction_comparisons=0,rendered_gameplay_verified=False,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(dict(status=result['status'],checks=len(labels))))

if __name__=='__main__':main()
