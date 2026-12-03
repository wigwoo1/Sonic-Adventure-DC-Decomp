"""Whole original placement/easing calls using the real shared camera owner."""
import argparse,collections,ctypes as C,hashlib,json,random,re,struct,sys
from pathlib import Path
from native_packet_test_support import bind
from camera_reference_numeric import service_for
I,U,P=C.c_int32,C.c_uint32,C.c_void_p

class Control(C.Structure):
    _fields_=[('changed',I),('collision',C.c_int16),('mode',C.c_int8),('type',C.c_int8),
        ('level',C.c_int8),('adjust',C.c_int8),('unk_0a',C.c_uint8),('flags',C.c_int8),
        ('step',P),('adjust_step',P),('steps',I),('saved_level',I*6),
        ('saved_collision',C.c_int16*6),('saved_flags',C.c_int8*6),
        ('saved_step',P*6),('saved_adjust_step',P*6),('saved_mode',C.c_int8*6),
        ('saved_adjust',C.c_int8*6),('saved_type',C.c_int8*6),
        ('unk_86',C.c_int16*6),('offset',C.c_float*3)]

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def words(v):return struct.pack('<'+'I'*len(v),*v)
def floats(v):return struct.pack('<'+'f'*len(v),*v)

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','binary','numeric-dll','output'):
        ap.add_argument('--'+n,dest=n.replace('-','_'),type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    b=json.loads((a.build/'build_verification.json').read_bytes());recipe=b['camera_placement_build']
    assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    for n,h in b['authored_source_sha256'].items():assert sha(r/n)==h,n
    pin=json.loads((r/'outputs/sonic-adventure/jp_port_tools/jp_camera_external_inputs.json').read_bytes())
    assert sha(a.binary)==pin['original_binary_sha256'] and sha(a.numeric_dll)==pin['numerical_model_DLL_sha256']
    symbol_path=r/'work/sonic-adventure/reshaped-sonic-adventure-review/config/1st_read/symbols.txt'
    assert sha(symbol_path)==pin['files_sha256']['config/1st_read/symbols.txt']
    symbols={n:int(at,16) for at,n in re.findall(r'^(0x[0-9a-f]+)\s+(\S+)\s*$',symbol_path.read_text(),re.M)}
    sys.path.insert(0,str(r/'outputs/sonic-adventure'));import verify_startup as executor
    from model_reference import make_reference
    from verify_fpu_cleanup_transfer import Fpu
    reference,hashes=make_reference(executor);service=service_for(bind(C.CDLL(str(a.numeric_dll.resolve())),'sa_sh4_vector_numeric',I,U,P,U))
    f=C.CDLL(b['frames_DLL']);ram=bytearray(16<<20);image=a.binary.read_bytes();ram[0x10000:0x10000+len(image)]=image;BASE=0x8c000000
    def put(at,data):ram[at-BASE:at-BASE+len(data)]=data
    def get(at,n):return bytes(ram[at-BASE:at-BASE+n])
    rng=random.Random(0x504c4143);checks=0;calls=collections.Counter();seen=set();last={}
    def check(ok,label):
        nonlocal checks
        if not ok:(d/'mismatch.json').write_text(json.dumps(dict(label=label,last=last),indent=2)+'\n')
        assert ok,label;checks+=1
    def match(actual,expected,label):
        if actual!=expected:last.update(actual=actual.hex(),expected=expected.hex())
        check(actual==expected,label)
    entries={symbols[n]:n for n in recipe['functions']+['njSin','njCos','atan2f','njSqrt']}
    def trace(pc,*_):
        if pc in entries:seen.add(entries[pc])
    def execute(name,bank,regs,params=()):
        fp=Fpu();fp.fpscr=0x40001|(bank<<21);inactive=rng.randbytes(64);fp.banks[bank^1][:]=struct.unpack('<16I',inactive)
        for i,value in enumerate(params):fp.banks[bank][4+i]=value
        s=executor.State();s.pc=symbols[name];s.pr=0x8cfed000;s.r[15]=0x8cf00000;s.sr=0x70000000
        for n,value in regs.items():s.r[n]=value&0xffffffff
        reference(ram,s,fpu=fp,vector_instruction=service,special={'gbr':0,'r_bank':[0]*8},trace=trace,instruction_budget=100000)
        check(s.r[15]==0x8cf00000,'Original stack restored '+name)
        check((fp.fpscr>>21)&1==bank and words(fp.banks[bank^1])==inactive,'Original floating banks restored '+name)
        calls[name]+=1;return s,fp
    layout=(U*10)();bind(f,'jp_test_camera_placement_layout',None,P)(layout)
    check(list(layout)==[88,32,44,56,72,80,84,C.sizeof(Control),Control.type.offset,Control.adjust.offset],
        'Native work/state/control ABI matches independent field mapping')
    state=(C.c_ubyte*84).in_dll(f,'camera_state_record');control=(C.c_ubyte*layout[7]).in_dll(f,'camera_control_record')
    error=I.in_dll(f,'jp_sdk_math_errno')
    counter=bind(f,'jp_test_camera_ease_left',I,I,I);saved=(bytes(state),bytes(control),counter(0,0),error.value)
    check(P.in_dll(f,'camera_state').value==C.addressof(state),'Placement uses the single original camera state record')
    def translate(raw,seed):
        out=bytearray(seed);out[:20]=raw[:20]
        for old,new,n in ((20,32,12),(32,44,12),(44,56,12)):out[new:new+n]=raw[old:old+n]
        for old,new in ((56,72),(60,80)):
            pointer=struct.unpack_from('<I',raw,old)[0];struct.pack_into('<Q',out,new,0x100000000+pointer if pointer else 0)
        return bytes(out)
    try:
        atan=bind(f,'jp_test_camera_atan2_word',U,U,U)
        edge=[0,0x80000000,1,0x80000001,0x800000,0x3f800000,0xbf800000,0x7f7fffff,0x7f800000,0xff800000,0x7f800001,0x7fc12345]
        arguments=[(y,x) for y in edge for x in edge]+[(rng.getrandbits(32),rng.getrandbits(32)) for _ in range(1024)]
        for bank in (0,1):
            for y,x in arguments:
                last=dict(function='atan2f',bank=bank,inputs=[hex(y),hex(x)]);error.value=1337;put(symbols['_errno'],words([1337]))
                _,fp=execute('atan2f',bank,{},(y,x));actual=atan(y,x)
                check(actual==fp.banks[bank][0],('Whole original atan2 result',hex(actual),hex(fp.banks[bank][0])))
                match(struct.pack('<i',error.value),get(symbols['_errno'],4),'Whole original atan2 SDK errno')
        print('Original SDK atan2 value/errno chain verified using existing value owner',flush=True)
        for bank in (0,1):
            for case in range(128):
                raw=bytearray(rng.randbytes(84));coords=[rng.uniform(-2000,2000) for _ in range(6)]
                if case<4:coords=[0.,-0.,0.,0.,0.,0.] if case%2 else [1.,2.,3.,1.,2.,3.]
                raw[8:36]=floats([rng.uniform(-500,500)]+coords)
                raw[36:48]=words([rng.getrandbits(32) for _ in range(3)])
                for name in ('camera_place_at_angles','camera_place_look_at','camera_place_from_target'):
                    last=dict(function=name,bank=bank,case=case);C.memmove(state,bytes(raw),84);put(symbols['camera_state_record'],raw)
                    work=rng.randbytes(64);seed=rng.randbytes(88);native=translate(work,seed)
                    host=C.create_string_buffer(b'\xa5'*16+native+b'\xa5'*16,120);guest=0x8cd00010;put(guest-16,b'\xa5'*16+work+b'\xa5'*16)
                    error.value=1337;put(symbols['_errno'],words([1337]))
                    execute(name,bank,{4:guest});bind(f,name,None,P)(C.addressof(host)+16)
                    expected=translate(get(guest,64),seed)
                    match(bytes(host),b'\xa5'*16+expected+b'\xa5'*16,'Complete translated task work and native guards '+name)
                    match(get(guest-16,96),b'\xa5'*16+get(guest,64)+b'\xa5'*16,'Original task work guards '+name)
                    match(bytes(state),bytes(raw),'Placement preserves complete shared camera state '+name)
                    match(get(symbols['camera_state_record'],84),bytes(raw),'Original placement preserves shared state '+name)
                    match(struct.pack('<i',error.value),get(symbols['_errno'],4),'Original placement SDK errno '+name)
        print('Three whole original placement helpers verified',flush=True)
        choose=bind(f,'camera_set_type',None,I);is_c=bind(f,'camera_adjust_is_c',I)
        for bank in (0,1):
            for value in list(range(-128,128))+[-65537,65536,-2147483648,2147483647]:
                seed=rng.randbytes(len(control));C.memmove(control,seed,len(seed));put(symbols['camera_control_record'],seed[:12])
                last=dict(function='camera_set_type',bank=bank,value=value);execute('camera_set_type',bank,{4:value});choose(value)
                expected=bytearray(seed);expected[7]=value&255;match(bytes(control),bytes(expected),'Type setter changes only actual shared signed-byte field')
                match(get(symbols['camera_control_record'],12),bytes(expected[:12]),'Original type setter changes same byte')
            for adjust in range(-128,128):
                seed=bytearray(rng.randbytes(len(control)));seed[9]=adjust&255;C.memmove(control,bytes(seed),len(seed));put(symbols['camera_control_record'],seed[:12])
                last=dict(function='camera_adjust_is_c',bank=bank,adjust=adjust);s,_=execute('camera_adjust_is_c',bank,{})
                check(is_c()==s.r[0],'Original C-adjust membership for every signed-byte value')
                match(bytes(control),bytes(seed),'Adjust query preserves complete shared control')
        print('Original control helpers verified',flush=True)
        ease=bind(f,'camera_ease',None,P,P)
        for bank in (0,1):
            for start in (-2,0,1,15,30,31):
                for overlap in (0,4,12):
                    data=floats([rng.uniform(-100,100) for _ in range(8)]);host=C.create_string_buffer(b'\xa5'*16+data+b'\xa5'*16,64)
                    guest=0x8cd01010;put(guest-16,bytes(host));counter(start,1);put(symbols['camera_ease_left'],struct.pack('<i',start))
                    for tick in range(34):
                        last=dict(function='camera_ease',bank=bank,start=start,overlap=overlap,tick=tick)
                        execute('camera_ease',bank,{4:guest,5:guest+overlap});ease(C.addressof(host)+16,C.addressof(host)+16+overlap)
                        match(bytes(host),get(guest-16,64),'Whole original sequential ease with aliasing/overlap and guards')
                        match(struct.pack('<i',counter(0,0)),get(symbols['camera_ease_left'],4),'Whole original easing countdown and zero no-op')
        print('Whole original easing trajectories and aliasing verified',flush=True)
    finally:
        C.memmove(state,saved[0],len(saved[0]));C.memmove(control,saved[1],len(saved[1]));counter(saved[2],1);error.value=saved[3]
    check((bytes(state),bytes(control),counter(0,0),error.value)==saved,'All shared camera records, SDK errno and private counter restored')
    for p,h in recipe['kept_objects_sha256'].items():check(sha(p)==h,'Preserved object '+Path(p).name)
    report=dict(status='VERIFIED',checks=checks,total_original_calls=sum(calls.values()),original_calls=dict(calls),
        observed_actual_original_entries=sorted(seen),original_binary_sha256=sha(a.binary),numerical_model_DLL_sha256=sha(a.numeric_dll),
        reference_sha256=hashes,build_metadata_sha256=sha(a.build/'build_verification.json'),frames_DLL_sha256=sha(b['frames_DLL']),
        verifier_sha256=sha(__file__),native_layout=list(layout),both_floating_banks=True,original_game_function_hooks=False,
        complete_shared_camera_state_restored=True,full_mode_family_or_stage_camera_task_verified=False,
        easing_production_initial_zero_preserved=True,original_atan2_value_and_errno_verified=True,
        private_only=True,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(dict(status='VERIFIED',checks=checks,original_calls=sum(calls.values()))),flush=True)

if __name__=='__main__':main()
