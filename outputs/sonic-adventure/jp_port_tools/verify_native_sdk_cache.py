"""Exercise original split/coalesce logic and native cache ownership guards."""
import argparse,ctypes as C,hashlib,json,random,threading,os
from pathlib import Path
from verify_native_audio import bind

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--build',type=Path,required=True);ap.add_argument('--shared-runtime',action='store_true');a=ap.parse_args()
    d=a.build.resolve();b=json.loads((d/'build_verification.json').read_bytes())
    key='frames_DLL' if a.shared_runtime else 'DLL'
    assert hashlib.sha256(Path(b[key]).read_bytes()).hexdigest()==b[key+'_sha256']
    directories=[os.add_dll_directory(p) for p in sorted({str(Path(v).parent) for v in b.values() if isinstance(v,str) and v.endswith('.dll')})]
    f=C.CDLL(b[key]);I=C.c_int32;U=C.c_uint32;P=C.c_void_p
    init=bind(f,'jp_sdk_cache_initialize',I,P,U);alloc=bind(f,'jp_sdk_cache_allocate',P,U)
    free=bind(f,'jp_sdk_cache_free',I,P);close=bind(f,'jp_sdk_cache_close',I);live=bind(f,'jp_sdk_cache_live',U)
    can_free=bind(f,'jp_sdk_cache_can_free',I,P);status=bind(f,'jp_sdk_cache_status',I)
    labels=[]
    def check(ok,label):assert ok,label;labels.append(label)
    storage=C.create_string_buffer(4160);base=(C.addressof(storage)+31)&~31
    check(init(base+1,4096)==1 and init(base,31)==1,'invalid alignment and size rejected')
    check(init(base,4096)==0,'aligned borrowed buffer initializes')
    p=alloc(64);check(p and p%32==0,'returned payload is 32-byte aligned')
    check(init(base,4096)==2 and close()==2,'live allocation prevents replacement and close')
    check(free(p+1)==1 and free(1)==1 and live()==1,'foreign and interior pointers preserve live allocation')
    saved_status=status();saved_buffer=C.string_at(base,4096)
    check(can_free(p)==0 and can_free(p+1)==1 and can_free(None)==1 and status()==saved_status and live()==1 and C.string_at(base,4096)==saved_buffer,
          'valid and invalid preflight preserve entire buffer, status and live count')
    calls=[];t=threading.Thread(target=lambda:calls.append((free(p),close(),init(base,4096),alloc(32),can_free(p))))
    t.start();t.join(5);check(not t.is_alive() and calls==[(3,3,3,None,3)] and live()==1,'foreign thread cannot mutate owner')
    check(free(p)==0 and free(p)==1 and live()==0,'double-free rejected')
    check(can_free(p)==1,'preflight rejects retired allocation')
    check(alloc(0xffffffff) is None,'overflowing size rejected')
    rng=random.Random(0x53414348);active={};successes=0
    for step in range(1500):
        if active and rng.random()<.48:
            p=rng.choice(list(active));data=active.pop(p)
            check(C.string_at(p,len(data))==data,'payload retained until release')
            check(free(p)==0,'original coalescing release succeeds')
        else:
            size=rng.randrange(1,700);p=alloc(size)
            if p:
                check(base+32<=p and p+size<=base+4096 and p%32==0,'allocation remains in aligned borrowed range')
                check(all(p+size<=q or q+len(data)<=p for q,data in active.items()),'allocated payloads never overlap')
                data=rng.randbytes(size);C.memmove(p,data,size);active[p]=data;successes+=1
        check(live()==len(active),'native live count matches independent allocation ledger')
        for p,data in active.items():check(C.string_at(p,len(data))==data,'other allocations preserve payload bytes')
        for p in active:check(can_free(p)==0,'preflight recognizes live allocations through split and merge')
    for p,data in active.items():check(free(p)==0,'remaining allocations released')
    p=alloc(4064);check(p==base+32,'all fragmented blocks coalesce to full buffer')
    check(free(p)==0 and close()==0,'final release and owner close succeed')
    check(alloc(1) is None,'closed owner rejects allocation')
    check(can_free(p)==2,'closed owner preflight rejects prior buffer')
    result=dict(status='original_sdk_cache_native_guards_and_split_coalesce_verified',checks=len(labels),random_operations=1500,
        successful_random_allocations=successes,build_manifest_sha256=hashlib.sha256((d/'build_verification.json').read_bytes()).hexdigest(),
        verifier_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),integrated_into_shared_runtime=a.shared_runtime,game_boot_executed=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))

if __name__=='__main__':main()
