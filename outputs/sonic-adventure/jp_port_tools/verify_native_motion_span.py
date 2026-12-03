"""Qualify pointer leases against every real compiled JP motion/model record."""
import argparse,ctypes as C,hashlib,json,threading
from pathlib import Path
from native_packet_test_support import bind
from build_native_motion_data import BANKS
from verify_native_motion_data import Entry
from verify_native_motion_store import Info,View

I,U,S,P,Q=C.c_int32,C.c_uint32,C.c_size_t,C.c_void_p,C.c_uint64


def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','build','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    b=json.loads((base/'build_verification.json').read_bytes())
    assert sha(b['motion_DLL'])==b['motion_DLL_sha256']
    for n,h in b['authored_source_sha256'].items():assert sha(r/n)==h,n
    lib=C.CDLL(b['motion_DLL']);labels=[]
    def check(ok,label):
        labels.append(label);assert ok,(len(labels),label)
    acquire=bind(lib,'jp_motions_acquire_span',I,P,S,U,P)
    named=bind(lib,'jp_motions_acquire',I,U,C.c_char_p,P)
    release=bind(lib,'jp_motions_release',I,Q)
    select=bind(lib,'jp_motions_select',I,I);reset=bind(lib,'jp_motions_reset_board',I,U)
    init=bind(lib,'jp_motions_initialize',I,S,U);shutdown=bind(lib,'jp_motions_shutdown',I)
    snapshot=bind(lib,'jp_motions_snapshot',I,P)
    def info():
        out=Info();assert snapshot(C.byref(out))==0;return out
    def stable():return tuple(getattr(info(),n) for n,_ in Info._fields_ if n!='status')
    def blank():
        out=View();C.memset(C.byref(out),0xa5,C.sizeof(out));return out
    def rejects(address,size,kind,code,label):
        out=blank();before=bytes(out);owner=stable()
        check(acquire(address,size,kind,C.byref(out))==code and bytes(out)==before and stable()==owner,label)
    records={}
    for bank,name in enumerate(BANKS+('models',)):
        count=bind(lib,'jp_motion_'+name+'_count',U)();get=bind(lib,'jp_motion_'+name+'_entry',I,U,P)
        rows=[]
        for index in range(count):
            e=Entry();assert get(index,C.byref(e))==0;rows.append(e)
        records[bank]=rows
    def digest():
        h=hashlib.sha256()
        for rows in records.values():
            for e in rows:h.update(C.string_at(e.data,e.host_bytes))
        return h.hexdigest()
    before_payload=digest()
    rejects(1,1,0,2,'Cold owner rejects before looking at unknown input')
    check(init(128<<20,4)==0,'Initialize existing actual motion owner')
    e=records[0][0];rejects(e.data,e.host_element,e.kind,2,'Known unready primary span preserves output')
    for address,size,kind in ((None,1,0),(1,0,0),((1<<64)-8,16,0),(1,1,10)):
        rejects(address,size,kind,1,'Invalid empty/wrapping/kind argument '+str((address,size,kind)))
    rejects(1,1,0,8,'Low unknown pointer is never dereferenced')
    scratch=(C.c_ubyte*64)();rejects(C.addressof(scratch),64,0,8,'Unregistered caller memory is not a data-bank lease')
    # PAGE_NOACCESS is a real unreadable address, not merely an invented value.
    kernel=C.WinDLL('kernel32',use_last_error=True)
    allocate=bind(kernel,'VirtualAlloc',P,P,S,U,U);free=bind(kernel,'VirtualFree',I,P,S,U)
    page=allocate(None,4096,0x3000,1);check(bool(page),'Allocate inaccessible provenance probe')
    try:rejects(page,4096,0,8,'Unreadable registered-to-OS page is rejected without a native read')
    finally:check(free(page,0,0x8000)!=0,'Release inaccessible provenance probe')
    characters={0:0,1:5,2:7,3:6,4:3};totals={};last_token=0
    for bank,rows in records.items():
        if bank<5:check(select(characters[bank])==0,'Select bank '+str(bank))
        elif bank<7:check(reset(bank)==0,'Initialize independent board '+str(bank))
        for index,e in enumerate(rows):
            context=str(bank)+':'+e.name.decode()
            assert e.host_element and e.host_bytes%e.host_element==0
            for offset,size in ((0,e.host_bytes),(e.host_bytes-e.host_element,e.host_element)):
                view=View();check(acquire(e.data+offset,size,e.kind,C.byref(view))==0,'Complete/aligned-last span acquired '+context)
                check((view.data,view.bytes,view.bank,view.index,view.kind)==(e.data,e.host_bytes,bank,index,e.kind) and view.token>last_token,
                      'Span resolves full exact record with fresh token '+context)
                last_token=view.token;check(release(view.token)==0,'Pointer lease released '+context)
            rejects(e.data,e.host_bytes+1,e.kind,8,'Cross-record span rejected '+context)
            rejects(e.data,e.host_element,(e.kind+1)%10,8,'Wrong registry kind rejected '+context)
            if e.host_element>1:
                rejects(e.data+1,e.host_element,e.kind,8,'Native element misalignment rejected '+context)
                rejects(e.data,e.host_element-1,e.kind,8,'Partial native element rejected '+context)
        totals[BANKS[bank] if bank<7 else 'models']=len(rows)
    check(select(0)==0,'Restore Sonic primary for mixed API lifetime checks')
    action=next(e for e in records[0] if e.kind==5);model=next(e for e in records[7] if e.name==b'sonic_object')
    view=View();check(acquire(action.data,action.host_element,5,C.byref(view))==0,'Retain real Sonic action by pointer')
    owner=stable();check(select(0)==7 and select(5)==7 and shutdown()==7 and stable()==owner,'Span lease blocks same/other primary reload and shutdown')
    named_view=View();check(named(0,action.name,C.byref(named_view))==0 and named_view.token!=view.token,'Named and pointer APIs share one owner with distinct leases')
    check(release(view.token)==0 and select(0)==7,'Pointer release cannot retire the separately named lease')
    check(release(named_view.token)==0 and select(0)==0,'Reload succeeds after both actual leases retire')
    check(acquire(model.data,model.host_element,model.kind,C.byref(view))==0 and select(5)==0,'Common model pointer lease remains valid across primary switch')
    check(shutdown()==7 and release(view.token)==0,'Common model lease still blocks complete shutdown')
    check(reset(5)==0,'Initialize board lifetime probe');e=records[5][0]
    check(acquire(e.data,e.host_element,e.kind,C.byref(view))==0 and reset(5)==7,'Board span retains its own source bank')
    check(select(0)==0 and release(view.token)==0 and reset(5)==0,'Independent board lease permits primary switch and releases cleanly')
    held=[]
    for _ in range(4):
        v=View();check(acquire(model.data,model.host_element,model.kind,C.byref(v))==0,'Fill existing shared lease capacity');held.append(v)
    rejects(model.data,model.host_element,model.kind,7,'Pointer acquisition respects existing lease capacity')
    alias=next(e for e in records[7] if e.host_bytes>=C.sizeof(View));prior=C.string_at(alias.data,alias.host_bytes);owner=stable()
    check(acquire(model.data,model.host_element,model.kind,alias.data)==1 and C.string_at(alias.data,alias.host_bytes)==prior and stable()==owner,
          'Pointer output cannot overwrite registered original payload')
    check(acquire(model.data,model.host_element,model.kind,None)==1,'Null lease output is rejected')
    out=blank();prior=bytes(out);owner=bytes(info());foreign=[]
    t=threading.Thread(target=lambda:foreign.append(acquire(model.data,model.host_element,model.kind,C.byref(out))))
    t.start();t.join();check(foreign==[3] and bytes(out)==prior and bytes(info())==owner,'Foreign thread cannot acquire or change output/owner')
    for v in held:check(release(v.token)==0,'Retire held capacity probe')
    check(release(held[-1].token)==2,'Retired span token cannot be reused')
    old_token=held[-1].token;generation=info().generation
    check(shutdown()==0 and digest()==before_payload,'Shutdown restores every complete real record byte')
    rejects(model.data,model.host_element,model.kind,2,'Closed owner cannot lend a static but expired address')
    check(init(128<<20,4)==0 and info().generation>generation,'Restart creates a fresh generation')
    check(acquire(model.data,model.host_element,model.kind,C.byref(view))==0 and view.token>old_token and release(old_token)==2,
          'Prior lifetime token cannot retire a new pointer lease')
    check(release(view.token)==0 and shutdown()==0 and digest()==before_payload,'Second owner lifetime closes with original data intact')
    report=dict(status='complete_registered_spans_and_existing_shared_motion_owner_lifetimes_verified',checks=len(labels),
        records_per_bank=totals,all_actual_records=sum(totals.values()),whole_record_payload_sha256=before_payload,
        original_payload_unchanged=True,unreadable_pointer_rejected_without_read=True,shared_named_and_span_lease_table=True,
        foreign_thread_and_output_alias_and_capacity_and_restart_verified=True,automatic_event_queue_retention_verified=False,
        build_verification_sha256=sha(base/'build_verification.json'),verifier_sha256=sha(__file__),
        playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');(d/'checks.json').write_text(json.dumps(labels,indent=2)+'\n')
    print(json.dumps(report,indent=2),flush=True)


if __name__=='__main__':main()
