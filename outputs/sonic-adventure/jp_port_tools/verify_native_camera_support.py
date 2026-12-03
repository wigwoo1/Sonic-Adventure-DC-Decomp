"""Compare six complete camera dependencies with original SH-4 execution.

No game-function hooks. Matrix tests translate native pointers to guest RAM
while retaining the actual native shared matrix owner and original stack rules.
"""
import argparse,collections,ctypes as C,hashlib,json,random,re,struct,sys
from pathlib import Path
from native_packet_test_support import bind
from camera_reference_numeric import service_for
I,U,P=C.c_int32,C.c_uint32,C.c_void_p

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def words(v):return struct.pack('<'+'I'*len(v),*v)
def floats(v):return struct.pack('<'+'f'*len(v),*v)

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','binary','numeric-dll','output'):
        ap.add_argument('--'+n,dest=n.replace('-','_'),type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve()
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    b=json.loads((a.build/'build_verification.json').read_bytes());recipe=b['camera_support_build']
    assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    for n,h in b['authored_source_sha256'].items():assert sha(r/n)==h,n
    for n,h in recipe['new_objects_sha256'].items():assert sha(n)==h
    pin=json.loads((r/'outputs/sonic-adventure/jp_port_tools/jp_camera_external_inputs.json').read_bytes())
    assert sha(a.binary)==pin['original_binary_sha256'] and sha(a.numeric_dll)==pin['numerical_model_DLL_sha256']
    symbol_path=r/'work/sonic-adventure/reshaped-sonic-adventure-review/config/1st_read/symbols.txt'
    assert sha(symbol_path)==pin['files_sha256']['config/1st_read/symbols.txt']
    symbols={n:int(at,16) for at,n in re.findall(r'^(0x[0-9a-f]+)\s+(\S+)\s*$',symbol_path.read_text(),re.M)}
    sys.path.insert(0,str(r/'outputs/sonic-adventure'));import verify_startup as executor
    from model_reference import make_reference
    from verify_fpu_cleanup_transfer import Fpu
    reference,hashes=make_reference(executor)
    numeric=bind(C.CDLL(str(a.numeric_dll.resolve())),'sa_sh4_vector_numeric',I,U,P,U);service=service_for(numeric)
    f=C.CDLL(b['frames_DLL']);ram=bytearray(16<<20);image=a.binary.read_bytes();ram[0x10000:0x10000+len(image)]=image
    BASE=0x8c000000;rng=random.Random(0x43414d53);checks=0;calls=collections.Counter();seen=set();last={}
    def put(at,data):ram[at-BASE:at-BASE+len(data)]=data
    def get(at,n):return bytes(ram[at-BASE:at-BASE+n])
    def check(ok,label):
        nonlocal checks
        if not ok:(d/'mismatch.json').write_text(json.dumps(dict(label=label,last=last),indent=2)+'\n')
        assert ok,label;checks+=1
    addresses={symbols[n]:n for n in recipe['functions']+['njSqrt','njPushMatrix','njUnitMatrix']}
    def trace(pc,*_):
        if pc in addresses:seen.add(addresses[pc])
    def execute(name,bank,regs=None,params=(),matrix=None):
        fp=Fpu();fp.fpscr=0x40001|(bank<<21);inactive=rng.randbytes(64)
        fp.banks[bank^1][:]=struct.unpack('<16I',inactive if matrix is None else matrix)
        for i,value in enumerate(params):fp.banks[bank][4+i]=value
        state=executor.State();state.pc=symbols[name];state.pr=0x8cfed000;state.r[15]=0x8cf00000;state.sr=0x70000000
        for reg,value in (regs or {}).items():state.r[reg]=value&0xffffffff
        reference(ram,state,fpu=fp,vector_instruction=service,special={'gbr':0,'r_bank':[0]*8},trace=trace,instruction_budget=100000)
        check(state.r[15]==0x8cf00000,'Original call restores stack '+name)
        check((fp.fpscr>>21)&1==bank,'Original call restores floating bank '+name)
        if matrix is None:check(words(fp.banks[bank^1])==inactive,'Original call preserves inactive bank '+name)
        calls[name]+=1;return state,fp
    approach=bind(f,'angle_approach',I,I,I,I);distance=bind(f,'angle_distance',I,I,I)
    pairs=[(0,0),(0,65535),(65535,0),(0,32768),(32768,0),(-1,65536),(-2147483648,2147483647)]
    pairs += [(rng.randrange(-0x80000000,0x80000000),rng.randrange(-0x80000000,0x80000000)) for _ in range(128)]
    for bank in (0,1):
        for x,y in pairs:
            last=dict(function='angle_distance',bank=bank,inputs=[x,y]);s,_=execute('angle_distance',bank,{4:x,5:y})
            check(distance(x,y)==s.r[0],'Whole original wrapped angle distance')
            for step in (0,1,64,32767,32768,65535):
                last=dict(function='angle_approach',bank=bank,inputs=[x,y,step]);s,_=execute('angle_approach',bank,{4:x,5:y,6:step})
                check(approach(x,y,step)==s.r[0],'Whole original wrapped angle approach')
    print('Original angle helpers verified',flush=True)
    move=bind(f,'jp_test_camera_support_float',U,U,U,U)
    edge=[0,0x80000000,1,0x80000001,0x7fffff,0x800000,0x3f800000,0xbf800000,0x7f7fffff,0x7f800000,0xff800000,0x7fc12345,0xff800001]
    triples=[(x,y,z) for x in edge for y,z in ((x,0),(0,0x3f000000),(0x3f800000,0x40000000),(0xbf800000,0xbf000000))]
    triples += [tuple(rng.getrandbits(32) for _ in range(3)) for _ in range(256)]
    for bank in (0,1):
        for values in triples:
            last=dict(function='float_approach',bank=bank,inputs=[hex(v) for v in values]);_,fp=execute('float_approach',bank,params=values)
            actual=move(*values);expected=fp.banks[bank][0]
            check(actual==expected,('Whole original float approach',hex(actual),hex(expected)))
    print('Original float approach verified',flush=True)
    measure=bind(f,'jp_test_camera_support_distance',U,I,P,P,P)
    for bank in (0,1):
        for case in range(128):
            point=floats([rng.uniform(-1000,1000) for _ in range(3)])
            other=floats([rng.uniform(-1000,1000) for _ in range(3)])
            line=other+floats([0.,0.,0.] if case==0 else [rng.uniform(-20,20) for _ in range(3)])
            for kind,cp in ((0,0),(1,0),(1,1),(1,2)):
                name='njDistanceP2L' if kind else 'njDistanceP2P';last=dict(function=name,bank=bank,case=case,closest=cp)
                pbuf=C.create_string_buffer(b'\xa5'*16+point+b'\xa5'*16,44)
                data=line if kind else other;obuf=C.create_string_buffer(b'\xa5'*16+data+b'\xa5'*16,32+len(data))
                cbuf=C.create_string_buffer(b'\xa5'*44,44)
                pg,og,cg=0x8cd00010,0x8cd00110,0x8cd00210
                put(pg-16,bytes(pbuf));put(og-16,bytes(obuf));put(cg-16,bytes(cbuf))
                cp_guest=pg if cp==2 else cg if cp==1 else 0
                cp_host=C.addressof(pbuf)+16 if cp==2 else C.addressof(cbuf)+16 if cp==1 else None
                _,fp=execute(name,bank,{4:pg,5:og,6:cp_guest})
                actual=measure(kind,C.addressof(pbuf)+16,C.addressof(obuf)+16,cp_host);expected=fp.banks[bank][0]
                check(actual==expected,('Whole original distance result',name,hex(actual),hex(expected)))
                for buf,at in ((pbuf,pg),(obuf,og),(cbuf,cg)):
                    check(bytes(buf)==get(at-16,len(buf)),'Whole original distance writes and guards '+name)
    print('Original point/line distance helpers verified',flush=True)
    pointer_fields=['_nj_base_matrix_ptr_','_nj_current_matrix_ptr_'];integer_fields=['_stack_size_','_max_stack_size_','_nj_matrix_flag_']
    native_p={n:P.in_dll(f,n) for n in pointer_fields};native_i={n:I.in_dll(f,n) for n in integer_fields}
    active=bind(f,'jp_ninja_current_matrix_storage',P)();before_active=C.string_at(active,64)
    before_p={n:v.value for n,v in native_p.items()};before_i={n:v.value for n,v in native_i.items()}
    unit=(C.c_ubyte*64).in_dll(f,'_unit_matrix_');before_unit=bytes(unit)
    canonical=words([0x3f800000 if i%5==0 else 0 for i in range(16)])
    push=bind(f,'matrix_push_unit',I)
    try:
        C.memmove(unit,canonical,64);put(symbols['_unit_matrix_'],canonical)
        for bank in (0,1):
            for case in range(64):
                count=case%5;maximum=4 if case%8 else count;flag=(case//8)%2;matrix=rng.randbytes(64)
                stack=C.create_string_buffer(rng.randbytes(576),576);start=C.addressof(stack)+64;guest=0x8cd10040
                put(guest-64,bytes(stack));C.memmove(active,matrix,64)
                for n,offset in (('_nj_base_matrix_ptr_',0),('_nj_current_matrix_ptr_',64*count)):
                    native_p[n].value=start+offset;put(symbols[n],words([guest+offset]))
                for n,value in (('_stack_size_',count),('_max_stack_size_',maximum),('_nj_matrix_flag_',flag)):
                    native_i[n].value=value;put(symbols[n],words([value]))
                last=dict(function='matrix_push_unit',bank=bank,case=case,count=count,maximum=maximum,flag=flag)
                s,fp=execute('matrix_push_unit',bank,matrix=matrix);actual=push()
                check(actual==s.r[0],'Whole original matrix push result/full-stack rejection')
                check(bytes(stack)==get(guest-64,576),'Whole original matrix stack writes including guards')
                check(C.string_at(active,64)==words(fp.banks[bank^1]),'Whole original active matrix and unit replacement')
                for n in integer_fields:check(words([native_i[n].value])==get(symbols[n],4),'Whole original matrix integer owner '+n)
                for n in pointer_fields:
                    expected=struct.unpack('<I',get(symbols[n],4))[0]
                    check(native_p[n].value-start==expected-guest,'Whole original matrix pointer translation '+n)
    finally:
        for n,value in before_p.items():native_p[n].value=value
        for n,value in before_i.items():native_i[n].value=value
        C.memmove(active,before_active,64);C.memmove(unit,before_unit,64)
    check(C.string_at(active,64)==before_active and bytes(unit)==before_unit,'Complete borrowed matrix state restored')
    for p,h in recipe['kept_objects_sha256'].items():check(sha(p)==h,'Preserved baseline object '+Path(p).name)
    report=dict(status='VERIFIED',scope='Six whole original camera utility/SDK dependencies',checks=checks,
        original_calls=dict(calls),total_original_calls=sum(calls.values()),observed_actual_original_entries=sorted(seen),
        both_floating_banks=True,game_function_hooks=False,original_binary_sha256=sha(a.binary),
        numerical_model_DLL_sha256=sha(a.numeric_dll),reference_sha256=hashes,
        build_metadata_sha256=sha(a.build/'build_verification.json'),frames_DLL_sha256=sha(b['frames_DLL']),
        verifier_sha256=sha(__file__),matrix_state_restored=True,private_only=True,
        full_camera_modes_runtime_verified=False,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(status=report['status'],checks=checks,original_calls=sum(calls.values()))),flush=True)

if __name__=='__main__':main()
