"""Whole original SDK FIPR calls, with both banks and aliased input vectors."""
import argparse,ctypes as C,hashlib,json,random,re,struct,sys
from pathlib import Path
from native_packet_test_support import bind
from camera_reference_numeric import service_for
I,U,P=C.c_int32,C.c_uint32,C.c_void_p
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','binary','numeric-dll','output'):
        ap.add_argument('--'+n,dest=n.replace('-','_'),type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    b=json.loads((a.build/'build_verification.json').read_bytes());recipe=b['sdk_inner_product_build'];assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    for n,h in b['authored_source_sha256'].items():assert sha(r/n)==h,n
    pin=json.loads((r/'outputs/sonic-adventure/jp_port_tools/jp_camera_external_inputs.json').read_bytes())
    assert sha(a.binary)==pin['original_binary_sha256'] and sha(a.numeric_dll)==pin['numerical_model_DLL_sha256']
    symbols_path=r/'work/sonic-adventure/reshaped-sonic-adventure-review/config/1st_read/symbols.txt'
    assert sha(symbols_path)==pin['files_sha256']['config/1st_read/symbols.txt']
    symbols={n:int(at,16) for at,n in re.findall(r'^(0x[0-9a-f]+)\s+(\S+)\s*$',symbols_path.read_text(),re.M)}
    sys.path.insert(0,str(r/'outputs/sonic-adventure'));import verify_startup as executor
    from model_reference import make_reference
    from verify_fpu_cleanup_transfer import Fpu
    reference,hashes=make_reference(executor);service=service_for(bind(C.CDLL(str(a.numeric_dll.resolve())),'sa_sh4_vector_numeric',I,U,P,U))
    f=C.CDLL(b['frames_DLL']);dot=bind(f,'jp_test_inner_product_word',U,P,P)
    ram=bytearray(16<<20);image=a.binary.read_bytes();ram[0x10000:0x10000+len(image)]=image
    rng=random.Random(0x494e4e52);checks=calls=0;ops=set();last={}
    def check(ok,label):
        nonlocal checks
        if not ok:(d/'mismatch.json').write_text(json.dumps(dict(label=label,last=last),indent=2)+'\n')
        assert ok,label;checks+=1
    edges=[0,0x80000000,1,0x80000001,0x7fffff,0x800000,0x3f800000,0xbf800000,0x7f7fffff,0xff7fffff,0x7f800000,0xff800000,0x7f800001,0x7fc12345]
    cases=[tuple([n]*6) for n in edges]+[(0x3f800000,0xbf800000,0x3f800000,0x3f800000,0x3f800000,0xbf800000)]
    cases += [tuple(rng.getrandbits(32) for _ in range(6)) for _ in range(1024)]
    def trace(pc,op,*_):
        if op&0xf0ff==0xf0ed:ops.add(hex(pc))
    for bank in (0,1):
        for case,values in enumerate(cases):
            for offset in (0,4,12):
                data=struct.pack('<6I',*values);host=C.create_string_buffer(b'\xa5'*16+data+b'\xa5'*16,56);before=bytes(host)
                guest=0x8cd00010;ram[0xd00000:0xd00038]=before
                fp=Fpu();fp.fpscr=0x40001|(bank<<21);inactive=rng.randbytes(64);fp.banks[bank^1][:]=struct.unpack('<16I',inactive)
                s=executor.State();s.pc=symbols['njInnerProduct'];s.pr=0x8cfed000;s.r[15]=0x8cf00000;s.sr=0x70000000;s.r[4]=guest;s.r[5]=guest+offset
                last=dict(bank=bank,case=case,offset=offset,inputs=[hex(n) for n in values])
                reference(ram,s,fpu=fp,vector_instruction=service,special={'gbr':0,'r_bank':[0]*8},trace=trace,instruction_budget=1000)
                actual=dot(C.addressof(host)+16,C.addressof(host)+16+offset);expected=fp.banks[bank][0]
                last.update(actual=hex(actual),expected=hex(expected));check(actual==expected,'Whole original njInnerProduct result bits')
                check(s.r[15]==0x8cf00000,'Original stack preserved')
                check((fp.fpscr>>21)&1==bank and struct.pack('<16I',*fp.banks[bank^1])==inactive,'Original bank and inactive registers preserved')
                check(bytes(host)==before and bytes(ram[0xd00000:0xd00038])==before,'Read-only native/original vectors and guards unchanged')
                calls+=1
    check(bool(ops),'Actual original FIPR instructions executed')
    for n,h in recipe['kept_objects_sha256'].items():check(sha(n)==h,'Preserved baseline object '+Path(n).name)
    report=dict(status='VERIFIED',checks=checks,whole_original_calls=calls,original_FIPR_addresses=sorted(ops),both_floating_banks=True,
        input_alias_offsets=[0,4,12],original_game_function_hooks=False,original_binary_sha256=sha(a.binary),numerical_model_DLL_sha256=sha(a.numeric_dll),
        reference_sha256=hashes,build_metadata_sha256=sha(a.build/'build_verification.json'),frames_DLL_sha256=sha(b['frames_DLL']),
        verifier_sha256=sha(__file__),numeric_mode='Existing fixed single RZ/DN1 value model, no new hardware measurements',
        world_collision_or_camera_task_runtime_verified=False,private_only=True,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(dict(status='VERIFIED',checks=checks,original_calls=calls)))

if __name__=='__main__':main()
