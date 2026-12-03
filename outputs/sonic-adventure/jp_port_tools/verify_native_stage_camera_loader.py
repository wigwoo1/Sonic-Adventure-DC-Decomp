"""Real queue/PRS/camera-file loading, act switching, rollback and retirement."""
import argparse,ctypes as C,faulthandler,hashlib,json,os,struct,sys,threading,time
from pathlib import Path
from native_packet_test_support import bind
from native_clock_test_support import Clock
from verify_native_read_queue import Disc,Info
from verify_native_gdfs import Info as FSInfo
I,U,P,S=C.c_int32,C.c_uint32,C.c_void_p,C.c_size_t
class View(C.Structure):_fields_=[('data',P),('bytes',S)]

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','track','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    b=json.loads((a.build/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    for n,h in b['authored_source_sha256'].items():assert sha(r/n)==h,n
    for k in ('present_DLL','read_queue_DLL','GDFS_DLL'):assert sha(b[k])==b[k+'_sha256']
    sys.path.insert(0,str(r/'outputs/sonic-adventure'));from decompress_prs import decompress
    dirs=[os.add_dll_directory(p) for p in sorted({str(Path(v).parent) for v in b.values() if isinstance(v,str) and v.endswith('.dll')})]
    f=C.CDLL(b['frames_DLL']);fs=C.CDLL(b['GDFS_DLL']);queue=C.CDLL(b['read_queue_DLL']);clock=Clock(b['present_DLL'])
    fault=(d/'native_fault.txt').open('w');faulthandler.enable(file=fault,all_threads=True)
    labels=[];records=[];act_observations=[]
    def check(ok,label):
        assert ok,label;labels.append(label)
        (d/'progress.json').write_text(json.dumps(dict(checks=len(labels),last=label),indent=2)+'\n')
    def info():
        v=Info();assert bind(queue,'jp_read_queue_snapshot',I,P)(C.byref(v))==0;return v
    def fi():
        v=FSInfo();assert bind(fs,'jp_gdfs_snapshot',I,P)(C.byref(v))==0;return v
    open_=bind(f,'jp_stage_resources_open',I,I);close=bind(f,'jp_stage_resources_close',I);get=bind(f,'jp_stage_resources_get',I,U,P);select=bind(f,'jp_stage_resources_select_act',I,U)
    area_view=bind(f,'jp_camera_area_view',I,U,P,P);area_load=bind(f,'jp_camera_area_import',I,U,P,S);area_clear=bind(f,'jp_camera_areas_clear',None)
    count=P.in_dll(f,'camera_collision_count');collisions=P.in_dll(f,'camera_collisions');stage=C.c_int16.in_dll(f,'stage_current');act=C.c_int16.in_dll(f,'act_current')
    original_stage=(stage.value,act.value);sound=C.CDLL(b['game_sound_DLL']);stage_get=bind(sound,'stage_get_stage_act',C.c_uint16);previous_get=bind(sound,'stage_get_previous_stage_act',C.c_uint16)
    disc=Disc(a.track);files=disc.files();expected=[]
    for name in b['stage_camera_loader_build']['retained_file_schedule']:
        fad,size,directory=files[name];check(not directory and 0<size<=8<<20,'Bounded real file '+name)
        raw=disc.sectors(fad,(size+2047)//2048)[:size];data=decompress(raw)[0] if name.endswith('.PRS') else raw
        expected.append(data);records.append(dict(name=name,file_bytes=size,file_sha256=hashlib.sha256(raw).hexdigest(),decoded_bytes=len(data),decoded_sha256=hashlib.sha256(data).hexdigest()))
    disc.f.close()
    Idle=C.CFUNCTYPE(I,P,U)
    @Idle
    def idle(ctx,ms):
        if ms:time.sleep(ms/1000)
        return 1
    def all_areas_absent():
        ptr=P();size=S();return all(area_view(i,C.byref(ptr),C.byref(size))==-1 for i in range(6))
    try:
        check(open_(1)==-1 and select(0)==-1 and close()==0 and all_areas_absent(),'Absent queue rejects stage startup without creating camera state')
        check(clock.init(None,None,0)==0 and bind(clock.lib,'jp_wait_initialize',I,U,U,U,P,P)(60,1,8,C.cast(idle,P),None)==0,'Actual monotonic clock and wait owner start')
        check(bind(fs,'jp_gdfs_configure',I,C.c_wchar_p,U,U,U,U)(str(a.track.resolve()),45150,2352,1,5000)==0 and bind(fs,'jp_gdfs_initialize',I,U,U)(24,1920)==0 and bind(fs,'gdFsChangeDir',I,C.c_char_p)(b'SONICADV')==0,'Actual disc GDFS directory initialized')
        check(bind(queue,'jp_read_queue_initialize',I)()==0,'Original read queue claims actual GDFS lifetime')
        start=info().completed;view=View()
        check(open_(0)==-1 and open_(2)==-1 and get(0,C.byref(view))==-1 and info().completed==start,'Unsupported stages preserve unloaded resources')
        # A pending external read remains its caller's property.
        storage=C.create_string_buffer(2048+64);address=(C.addressof(storage)+31)&~31
        check(bind(queue,'jp_read_queue_add',I,C.c_char_p,P,S)(b'CAM0102S.BIN',address,2048)==0,'Caller-owned real read queued')
        before=bytes(info());check(open_(1)==-1 and bytes(info())==before and all_areas_absent(),'Nonempty queue prevents stage takeover')
        check(bind(queue,'jp_read_queue_cancel',I)()==0,'External request can retire normally')
        # A loaded area from another caller cannot be silently replaced.
        seed=struct.pack('<i',1)+bytes(124);buf=C.create_string_buffer(seed,len(seed));check(area_load(5,buf,len(seed))==0,'Independent camera area imported')
        check(open_(1)==-1 and close()==0,'Existing camera area prevents stage takeover')
        ptr=P();size=S();check(area_view(5,C.byref(ptr),C.byref(size))==0 and C.string_at(ptr,size.value)==seed,'Rejected startup preserves foreign camera data');area_clear()
        for cycle in range(2):
            before=info().completed;check(open_(1)==0 and info().completed==before+10 and not info().queued and not fi().live_handles,'Ten real reads complete before stage ownership is published')
            for i,data in enumerate(expected):
                check(get(i,C.byref(view))==0 and view.bytes==len(data) and C.string_at(view.data,view.bytes)==data,'Complete resource matches independent sectors/PRS decoder '+str(i))
            check(open_(1)==-1 and get(10,C.byref(view))==-1 and get(0,None)==-1,'Live owner and invalid resource views are protected')
            addresses={}
            for next_act in (0,1,2,0):
                old_current,old_previous=stage_get(),previous_get()
                check(select(next_act)==0 and stage_get()==0x100+next_act and (stage.value,act.value)==(1,next_act),'Act selection commits the actual shared stage IDs')
                check(previous_get()==(old_previous if old_current==0x100+next_act else old_current),'Only an actual act change updates original previous-stage history')
                data=expected[4+next_act];n=struct.unpack_from('<i',data)[0]
                check(count.value and collisions.value==count.value+64 and I.from_address(count.value).value==n and C.string_at(count.value,len(data))==data,'Camera globals address the exact selected native file')
                check(area_view(next_act,C.byref(ptr),C.byref(size))==0 and ptr.value==count.value and size.value==len(data),'Camera borrower and area view share one owner')
                check(next_act not in addresses or addresses[next_act]==count.value,'Returning to an act reuses stable storage');addresses[next_act]=count.value
                act_observations.append(dict(cycle=cycle,act=next_act,count=n,camera_sha256=hashlib.sha256(data).hexdigest()))
            check(len(set(addresses.values()))==3,'The three acts have distinct camera areas')
            live=(count.value,collisions.value,stage.value,act.value)
            for invalid in (3,255,256,0xffffffff):check(select(invalid)==-1 and live==(count.value,collisions.value,stage.value,act.value),'Invalid act does not change live camera/stage state')
            results=[];sentinel=View(P(1234),5678)
            def foreign():results.extend((select(1),close(),open_(1),get(0,C.byref(sentinel))))
            thread=threading.Thread(target=foreign);thread.start();thread.join()
            check(results==[-1]*4 and (sentinel.data,sentinel.bytes)==(1234,5678) and live==(count.value,collisions.value,stage.value,act.value),'Foreign thread cannot mutate resources, stage IDs or views')
            check(close()==0 and close()==0 and not count.value and not collisions.value and all_areas_absent() and get(0,C.byref(view))==-1,'Stage close retires raw views and all owned camera bindings')
            check(all(C.string_at(p,64)==bytes(64) for p in addresses.values()),'Stable camera storage is cleared before reuse')
        # Corrupt directory size exercises the real queue and a failed camera
        # import. The supplied track is opened read-only and never modified.
        table=(C.c_ubyte*(16+44*1920))();handle=bind(fs,'gdFsCreateDirhn',P,P,I)(table,1920)
        check(handle and bind(fs,'gdFsLoadDir',I,C.c_char_p,P)(b'/SONICADV',handle)==0,'Real directory copy created for malformed camera-file metadata')
        original=bytes(table);bad=bytearray(original);found=False
        for i in range(struct.unpack_from('<i',bad)[0]):
            off=16+i*44
            if bytes(bad[off+10:off+42]).split(b'\0')[0].upper()==b'CAM0101S.BIN':struct.pack_into('<i',bad,off+4,63);found=True
        check(found,'Actual camera directory entry identified');C.memmove(table,bytes(bad),len(bad));check(bind(fs,'gdFsSetDir',I,P)(handle)==0,'Malformed copied metadata selected')
        stage.value,act.value=9,3;before=info().completed
        check(open_(1)==-1 and info().completed==before+10 and not info().queued and not fi().live_handles,'Malformed camera import rolls back after real queued reads')
        check((stage.value,act.value)==(9,3) and not count.value and not collisions.value and all_areas_absent() and get(0,C.byref(view))==-1,'Partial camera imports and stage views retire without committing stage IDs')
        C.memmove(table,original,len(original));check(bind(fs,'gdFsSetDir',I,P)(handle)==0 and open_(1)==0,'Repaired real metadata allows a fresh stage open')
        check(select(2)==0 and stage_get()==0x102 and close()==0 and all_areas_absent(),'Recovered owner can switch act and retire again')
        before=info().completed;old_previous=previous_get()
        check(open_(1)==0 and info().completed==before+10 and stage_get()==0x102 and previous_get()==old_previous and C.string_at(count.value,len(expected[6]))==expected[6],'Reopening the current stage preserves its act, previous-stage history and camera file')
        check(close()==0 and all_areas_absent(),'Preserved-act stage can retire normally')
        act.value=3;before=bytes(info())
        check(open_(1)==-1 and bytes(info())==before and (stage.value,act.value)==(1,3) and all_areas_absent(),'Unsupported current act rejects before reads or camera mutation')
        check(bind(queue,'jp_read_queue_shutdown',I)()==0 and bind(fs,'jp_gdfs_shutdown',I)()==0,'Read queue and real disc arenas retire after stage data')
        check(bind(clock.lib,'jp_wait_shutdown',I)()==0,'Borrowed wait owner retires');clock.shutdown()
    finally:
        close();stage.value,act.value=original_stage
        faulthandler.disable();fault.close()
    for p,h in b['stage_camera_loader_build']['kept_objects_sha256'].items():check(sha(p)==h,'Preserved baseline '+Path(p).name)
    out=dict(status='PASS',checks=len(labels),resource_reads=records,act_transitions=act_observations,source_track_modified=False,real_GDFS_and_queue=True,independent_Python_PRS_oracle_sha256=sha(r/'outputs/sonic-adventure/decompress_prs.py'),
        camera_import_select_and_retirement_wired=True,partial_import_rollback_and_restart_verified=True,existing_stage_act_preserved_on_reopen=True,previous_stage_history_preserved=True,foreign_thread_rejection_verified=True,
        build_metadata_sha256=sha(a.build/'build_verification.json'),verifier_sha256=sha(__file__),production_camera_task_created=False,supported_stage=1,supported_acts=[0,1,2],playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(out,indent=2)+'\n');print(json.dumps(dict(status=out['status'],checks=out['checks'],resource_files=len(records),act_transitions=len(act_observations))))
if __name__=='__main__':main()
