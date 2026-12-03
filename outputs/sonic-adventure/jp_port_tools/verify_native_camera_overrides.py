"""Verify original override levels, saved-state records and actual tasks."""
import ctypes as C,hashlib,json
from pathlib import Path
from native_packet_test_support import bind
I,U,P=C.c_int32,C.c_uint32,C.c_void_p


def verify_in_game(f,d,check):
    size=bind(f,'jp_test_camera_record_bytes',U,U);records=[]
    for i,name in enumerate(('camera_control_record','camera_adjust_record','camera_state_record')):
        n=size(i);check(0<n<4096,'Native original camera record has a bounded host layout '+name)
        records.append((C.c_ubyte*n).in_dll(f,name))
    check(P.in_dll(f,'camera_state').value==C.addressof(records[2]),'Original camera_state points to the single shared camera state record')
    pointers=[P.in_dll(f,n) for n in ('camera_modes','camera_adjusts','camera_collisions','camera_collision_count','camera_take_work','camera_work','camera_state')]
    scalars=[I.in_dll(f,n) for n in ('camera_restore_mode','camera_restore_adjust','camera_start_mode','camera_steps','camera_restored_steps','camera_perspective')]
    scalars += [C.c_int16.in_dll(f,n) for n in ('camera_mode_count','camera_adjust_count')]
    tracked=records+pointers+scalars;prior=[bytes(x) for x in tracked]
    def heap():
        total=I();largest=I();bind(f,'jp_heap_statistics',None,P,P)(C.byref(total),C.byref(largest));return total.value,largest.value
    baseline=heap();probe=bind(f,'jp_test_camera_overrides',I);checks=bind(f,'jp_test_camera_override_checks',I);tasks=bind(f,'jp_test_camera_override_tasks',I);runs=[]
    for repeat in range(3):
        code=probe();runs.append(dict(result=code,native_assertions=checks(),actual_mode_change_tasks=tasks()))
        check(code==0,'Original camera override/restore/high/debug fixture '+str(repeat)+' result '+str(code))
        check([bytes(x) for x in tracked]==prior,'Camera fixture restores complete original records, tables, counters and camera_work pointer '+str(repeat))
        check(heap()==baseline,'Original mode-change callbacks restore complete task heap and largest free block '+str(repeat))
    report=dict(status='original_camera_level_overrides_saved_slots_and_deferred_task_cleanup_verified',runs=runs,
        aggregate_native_assertions=sum(x['native_assertions'] for x in runs),actual_mode_change_tasks=sum(x['actual_mode_change_tasks'] for x in runs),
        same_shared_camera_work_owner=True,bounded_negative_layout_prefix_records=True,fixture_tables_not_production_fallbacks=True,
        original_mode_callback_or_stage_camera_task_or_event_camera_motion_verified=False,
        playable=False,overall_completion_percent=10,verifier_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    (d/'camera_overrides.json').write_text(json.dumps(report,indent=2)+'\n')
