"""Whole original path samples/distances plus the upstream GCC search repairs."""
import argparse,ctypes as C,hashlib,json,random,re,struct,sys
from pathlib import Path
from native_packet_test_support import bind
from camera_reference_numeric import service_for
I,U,P,F=C.c_int32,C.c_uint32,C.c_void_p,C.c_float
class PathRecord(C.Structure):_fields_=[('ends',C.c_uint8),('count',C.c_uint16),('length',F),('points',P),('step',P)]
class Mark(C.Structure):_fields_=[('distance',F),('sum',F),('index',I)]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def floats(v):return struct.pack('<'+'f'*len(v),*v)
def words(v):return struct.pack('<'+'I'*len(v),*v)
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    b=json.loads((a.build/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    for n,h in b['authored_source_sha256'].items():assert sha(r/n)==h,n
    pin=json.loads((r/'outputs/sonic-adventure/jp_port_tools/jp_camera_external_inputs.json').read_bytes());binary=r/'work/sonic-adventure/jp-ninja-math-reference/1ST_READ.BIN';numeric=r/'work/sonic-adventure/build/sh4_vector_numeric.dll'
    assert sha(binary)==pin['original_binary_sha256'] and sha(numeric)==pin['numerical_model_DLL_sha256']
    symbols=r/'work/sonic-adventure/reshaped-sonic-adventure-review/config/1st_read/symbols.txt';assert sha(symbols)==pin['files_sha256']['config/1st_read/symbols.txt']
    sym={n:int(at,16) for at,n in re.findall(r'^(0x[0-9a-f]+)\s+(\S+)\s*$',symbols.read_text(),re.M)}
    sys.path.insert(0,str(r/'outputs/sonic-adventure'));import verify_startup as ex
    from model_reference import make_reference
    from verify_fpu_cleanup_transfer import Fpu
    ref,hashes=make_reference(ex);service=service_for(bind(C.CDLL(str(numeric)),'sa_sh4_vector_numeric',I,U,P,U))
    lib=C.CDLL(b['frames_DLL']);sample=bind(lib,'path_sample',I,P,P);cached=bind(lib,'path_sample_from',I,P,P,P)
    get_distance=bind(lib,'path_get_distance',I,P,U,P);wrap=bind(lib,'float_wrap',F,F,F);pathwrap=bind(lib,'path_wrap',F,P,F)
    active=bind(lib,'jp_test_path_mark_active',I);layout=(U*4)();bind(lib,'jp_test_path_layout',None,P)(layout);assert list(layout)==[24,20,80,12] and C.sizeof(PathRecord)==24
    image=binary.read_bytes();ram=bytearray(16<<20);ram[0x10000:0x10000+len(image)]=image;B=0x8c000000;rng=random.Random(0x50415448)
    def put(at,data):ram[at-B:at-B+len(data)]=data
    calls={};checks=0;last={}
    def check(ok,label):
        nonlocal checks
        if not ok:(d/'mismatch.json').write_text(json.dumps(dict(label=label,last=last),indent=2)+'\n')
        assert ok,label;checks+=1
    def execute(name,bank,regs,params=()):
        fp=Fpu();fp.fpscr=0x40001|(bank<<21);inactive=rng.randbytes(64);fp.banks[bank^1][:]=struct.unpack('<16I',inactive)
        for i,v in enumerate(params):fp.banks[bank][4+i]=struct.unpack('<I',floats([v]))[0]
        s=ex.State();s.pc=sym[name];s.pr=0x8cfed000;s.r[15]=0x8cf00000;s.sr=0x70000000
        for i,v in regs.items():s.r[i]=v&0xffffffff
        ref(ram,s,fpu=fp,vector_instruction=service,special={'gbr':0,'r_bank':[0]*8},instruction_budget=100000)
        check(s.r[15]==0x8cf00000 and (fp.fpscr>>21)&1==bank,'Original call preserves stack/bank')
        check(words(fp.banks[bank^1])==inactive,'Original inactive floating bank preserved')
        calls[name]=calls.get(name,0)+1;return s,fp
    path_at,points_at,sample_at=0x8cd00000,0x8cd00100,0x8cd01000;cached_checks=0;repair_checks=0
    for lengths in ((3.,4.,5.,0.),(0.,2.,0.,0.)):
     points=b''.join(struct.pack('<hh4f',x,z,length,*pos) for x,z,length,pos in zip((-32000,-16000,12000,32000),(32760,-32760,24000,0),lengths,((0.,0.,0.),(2.,1.,-3.),(5.5,-2.25,4.),(9.,3.,-1.))))
     pointbuf=C.create_string_buffer(points,len(points));put(points_at,points);total=sum(lengths)
     for ends in (0,1):
      path=PathRecord(ends,4,total,C.addressof(pointbuf),None);before=bytes(path);put(path_at,struct.pack('<BxHfII',ends,4,total,points_at,0))
      for bank in (0,1):
       for distance in sorted(set((-2.,-0.5,0.,0.25,0.5,1.,2.,3.,4.,6.,9.,11.5,total-0.25,total,total+0.25,2*total))):
        raw=bytearray(b'\xa5'*80);raw[16:20]=floats([distance]);native=C.create_string_buffer(bytes(raw),80);put(sample_at,raw)
        last=dict(function='path_sample',bank=bank,ends=ends,lengths=lengths,distance=distance)
        s,_=execute('path_sample',bank,{4:path_at,5:sample_at});code=sample(C.byref(path),native)
        expected=bytes(ram[sample_at-B:sample_at-B+80]);actual=bytes(native)
        if actual!=expected:last.update(actual=actual.hex(),expected=expected.hex(),differing_words=[i for i in range(0,80,4) if actual[i:i+4]!=expected[i:i+4]])
        check(code==s.r[0] and actual==expected,'Complete original80-byte path sample and return')
        mark=Mark(0,0,-1);copy=C.create_string_buffer(bytes(raw),80)
        check(cached(C.byref(path),copy,C.byref(mark))==code and bytes(copy)==actual and not active(),'GCC cached first search matches qualified sample');cached_checks+=1
       for index in (0,1,2,3,4,5,0xffffffff):
        last=dict(function='path_get_distance',bank=bank,index=index,lengths=lengths);out=U(0xa5a5a5a5);put(sample_at,words([out.value]));s,_=execute('path_get_distance',bank,{4:path_at,5:index,6:sample_at})
        code=get_distance(C.byref(path),index,C.byref(out));check(code==s.r[0] and words([out.value])==bytes(ram[sample_at-B:sample_at-B+4]),'Original cumulative distance including count and invalid index')
      # Reuse a mark across forward, backward and loop-wrap distances.
      mark=Mark(0,0,-1)
      for distance in (0.,0.25,0.5,1.,1.5,2.,0.5,3.,0.,total+0.25):
       raw=bytearray(b'\xa5'*80);raw[16:20]=floats([distance]);x=C.create_string_buffer(bytes(raw),80);y=C.create_string_buffer(bytes(raw),80)
       check(cached(C.byref(path),x,C.byref(mark))==sample(C.byref(path),y) and bytes(x)==bytes(y) and not active(),'Reused GCC mark preserves direct sample');cached_checks+=1
      check(bytes(path)==before and bytes(pointbuf)==points,'Path header and complete points are read-only')
      check(bytes(ram[path_at-B:path_at-B+16])==struct.pack('<BxHfII',ends,4,total,points_at,0) and bytes(ram[points_at-B:points_at-B+len(points)])==points,'Original path header and points are read-only')
    for bank in (0,1):
     for value in (-1000.5,-13.25,-3.,-0.5,0.,0.25,3.,17.5,1000.5):
      for period in (0.,0.25,1.,3.,7.5):
       last=dict(function='float_wrap',bank=bank,value=value,period=period);_,fp=execute('float_wrap',bank,{},(value,period));check(floats([wrap(value,period)])==words([fp.banks[bank][0]]),'Original finite float wrapping')
       path=PathRecord(0,0,period,None,None);put(path_at,struct.pack('<BxHfII',0,0,period,0,0))
       last.update(function='path_wrap');_,fp=execute('path_wrap',bank,{4:path_at},(value,));check(floats([pathwrap(C.byref(path),value)])==words([fp.banks[bank][0]]),'Original finite path-length wrapping')
    # Explicit upstream GCC repairs have no defined retail counterpart.
    empty=PathRecord(0,0,0,None,None);buf=C.create_string_buffer(bytes(80),80)
    check(sample(C.byref(empty),buf)==0 and bytes(buf)==bytes(80),'GCC empty path rejects without reading points')
    repair_checks+=1
    empty.ends=1;raw=bytearray(b'\xa5'*80);raw[16:20]=floats([2.]);expected=bytearray(raw);expected[16:20]=floats([0.]);buf=C.create_string_buffer(bytes(raw),80);mark=Mark(0,0,-1)
    check(cached(C.byref(empty),buf,C.byref(mark))==0 and bytes(buf)==bytes(expected) and mark.index==-1 and not active(),'Empty looping path wraps distance before rejection and clears borrowed mark');repair_checks+=1
    # The original search runs out of points in this gap. The GCC repair keeps
    # the last point. Zero terminal angles make its entire sample independent
    # of extrapolated part, allowing comparison with a valid terminal sample.
    points=b''.join(struct.pack('<hh4f',0,0,1.,*pos) for pos in ((0.,0.,0.),(2.,3.,4.),(5.,6.,7.)))
    pointbuf=C.create_string_buffer(points,len(points));path=PathRecord(0,3,4.,C.addressof(pointbuf),None)
    raw=bytearray(b'\xa5'*80);raw[16:20]=floats([2.]);terminal=C.create_string_buffer(bytes(raw),80);check(sample(C.byref(path),terminal)==1,'Valid terminal segment for GCC repair comparison')
    for distance in (3.,3.5,4.):
     raw[16:20]=floats([distance]);buf=C.create_string_buffer(bytes(raw),80);expected=bytearray(bytes(terminal));expected[16:20]=floats([distance]);mark=Mark(0,0,-1)
     check(cached(C.byref(path),buf,C.byref(mark))==1 and bytes(buf)==bytes(expected) and (mark.index,mark.sum)==(2,2.) and not active(),'GCC end-gap stays on last point, with complete sample and correct mark');repair_checks+=1
    # Marks outside the current path and a null optional mark fall back to a
    # complete search, without keeping the borrowed pointer after returning.
    raw[16:20]=floats([0.25]);direct=C.create_string_buffer(bytes(raw),80);check(sample(C.byref(path),direct)==1,'Direct cache-fallback comparison')
    for mark in (None,Mark(0,0,3),Mark(0,0,99),Mark(1.,1.,1)):
     buf=C.create_string_buffer(bytes(raw),80)
     check(cached(C.byref(path),buf,None if mark is None else C.byref(mark))==1 and bytes(buf)==bytes(direct) and not active(),'Invalid or future optional mark safely falls back');cached_checks+=1
    for p,h in b['camera_paths_build']['kept_objects_sha256'].items():check(sha(p)==h,'Preserved baseline '+Path(p).name)
    report=dict(status='PASS',checks=checks,whole_original_calls=sum(calls.values()),calls=calls,cached_search_checks=cached_checks,GCC_repair_checks=repair_checks,
        complete_80_byte_samples_compared=True,original_binary_sha256=sha(binary),numeric_DLL_sha256=sha(numeric),reference_sha256=hashes,
        verifier_sha256=sha(__file__),build_metadata_sha256=sha(a.build/'build_verification.json'),game_function_hooks=False,
        finite_wrap_domain_only=True,count_one_and_general_invalid_paths_qualified=False,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({n:report[n] for n in ('status','checks','whole_original_calls','cached_search_checks')}))
if __name__=='__main__':main()
