"""Compare bounded native Easy projection with whole original SH-4 execution."""
import argparse,ctypes as C,hashlib,json,random,re,struct,sys
from pathlib import Path
from verify_native_audio import bind
from verify_native_simple_projection import MMIO
I=C.c_int32;U=C.c_uint32;P=C.c_void_p;F=C.c_float;S=C.c_size_t
class Work(C.Structure):
    _fields_=[('light_direction',F*3),('negative_diffuse',F),('point_count',I),
        ('queue_points',P),('points',P),('normals',P),('ambient',F),
        ('projection_x',F),('projection_y',F),('center_x',F),('center_y',F),('cache_points',P)]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','upstream','build','binary','numeric-dll','output'):
        ap.add_argument('--'+n,dest=n.replace('-','_'),type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();p=r/'outputs/sonic-adventure';d=a.output.resolve()
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    b=json.loads((a.build/'build_verification.json').read_bytes());pin=json.loads((p/'jp_port_tools/jp_view_stack_external_inputs.json').read_bytes())
    assert sha(a.binary)==pin['original_binary_sha256'] and sha(a.numeric_dll)==pin['numerical_model_DLL_sha256']
    assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    for n,h in b['easy_projection_build']['authored_source_sha256'].items():assert sha(r/n)==h
    layout=b['easy_projection_build']['layouts']['native'];assert C.sizeof(Work)==layout['sizeof']==80
    for n,_ in Work._fields_:assert getattr(Work,n).offset==layout[n]
    f=C.CDLL(b['frames_DLL']);project=bind(f,'jp_easy_project',I,P,S,S,S,P)
    sys.path.insert(0,str(p));import verify_startup as executor
    from model_reference import make_reference
    from verify_fpu_cleanup_transfer import Fpu
    reference,hashes=make_reference(executor)
    numeric=bind(C.CDLL(str(a.numeric_dll.resolve())),'sa_sh4_vector_numeric',I,U,P,U)
    def service(op,state):assert numeric(op,C.byref(state),state.fpul)==0
    symbols={n:int(at,16) for at,n in re.findall(r'^(0x[0-9a-f]+)\s+(\S+)\s*$',(a.upstream/'config/1st_read/symbols.txt').read_text(),re.M)}
    initial=bytearray(16<<20);raw=a.binary.read_bytes();initial[0x10000:0x10000+len(raw)]=raw
    def put(ram,at,data):ram[at&0xffffff:(at&0xffffff)+len(data)]=data
    matrices=[(1.,0,0,0,0,1.,0,0,0,0,1.,0,0,0,0,1.),
        (.75,.5,0,0,-.5,.75,0,0,0,0,1.,0,2.,-3.,4.,1.),
        (.25,.75,-.5,0,-.5,1.,.25,0,.5,-.25,1.,0,-2.,1.,-3.,1.)]
    points=[(0.,0.,0.),(1.,2.,4.),(-2.,1.,-4.),(.1,-.3,.7),
        (-4.,3.,2.),(4.,0.,-2.),(0.,-3.,1.),(0.,3.,.5),
        (1e-20,-1e-20,1e-20),(1.,1.,3.),(-1.,2.,.25),(20.,40.,100.),
        (0.,0.,1.),(0.,0.,1000.),(0.,0.,1001.),(-.25,.5,.75)]
    normals=[(0.,0.,1.),(0.,0.,-1.),(1.,0.,0.),(0.,1.,0.),(-1.,-1.,-1.),(.1,.2,.3),
        (1e-20,0.,1.),(0.,0.,0.)]*2
    lights=[((0.,0.,-1.),-1.,.25,256.,-256.,320.,240.),
        ((0.,0.,1.),-2.,-.5,256.,-256.,320.,240.),
        ((.3,-.7,.2),-.6,.1,100.25,-199.75,320.5,239.25),
        ((1.,2.,-3.),0.,.5,-256.,128.,0.,0.)]
    checks=0;records=[];rng=random.Random(0x45415359)
    def check(ok,label):
        nonlocal checks
        assert ok,label;checks+=1
    stack=C.create_string_buffer(128*64);bind(f,'njInitMatrix',None,P,I,I)(stack,128,0)
    for mi,matrix in enumerate(matrices):
      bind(f,'njSetMatrix',None,P,P)(None,(F*16)(*matrix))
      for li,(light,diffuse,ambient,sx,sy,cx,cy) in enumerate(lights):
       for count in (1,2,3,7,16):
        for parity in (0,1):
         for bank in (0,1):
            ram=bytearray(initial);output=0x8cd10000+parity*32;workat=0x8cd00000;pointat=0x8cd02000;normalat=0x8cd03000
            pointbytes=b''.join(struct.pack('<3f',*v) for v in points);normalbytes=b''.join(struct.pack('<3f',*v) for v in normals)
            put(ram,pointat,pointbytes);put(ram,normalat,normalbytes);put(ram,output-32,b'\xa5'*(count*16+96))
            rawwork=struct.pack('<4fiIII5fI',*light,diffuse,count,0xe0000000|(output&0x3ffffff),pointat,normalat,ambient,sx,sy,cx,cy,output)
            assert len(rawwork)==56;put(ram,workat,rawwork)
            seeds=[rng.getrandbits(32) for _ in range(16)];mmio=MMIO({0xff000038:12,0xff00003c:12})
            for i,word in enumerate(seeds):mmio[i*4]=word
            writes=[];invalidated=[]
            def pref(at):
                if (at&0xfc000000)!=0xe0000000:return
                start=at&~31;target=(start&0x3ffffff)|0x8c000000
                put(ram,target,struct.pack('<8I',*(mmio[start+4*j] for j in range(8))));writes.append(target)
            fp=Fpu();fp.fpscr=0x40001|(bank<<21);fp.banks[bank^1][:]=struct.unpack('<16I',struct.pack('<16f',*matrix))
            state=executor.State();state.pc=symbols['njEasyCalcModel'];state.pr=0x8cfed000;state.r[15]=0x8cf00000;state.sr=0x70000000;state.r[4]=workat
            reference(ram,state,fpu=fp,mmio=mmio,vector_instruction=service,special={'gbr':0,'r_bank':[0]*8},cache_prefetch=pref,cache_invalidate=invalidated.append,instruction_budget=1000000)
            pts=(F*(len(points)*3))(*[x for v in points for x in v]);nrm=(F*(len(normals)*3))(*[x for v in normals for x in v])
            storage=C.create_string_buffer(count*16+160);C.memset(storage,0xa5,C.sizeof(storage));address=(C.addressof(storage)+63)&~31
            if (address>>5)&1!=parity:address+=32
            work=Work((F*3)(*light),diffuse,count,address,C.addressof(pts),C.addressof(nrm),ambient,sx,sy,cx,cy,address)
            before=bytes(work);behind=I(12345)
            check(project(C.byref(work),count*16,count,count,C.byref(behind))==0,'bounded native Easy projection returns')
            expected=bytes(ram[output&0xffffff:(output&0xffffff)+count*16]);actual=C.string_at(address,count*16)
            record=dict(matrix=mi,light=li,count=count,queue_parity=parity,bank=bank,expected_sha256=hashlib.sha256(expected).hexdigest(),actual_sha256=hashlib.sha256(actual).hexdigest(),original_behind=state.r[0],native_behind=behind.value)
            (d/'last_case.json').write_text(json.dumps(record,indent=2)+'\n')
            if actual!=expected:(d/'mismatch_expected.hex').write_text(expected.hex());(d/'mismatch_actual.hex').write_text(actual.hex())
            check(actual==expected,record)
            check(behind.value==state.r[0],'whole original count of nonpositive view depths')
            check(bytes(work)==before and bytes(ram[workat&0xffffff:(workat&0xffffff)+56])==rawwork,'native and original work bytes unchanged')
            check(bytes(pts)==pointbytes and bytes(nrm)==normalbytes,'input arrays unchanged')
            prefix=address-C.addressof(storage);tail=prefix+count*16
            check(bytes(storage)[:prefix]==b'\xa5'*prefix and bytes(storage)[tail:]==b'\xa5'*(C.sizeof(storage)-tail),'native output guards preserved including odd-count tail')
            expected_lines=list(range(output,output+((count+1)//2)*32,32))
            check(state.r[15]==0x8cf00000 and writes==expected_lines and invalidated==expected_lines,'original stack, store queue flushes and invalidation observed')
            records.append(record)
    # Exact-span OS protection: neither points nor normals have a next record.
    kernel=C.WinDLL('kernel32',use_last_error=True);alloc=bind(kernel,'VirtualAlloc',P,P,S,U,U);protect=bind(kernel,'VirtualProtect',I,P,S,U,P);free=bind(kernel,'VirtualFree',I,P,S,U)
    page=alloc(None,8192,0x3000,4);check(bool(page),'guarded source allocation');old=U();check(protect(page+4096,4096,1,C.byref(old))!=0,'following input page protected')
    try:
        for count in (1,7,16):
            at=page+4096-count*12;C.memmove(at,struct.pack('<3f',1,2,3)*count,count*12);out=C.create_string_buffer(count*16);behind=I()
            work=Work((F*3)(0,0,-1),-1,count,C.addressof(out),at,at,.25,256,-256,320,240,C.addressof(out))
            check(project(C.byref(work),len(out),count,count,C.byref(behind))==0,'exact point and normal spans stop before guard page')
    finally:check(free(page,0,0x8000)!=0,'guarded source allocation released')
    out=C.create_string_buffer(128);pts=(F*3)(1,2,3);behind=I(12345)
    def valid():return Work((F*3)(0,0,-1),-1,1,C.addressof(out),C.addressof(pts),C.addressof(pts),.25,256,-256,320,240,C.addressof(out))
    cases=[('short_output',lambda w,args:args.__setitem__(1,15)),('short_points',lambda w,args:args.__setitem__(2,0)),('short_normals',lambda w,args:args.__setitem__(3,0)),
        ('different_cache_alias',lambda w,args:setattr(w,'cache_points',C.addressof(out)+4)),('null_points',lambda w,args:setattr(w,'points',None)),
        ('unaligned_output',lambda w,args:(setattr(w,'queue_points',C.addressof(out)+1),setattr(w,'cache_points',C.addressof(out)+1))),
        ('negative_count',lambda w,args:setattr(w,'point_count',-1)),('oversized_count',lambda w,args:setattr(w,'point_count',65537)),
        ('output_overlaps_points',lambda w,args:(setattr(w,'queue_points',C.addressof(pts)),setattr(w,'cache_points',C.addressof(pts)))),
        ('result_overlaps_output',lambda w,args:args.__setitem__(4,C.addressof(out)))]
    for name,mutate in cases:
        work=valid();behind.value=12345;args=[C.byref(work),128,1,1,C.byref(behind)];mutate(work,args);before=bytes(work),bytes(out),bytes(pts),behind.value
        check(project(*args)==1 and before==(bytes(work),bytes(out),bytes(pts),behind.value),'invalid call rejected without caller mutation '+name)
    work=Work();behind.value=12345;before=bytes(work)
    check(project(C.byref(work),0,0,0,C.byref(behind))==0 and behind.value==0 and bytes(work)==before,'safe zero-count native extension')
    report=dict(status='native_Easy_projection_matches_sampled_whole_original_SH4_calls',checks=checks,original_complete_calls=len(records),records=records,exact_output_bits_and_behind_count=True,original_cache_and_store_queue_operations_observed=True,native_odd_tail_cache_overwrite_removed=True,real_guard_page_exact_spans_verified=True,reference_hashes=hashes,verifier_sha256=sha(__file__),build_verification_sha256=sha(a.build/'build_verification.json'),full_easy_model_or_actor_shadows_verified=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print(checks,'checks;',len(records),'whole original Easy projection calls')
if __name__=='__main__':main()
