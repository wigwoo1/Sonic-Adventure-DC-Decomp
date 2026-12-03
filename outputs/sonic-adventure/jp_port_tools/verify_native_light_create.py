"""Whole original light creation/deletion and power-step numerical contracts."""
import argparse,collections,ctypes as C,hashlib,json,random,re,struct,sys
from pathlib import Path
from native_packet_test_support import bind
from camera_reference_numeric import service_for
U,I,P,F=C.c_uint32,C.c_int32,C.c_void_p,C.c_float
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def words(v):return struct.pack('<'+'I'*len(v),*v)
def floats(v):return struct.pack('<'+'f'*len(v),*v)
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','binary','numeric-dll','output'):ap.add_argument('--'+n,dest=n.replace('-','_'),type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    p=r/'outputs/sonic-adventure';b=json.loads((a.build/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    for n,h in b['authored_source_sha256'].items():assert sha(r/n)==h,n
    pin=json.loads((p/'jp_port_tools/jp_camera_external_inputs.json').read_bytes());assert sha(a.binary)==pin['original_binary_sha256'] and sha(a.numeric_dll)==pin['numerical_model_DLL_sha256']
    symbol_path=r/'work/sonic-adventure/reshaped-sonic-adventure-review/config/1st_read/symbols.txt';assert sha(symbol_path)==pin['files_sha256']['config/1st_read/symbols.txt']
    symbols={n:int(at,16) for at,n in re.findall(r'^(0x[0-9a-f]+)\s+(\S+)\s*$',symbol_path.read_text(),re.M)}
    sys.path.insert(0,str(p));import verify_startup as executor
    from verify_fpu_cleanup_transfer import Fpu
    from model_reference import make_reference
    reference,hashes=make_reference(executor);f=C.CDLL(b['frames_DLL']);numeric=bind(C.CDLL(str(a.numeric_dll.resolve())),'sa_sh4_vector_numeric',I,U,P,U);service=service_for(numeric)
    ram=bytearray(16<<20);raw=a.binary.read_bytes();ram[0x10000:0x10000+len(raw)]=raw;BASE=0x8c000000
    def store(at,raw):ram[at-BASE:at-BASE+len(raw)]=raw
    def read(at,n):return bytes(ram[at-BASE:at-BASE+n])
    class Control(C.Structure):_fields_=[('lights',P*32),('count',I)]
    control=Control.in_dll(f,'_nj_light_control_');material=(C.c_ubyte*52).in_dll(f,'_nj_light_material_');unit=(C.c_ubyte*64).in_dll(f,'_unit_matrix_')
    before=(bytes(control),bytes(material),bytes(unit));assert C.sizeof(Control)==264
    rng=random.Random(0x43524541);checks=0;records=[];seen=set()
    def check(ok,label):
        nonlocal checks
        assert ok,label;checks+=1
    def match(actual,expected,label):
        if actual!=expected:(d/'mismatch.json').write_text(json.dumps(dict(label=label,actual=actual.hex(),expected=expected.hex(),last=records[-1:]),indent=2)+'\n')
        check(actual==expected,label)
    def translate_light(raw):
        out=bytearray(b'\xa5'*352);out[:292]=raw[:292];out[296:320]=raw[292:316];out[320:328]=struct.pack('<Q',0x123456789abcdef0);out[328:352]=raw[320:344];return bytes(out)
    guest=0x8cd00010
    def host_pointer(at,buffer):return C.addressof(buffer)+16 if at==guest else 0x100000000+at if at else 0
    def translate_control(raw,buffer):
        pointers=struct.unpack_from('<32I',raw);return struct.pack('<32Qi',*[host_pointer(at,buffer) for at in pointers],struct.unpack_from('<i',raw,128)[0])+b'\xa5'*4
    dependencies=['njCreateLight','njDeleteLight','light_power','njUnitMatrix'];addresses={symbols[n]:n for n in dependencies}
    def trace(pc,*_):
        if pc in addresses:seen.add(addresses[pc])
    def original(name,bank,regs,parameter=None):
        fp=Fpu();fp.fpscr=0x40001|(bank<<21);active=rng.randbytes(64);fp.banks[bank^1][:]=struct.unpack('<16I',active)
        if parameter is not None:fp.banks[bank][4]=parameter
        s=executor.State();s.pc=symbols[name];s.pr=0x8cfed000;s.r[15]=0x8cf00000;s.sr=0x70000000
        for i,value in regs.items():s.r[i]=value&0xffffffff
        reference(ram,s,fpu=fp,vector_instruction=service,special={'gbr':0,'r_bank':[0]*8},trace=trace,instruction_budget=10000)
        check(s.r[15]==0x8cf00000 and words(list(fp.banks[bank^1]))==active,'original stored-light call preserves stack and active matrix')
        return fp.banks[bank][0]
    create=bind(f,'njCreateLight',None,P,I);delete=bind(f,'njDeleteLight',None,P);power=bind(f,'jp_test_light_power_word',U,U,I)
    try:
        for bank in (0,1):
            for count in (0,1,15,31,32,33):
                for kind in (0,8,0x48,0x88,0xc8,0x12345678):
                    for exponent in tuple(range(18))+(-1,6.75):
                        initial=bytearray(floats([rng.uniform(-2,2) for _ in range(86)]));struct.pack_into('<I',initial,316,0x8cd71000)
                        buffer=C.create_string_buffer(b'\xa5'*16+translate_light(initial)+b'\xa5'*16,384);store(guest-16,b'\xa5'*16+initial+b'\xa5'*16)
                        raw_control=words([0x8cd40000+i*16 for i in range(32)])+struct.pack('<i',count)
                        C.memmove(C.byref(control),translate_control(raw_control,buffer),264);store(symbols['_nj_light_control_'],raw_control)
                        m=floats([rng.uniform(-2,2) for _ in range(12)]+[exponent]);C.memmove(material,m,52);store(symbols['_nj_light_material_'],m)
                        matrix=rng.randbytes(64);C.memmove(unit,matrix,64);store(symbols['_unit_matrix_'],matrix)
                        original('njCreateLight',bank,{4:guest,5:kind});create(C.addressof(buffer)+16,kind)
                        context=dict(function='njCreateLight',bank=bank,count=count,kind=kind,exponent=exponent)
                        match(bytes(buffer)[16:368],translate_light(read(guest,344)),('complete light record',context));match(bytes(control),translate_control(read(symbols['_nj_light_control_'],132),buffer),('complete control owner',context))
                        check(bytes(buffer)[:16]==bytes(buffer)[368:]==b'\xa5'*16 and read(guest-16,16)==read(guest+344,16)==b'\xa5'*16,'all light guards preserved')
                        check(bytes(material)==m and bytes(unit)==matrix,'material and unit matrix inputs unchanged');records.append(context)
        print('original light creation and capacity cases verified',flush=True)
        for bank in (0,1):
            for count in (0,1,2,16,32):
                for position in (-1,0,count//2,count-1):
                    buffer=C.create_string_buffer(384);pointers=[0x8cd40000+i*16 for i in range(32)]
                    if 0<=position<count:pointers[position]=guest
                    if count>2 and position==0:pointers[2]=guest # original deletes first duplicate only
                    raw_control=words(pointers)+struct.pack('<i',count);store(symbols['_nj_light_control_'],raw_control);C.memmove(C.byref(control),translate_control(raw_control,buffer),264)
                    original('njDeleteLight',bank,{4:guest});delete(C.addressof(buffer)+16)
                    match(bytes(control),translate_control(read(symbols['_nj_light_control_'],132),buffer),'first-match removal, shifting and original trailing-pointer retention');records.append(dict(function='njDeleteLight',bank=bank,count=count,position=position))
        print('original light deletion cases verified',flush=True)
        values=(0,0x80000000,0x00800000,0x3e800000,0x3f000000,0x3f7fffff,0x3f800000,0xbf000000,0x40000000,0x7f7fffff)
        for bank in (0,1):
            for step in tuple(range(20))+(-1,-0x80000000,0x7fffffff):
                for word in values:
                    expected=original('light_power',bank,{4:step},word);actual=power(word,step);check(actual==expected,('original power word',bank,step,hex(word),hex(actual),hex(expected)));records.append(dict(function='light_power',bank=bank,step=step,word=hex(word)))
        # Corrupt negative state is rejected before any native record/control write.
        buffer=C.create_string_buffer(b'\xa5'*352,352);control.count=-1;old_control=bytes(control);create(buffer,8)
        check(bytes(buffer)==b'\xa5'*352 and bytes(control)==old_control,'native negative-count validation preserves complete inputs')
    finally:
        C.memmove(C.byref(control),before[0],264);C.memmove(material,before[1],52);C.memmove(unit,before[2],64)
    check((bytes(control),bytes(material),bytes(unit))==before,'whole original state owners restored')
    check(set(dependencies)<=seen,'all original dependency entries executed')
    report=dict(status='sampled_original_light_create_delete_power_and_shared_ownership_verified',checks=checks,original_complete_calls=len(records),per_function=dict(collections.Counter(x['function'] for x in records)),records=records,
        original_dependencies_executed=sorted(seen),original_dependency_hooks_used=False,reference_hashes=hashes,original_binary_sha256=sha(a.binary),numeric_model_DLL_sha256=sha(a.numeric_dll),
        build_verification_sha256=sha(a.build/'build_verification.json'),verifier_sha256=sha(__file__),negative_control_guard_verified=True,whole_state_restored=True,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print(checks,'checks;',len(records),'whole original calls',flush=True)
if __name__=='__main__':main()
