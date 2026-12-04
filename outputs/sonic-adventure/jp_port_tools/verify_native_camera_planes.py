"""Compare all five complete SDK plane calls with the pinned Japanese image."""
import argparse,collections,ctypes as C,hashlib,json,os,random,re,struct,sys
from pathlib import Path
from native_packet_test_support import bind
from camera_reference_numeric import service_for
P,I,U=C.c_void_p,C.c_int32,C.c_uint32
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def words(v):return struct.pack('<'+'I'*len(v),*v)
def floats(v):return struct.pack('<'+'f'*len(v),*v)

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','binary','numeric-dll','output'):ap.add_argument('--'+n,dest=n.replace('-','_'),type=Path,required=True)
    ap.add_argument('--plane-baseline',type=Path)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    current=json.loads((a.build/'verification.json').read_bytes());assert sha(current['frames_DLL'])==current['frames_DLL_sha256']
    b=current
    if a.plane_baseline:
        baseline=a.plane_baseline.resolve();b=json.loads((baseline/'verification.json').read_bytes())
        assert Path(current['baseline']).resolve()==baseline and current['baseline_receipt_sha256']==sha(baseline/'verification.json')
        for p,h in b['new_objects_sha256'].items():assert current['kept_objects_sha256'][p]==h==sha(p)
    assert sha(r/'outputs/sonic-adventure/jp_port_tools/build_native_camera_planes.py')==b['authored_builder_sha256']
    assert sha(r/'outputs/sonic-adventure/native/test_native_camera_planes.c')==b['authored_test_source_sha256']
    pin=json.loads((r/'outputs/sonic-adventure/jp_port_tools/jp_camera_external_inputs.json').read_bytes())
    assert sha(a.binary)==pin['original_binary_sha256']==b['original_binary_sha256'] and sha(a.numeric_dll)==pin['numerical_model_DLL_sha256']
    sp=r/'work/sonic-adventure/reshaped-sonic-adventure-review/config/1st_read/symbols.txt';assert sha(sp)==pin['files_sha256']['config/1st_read/symbols.txt']
    symbols={n:int(at,16) for at,n in re.findall(r'^(0x[0-9a-f]+)\s+(\S+)\s*$',sp.read_text(),re.M)}
    sys.path.insert(0,str(r/'outputs/sonic-adventure'));import verify_startup as executor
    from model_reference import make_reference
    from verify_fpu_cleanup_transfer import Fpu
    reference,hashes=make_reference(executor);service=service_for(bind(C.CDLL(str(a.numeric_dll.resolve())),'sa_sh4_vector_numeric',I,U,P,U))
    directory=os.add_dll_directory(str(Path(current['frames_DLL']).parent));lib=C.CDLL(current['frames_DLL'])
    ram=bytearray(16<<20);image=a.binary.read_bytes();ram[0x10000:0x10000+len(image)]=image;BASE=0x8c000000
    def put(at,data):ram[at-BASE:at-BASE+len(data)]=data
    def get(at,n):return bytes(ram[at-BASE:at-BASE+n])
    checks=0;calls=collections.Counter();last={};rng=random.Random(0x504c414e);seen=set();paths=collections.Counter()
    entries={symbols[n]:n for n in b['functions']+['njInvertSqrt']}
    branches={0x8c622358:'line_parallel',0x8c62237a:'line_nonparallel',0x8c622648:'planes_parallel',0x8c622684:'planes_nonparallel',
        0x8c622730:'intersection_z_axis',0x8c62278a:'intersection_y_axis',0x8c6227c8:'intersection_x_zero_plane'}
    def trace(pc,*_):
        if pc in entries:seen.add(entries[pc])
        if pc in branches:paths[branches[pc]]+=1
    def check(ok,label):
        nonlocal checks
        if not ok:(d/'mismatch.json').write_text(json.dumps(dict(label=label,last=last),indent=2)+'\n')
        assert ok,label;checks+=1
    def match(actual,expected,label):
        if actual!=expected:last.update(actual=actual.hex(),expected=expected.hex())
        check(actual==expected,label)
    def execute(name,bank,regs):
        fp=Fpu();fp.fpscr=0x40001|(bank<<21);inactive=rng.randbytes(64);fp.banks[bank^1][:]=struct.unpack('<16I',inactive)
        s=executor.State();s.pc=symbols[name];s.pr=0x8cfed000;s.r[15]=0x8cf00000;s.sr=0x70000000
        for n,v in regs.items():s.r[n]=v
        reference(ram,s,fpu=fp,vector_instruction=service,special={'gbr':0,'r_bank':[0]*8},trace=trace,instruction_budget=50000)
        check(s.r[15]==0x8cf00000 and (fp.fpscr>>21)&1==bank,'Original stack and selected floating bank restored '+name)
        match(words(fp.banks[bank^1]),inactive,'Original inactive floating bank preserved '+name);calls[name]+=1
        return s,fp
    predicates={n:bind(lib,n,I,P,P) for n in ('njIsParalellL2PL','njIsParalellPL2PL')}
    word_return=bind(lib,'jp_test_camera_plane_word',U,U,P,P,P)
    normals=[((1,0,0),(1,0,0)),((1,0,0),(-1,0,0)),((0,0,0),(0,0,0)),((1,0,0),(0,1,0)),
        ((1,0,0),(0,0,1)),((0,1,0),(0,0,1)),((1,0,0),(0,1,1)),((1,1,0),(1,-1,0))]
    edge=[0,0x80000000,1,0x80000001,0x800000,0x3f800000,0xbf800000,0x7f7fffff,0x7f800000,0xff800000,0x7f800001,0x7fbfffff,0x7fc12345]
    guest=0x8cd10000
    for bank in (0,1):
      for case in range(256):
        positions=[[rng.uniform(-1000,1000) for _ in range(3)] for _ in range(2)]
        vectors=[[rng.uniform(-3,3) for _ in range(3)] for _ in range(2)]
        if case<64:vectors=list(normals[case%len(normals)])
        values=[floats(positions[i]+list(vectors[i])) for i in range(2)]
        if 64<=case<112:
            values=[words([edge[(case+i*3+j)%len(edge)] for j in range(6)]) for i in range(2)]
        if case>=192:values=[rng.randbytes(24),rng.randbytes(24)]
        raw=bytearray(rng.randbytes(160));raw[16:40]=values[0];raw[80:104]=values[1]
        for name,predicate in predicates.items():
            arena=C.create_string_buffer(bytes(raw),160);put(guest,raw)
            last=dict(function=name,bank=bank,case=case,inputs=[v.hex() for v in values])
            s,_=execute(name,bank,{4:guest+16,5:guest+80})
            check(predicate(C.addressof(arena)+16,C.addressof(arena)+80)==s.r[0],'Whole original plane predicate return '+name)
            match(bytes(arena),bytes(raw),'Native predicate preserves complete input arena '+name)
            match(get(guest,160),bytes(raw),'Original predicate preserves complete input arena '+name)
        for operation,name in enumerate(('njDistanceL2PL','njDistanceP2PL','njDistancePL2PL')):
          for output in (None,16,80,120):
            arena=C.create_string_buffer(bytes(raw),160);put(guest,raw)
            last=dict(function=name,bank=bank,case=case,output=output,inputs=[v.hex() for v in values])
            _,fp=execute(name,bank,{4:guest+16,5:guest+80,6:guest+output if output is not None else 0})
            actual=word_return(operation,C.addressof(arena)+16,C.addressof(arena)+80,C.addressof(arena)+output if output is not None else None)
            check(actual==fp.banks[bank][0],('Whole original plane distance return word',name,hex(actual),hex(fp.banks[bank][0])))
            match(bytes(arena),get(guest,160),'Complete original/native output, aliased input, untouched bytes and guards '+name)
    check(set(paths)==set(branches.values()),'Original line parallel/nonparallel and all three plane intersection branches observed')
    check(seen==set(b['functions']+['njInvertSqrt']),'Original complete five-function family and actual inverse-root dependency observed')
    for p,h in current['kept_objects_sha256'].items():check(sha(p)==h,'Preserved qualified object '+Path(p).name)
    report=dict(status='VERIFIED_WHOLE_ORIGINAL_CAMERA_PLANE_CALLS',checks=checks,total_original_calls=sum(calls.values()),original_calls=dict(calls),
        observed_original_entries=sorted(seen),observed_original_branches=dict(paths),both_floating_banks=True,original_game_function_hooks=False,
        frames_DLL_sha256=current['frames_DLL_sha256'],build_receipt_sha256=sha(a.build/'verification.json'),verifier_sha256=sha(__file__),
        plane_reference_receipt_sha256=sha((a.plane_baseline or a.build)/'verification.json'),
        original_binary_sha256=sha(a.binary),numerical_model_DLL_sha256=sha(a.numeric_dll),reference_sha256=hashes,
        scheduled_camera_task_linked=False,live_gameplay_verified=False,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({n:report[n] for n in ('status','checks','total_original_calls','original_calls')}));directory.close()

if __name__=='__main__':main()
