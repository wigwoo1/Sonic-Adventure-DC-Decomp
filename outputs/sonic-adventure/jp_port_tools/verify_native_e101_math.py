"""Compare complete original game-math calls with the native E101 providers."""
import argparse, ctypes as C, hashlib, json, os, random, re, struct, sys
from pathlib import Path
from native_packet_test_support import bind
from camera_reference_numeric import service_for
I,U,P,F=C.c_int32,C.c_uint32,C.c_void_p,C.c_float


def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def words(v): return struct.pack('<'+'I'*len(v), *v)


def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','output'): ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args(); r=a.workspace.resolve(); d=a.output.resolve()
    assert d.is_relative_to(r/'work/sonic-adventure') and not d.exists(); d.mkdir()
    b=json.loads((a.build/'verification.json').read_bytes())
    assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    assert sha(b['math_object'])==b['math_object_sha256']
    assert sha(r/'outputs/sonic-adventure/native/jp_native_e101_math.c')==b['math_source_sha256']
    binary=r/'work/sonic-adventure/jp-ninja-math-reference/1ST_READ.BIN'
    numeric=r/'work/sonic-adventure/build/sh4_vector_numeric.dll'
    pin=json.loads((r/'outputs/sonic-adventure/jp_port_tools/jp_camera_external_inputs.json').read_bytes())
    assert sha(binary)==b['original_binary_sha256']==pin['original_binary_sha256']
    assert sha(numeric)==pin['numerical_model_DLL_sha256']
    symbols=r/'work/sonic-adventure/reshaped-sonic-adventure-review/config/1st_read/symbols.txt'
    assert sha(symbols)==pin['files_sha256']['config/1st_read/symbols.txt']
    sym={n:int(at,16) for at,n in re.findall(r'^(0x[0-9a-f]+)\s+(\S+)\s*$',symbols.read_text(),re.M)}
    sys.path.insert(0,str(r/'outputs/sonic-adventure')); import verify_startup as ex
    from model_reference import make_reference
    from verify_fpu_cleanup_transfer import Fpu
    reference,hashes=make_reference(ex)
    service=service_for(bind(C.CDLL(str(numeric)),'sa_sh4_vector_numeric',I,U,P,U))
    directory=os.add_dll_directory(str(Path(b['frames_DLL']).parent)); lib=C.CDLL(b['frames_DLL'])
    unit=bind(lib,'jp_test_vector_unit_word',U,P,P); atan=bind(lib,'angle_arc_tan2',I,F,F)
    ram=bytearray(16<<20); image=binary.read_bytes(); ram[0x10000:0x10000+len(image)]=image
    rng=random.Random(0xe101); calls={'vector_unit':0,'angle_arc_tan2':0}; checks=0; last={}
    def check(ok,label):
        nonlocal checks
        if not ok: (d/'mismatch.json').write_text(json.dumps(dict(label=label,last=last),indent=2)+'\n')
        assert ok,label; checks+=1
    def execute(name,bank,regs=(),floats=()):
        fp=Fpu(); fp.fpscr=0x40001|(bank<<21)
        inactive=rng.randbytes(64);fp.banks[bank^1][:]=struct.unpack('<16I',inactive)
        for i,v in enumerate(floats):fp.banks[bank][4+i]=v
        s=ex.State();s.pc=sym[name];s.pr=0x8cfed000;s.r[15]=0x8cf00000;s.sr=0x70000000
        for i,v in regs:s.r[i]=v
        reference(ram,s,fpu=fp,vector_instruction=service,special={'gbr':0,'r_bank':[0]*8},instruction_budget=5000)
        check(s.r[15]==0x8cf00000,'Original stack restored')
        check((fp.fpscr>>21)&1==bank and words(fp.banks[bank^1])==inactive,'Original bank/inactive registers preserved')
        calls[name]+=1;return s,fp
    edges=[0,0x80000000,1,0x80000001,0x7fffff,0x800000,0x3f800000,0xbf800000,
           0x7f7fffff,0xff7fffff,0x7f800000,0xff800000,0x7f800001,0x7fc12345]
    vectors=[(v,v,v) for v in edges]+[(0x3f800000,0x40000000,0x40400000)]
    vectors += [tuple(rng.getrandbits(32) for _ in range(3)) for _ in range(256)]
    for bank in (0,1):
        for values in vectors:
            for alias in (False,True):
                last=dict(function='vector_unit',bank=bank,values=[hex(v) for v in values],alias=alias)
                raw=b'\xa5'*16+words(values)+b'\x5c'*44
                host=C.create_string_buffer(raw,len(raw)); guest=0x8cd00000
                ram[0xd00000:0xd00000+len(raw)]=raw
                out=16 if alias else 40
                _,fp=execute('vector_unit',bank,((4,guest+16),(5,guest+out)))
                actual=unit(C.addressof(host)+16,C.addressof(host)+out)
                expected=fp.banks[bank][0]
                last.update(actual=hex(actual),expected=hex(expected))
                check(actual==expected,'Whole original vector reciprocal return bits')
                check(bytes(host)==bytes(ram[0xd00000:0xd00000+len(raw)]),'Complete output/input bytes and guards')
    # Finite coordinates only: cover every table interval, each octant,
    # zero/negative zero, exact diagonals and strongly unequal magnitudes.
    pairs=[]
    for index in range(513):
        for extra in (0.,0.375):
            y=(index+extra)/512.
            if y>1:continue
            for sy,sx in ((1.,1.),(-1.,1.),(1.,-1.),(-1.,-1.)):
                pairs.extend(((sy*y,sx),(sy,sx*y)))
    pairs += [(0.,0.),(-0.,0.),(0.,-0.),(-0.,-0.),(1e-30,1e30),(1e30,1e-30)]
    for bank in (0,1):
        for y,x in pairs:
            values=struct.unpack('<2I',struct.pack('<2f',y,x))
            last=dict(function='angle_arc_tan2',bank=bank,values=[hex(v) for v in values])
            s,_=execute('angle_arc_tan2',bank,floats=values)
            actual=atan(y,x)&0xffffffff;last.update(actual=hex(actual),expected=hex(s.r[0]))
            check(actual==s.r[0],'Whole original finite angle lookup return')
    for p,h in b['kept_objects_sha256'].items():check(sha(p)==h,'Preserved native baseline '+Path(p).name)
    report=dict(status='VERIFIED',checks=checks,calls=calls,whole_original_calls=sum(calls.values()),
        original_machine_function_hooks=False,reference_sha256=hashes,original_binary_sha256=sha(binary),
        numeric_model_sha256=sha(numeric),frames_DLL_sha256=sha(b['frames_DLL']),
        build_metadata_sha256=sha(a.build/'verification.json'),verifier_sha256=sha(__file__),
        both_floating_banks=True,vector_input_output_aliasing=True,complete_vector_guards_compared=True,
        finite_angle_domain=True,nonfinite_angle_domain_qualified=False,
        camera_step_runtime_verified=False,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:report[k] for k in ('status','checks','calls')}));directory.close()


if __name__=='__main__':main()
