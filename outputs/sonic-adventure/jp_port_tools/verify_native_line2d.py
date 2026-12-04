"""Compare complete original line calls and SQ packets with the native producer.

This is a software instruction-model comparison, not Dreamcast hardware or
GPU validation. Invalid original callers are tested only on the native side.
"""
import argparse,ctypes as C,hashlib,json,random,re,struct,sys
from pathlib import Path
from primitive_reference import make_reference
from camera_reference_numeric import service_for

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def words(v):return struct.pack('<'+'I'*len(v),*v)
class Poly(C.Structure):
    _fields_=[('p',C.c_void_p),('col',C.c_void_p),('tex',C.c_void_p),('num',C.c_uint32)]

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','line-build','binary','numeric-dll','output'):
        ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();d=a.build.resolve();p=r/'outputs/sonic-adventure'
    assert not a.output.exists();u=r/'work/sonic-adventure/reshaped-sonic-adventure-review'
    b=json.loads((d/'verification.json').read_bytes());line=json.loads((a.line_build/'verification.json').read_bytes())
    assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    assert sha(a.binary)==line['original_binary_sha256']
    pin=json.loads((p/'jp_port_tools/jp_camera_external_inputs.json').read_bytes())
    assert sha(a.numeric_dll)==pin['numerical_model_DLL_sha256']
    for n,h in line['original_source_sha256'].items():assert sha(u/n)==h
    assert sha(p/'jp_port_tools/build_native_line2d.py')==line['authored_builder_sha256']
    assert sha(a.line_build/'line2d.obj')==line['object_sha256']
    assert str((a.line_build/'line2d.obj').resolve()) in b['kept_objects_sha256']
    lib=C.CDLL(b['frames_DLL']);U=C.c_uint32;I=C.c_int32;F=C.c_float;P=C.c_void_p
    def bind(n,result,*args):
        f=getattr(lib,n);f.restype=result;f.argtypes=list(args);return f
    init=bind('jp_queue_initialize',I,C.c_size_t);reset=bind('jp_queue_reset_frame',I)
    shutdown=bind('jp_queue_shutdown',None);status=bind('jp_queue_status',I)
    used=bind('jp_queue_committed_bytes',C.c_size_t,U);data=bind('jp_queue_data',P,U)
    setctx=bind('jp_queue_set_context',I,U,C.POINTER(U));getctx=bind('jp_queue_get_context',I,U,C.POINTER(U))
    draw=bind('njDrawLine2D',None,P,I,F,U);control=U.in_dll(lib,'_nj_control_3d_flag_')
    sys.path.insert(0,str(p));import verify_startup as executor
    from verify_fpu_cleanup_transfer import Fpu
    reference,reference_hashes=make_reference(executor)
    numeric=C.CDLL(str(a.numeric_dll.resolve())).sa_sh4_vector_numeric
    numeric.restype=I;numeric.argtypes=[U,C.POINTER(Fpu),U];service=service_for(numeric)
    table={n:int(v,16) for v,n in re.findall(r'^(0x[0-9a-f]+)\s+(\S+)',(u/'config/1st_read/symbols.txt').read_text(),re.M)}
    BASE=0x8c000000;CTX=0x8cd00000;CURSORS=0x8cd00200;COLOR=0x8cd00400
    POLY=0x8cd01000;VERT=0x8cd02000;COL=0x8cd04000;TEX=0x8cd05000
    ram=bytearray(16<<20);raw=a.binary.read_bytes();ram[0x10000:0x10000+len(raw)]=raw
    def store(addr,v):ram[addr-BASE:addr-BASE+len(v)]=v
    def iw(addr,v):store(addr,words(v))
    def word(addr):return struct.unpack_from('<I',ram,addr-BASE)[0]
    iw(table['_nj_current_ctx_'],[CTX]);iw(table['_nj_vertex_buffer_'],[CURSORS]);iw(table['_nj_color_mode_'],[COLOR])
    bases=[0x8cd10000+i*0x10000 for i in range(5)];indices=[0,2,4,1,3]
    mmio={0xff000038:0,0xff00003c:0}
    for base in bases:
        at=(base&0x3ffffff)|0xe0000000
        mmio.update({addr:0xde000000+(addr&31) for addr in range(at,at+65536,4)})
    rng=random.Random(0x4c494e45);checks=0;packet_words=0;calls=0;captured=[];seen=set();coverage=set()
    entries={table[n]:n for n in line['functions']}
    def check(ok,label):
        nonlocal checks
        checks+=1;assert ok,label
    def trace(pc,op,*rest):
        if pc in entries:seen.add(entries[pc])
    def pref(addr):
        if addr&0xf0000000==0xe0000000:captured.append((addr,[mmio[addr+4*j] for j in range(8)]))
    check(init(16<<20)==0,'initialize')
    for bank in range(2):
      for textured in range(2):
       for trans in range(2):
        for mode in range(3):
         for case in range(24):
            check(reset()==0,'reset')
            for i,j in enumerate(indices):iw(CURSORS+4*j,[bases[i]])
            headers=[rng.getrandbits(32) for _ in range(4)];iw(CTX+144,headers)
            check(setctx(0,(U*4)(*headers))==0,'context')
            control.value=[0,0x400,0x1000,0x1400][case%4];iw(table['_nj_control_3d_flag_'],[control.value])
            segments=[1,2,3,5,8][case%5];n=segments if mode==0 else segments+1;count=2*n if mode==0 else n
            positions=[]
            for i in range(count):
                positions.extend(([float(i*3),2.] if case%6==0 else [2.,float(i*3)] if case%6==1 else
                                  [float(i),float(i)] if case%6==2 else [1.,1.] if case%6==3 else
                                  [rng.uniform(-1000,1000),rng.uniform(-1000,1000)]))
            point_raw=struct.pack('<'+'f'*len(positions),*positions);cols=rng.randbytes(count*4);uv=rng.randbytes(count*4)
            arenas=[C.create_string_buffer(b'\xa5'*32+x+b'\x5a'*32) for x in (point_raw,cols,uv)]
            before=[bytes(x) for x in arenas];poly=Poly(*[C.addressof(x)+32 for x in arenas],count);poly_before=bytes(poly)
            store(VERT,point_raw);store(COL,cols);store(TEX,uv);iw(POLY,[VERT,COL,TEX,count])
            priword=[0xc0000000,0xbf000000,0xbf800000,0,0x7f800000,0xff800000,0x7fbfffff,0x80000000][case%8]
            pri=struct.unpack('<f',words([priword]))[0];attr=mode|(0x80000000 if textured else 0)|(0x40 if trans else 0)
            captured.clear();repeats=2 if case%8==0 else 1;prefix=b''
            for repeat in range(repeats):
                f=Fpu();f.fpscr=0x40001|(bank<<21);f.banks[bank][4]=priword
                f.banks[bank^1][:]=[rng.getrandbits(32) for _ in range(16)];inactive=list(f.banks[bank^1])
                s=executor.State();s.pc=table['njDrawLine2D'];s.pr=0x8cfed000;s.sr=0x70000000;s.r[15]=0x8cf00000
                s.r[4]=POLY;s.r[5]=n;s.r[6]=attr
                reference(ram,s,fpu=f,mmio=mmio,vector_instruction=service,cache_prefetch=pref,trace=trace,instruction_budget=1000000)
                calls+=1;check(s.r[15]==0x8cf00000 and list(f.banks[bank^1])==inactive,'original stack/inactive bank')
                draw(C.byref(poly),n,pri,attr);check(status()==0,'native queue state')
                length=word(CURSORS+4*indices[trans])-bases[trans]
                check(length==(repeat+1)*(32+128*segments) and used(trans)==length,'complete bound/committed length')
                hostraw=C.string_at(data(trans),length);check(hostraw.startswith(prefix),'previous batch preserved');prefix=hostraw
                host=struct.unpack('<'+'I'*(length//4),hostraw)
                packets={addr-((bases[trans]&0x3ffffff)|0xe0000000):v for addr,v in captured}
                check(set(packets)==set(range(0,length,32)),'every original SQ packet captured')
                for offset,row in packets.items():
                    is_header=offset%(32+128*segments)==0
                    defined=range(4 if textured else 3) if is_header else ([0,1,2,3,4,5,6] if textured else [0,1,2,3,6])
                    for j in range(8):
                        actual=host[offset//4+j]
                        if j in defined:
                            check(actual==row[j],('packet',bank,textured,trans,mode,case,repeat,offset,j,hex(actual),hex(row[j])));packet_words+=1
                        else:check(actual==0,'undefined native words zero')
                for i,j in enumerate(indices):check(word(CURSORS+4*j)-bases[i]==used(i),'all five list lengths')
                out=(U*4)();check(getctx(0,out)==0 and list(out)==[word(CTX+144+4*i) for i in range(4)],'complete context')
            check(bytes(poly)==poly_before and all(bytes(x)==v for x,v in zip(arenas,before)),'borrowed inputs and guards preserved')
            coverage.add((bank,textured,trans,mode))
         print('line modes passed',bank,textured,trans,mode,flush=True)
    check(seen==set(line['functions']),'all eleven original bodies reached')
    check(reset()==0,'reset for guards');tiny=C.create_string_buffer(64);ptr=C.addressof(tiny)
    valid=Poly(ptr,ptr,ptr,2);badp=Poly(None,ptr,ptr,2);badc=Poly(ptr,None,ptr,2);badt=Poly(ptr,ptr,None,2)
    invalid=[(None,1,0),(C.byref(badp),1,0),(C.byref(badc),1,0),(C.byref(badt),1,0x80000000)]
    invalid += [(C.byref(valid),n,mode) for n,mode in [(0,0),(-1,0),(0x7fffffff,0),(1,1),(1,2),(2,3),(2,15)]]
    for ptr,n,attr in invalid:
        draw(ptr,n,-2.,attr);check(status()==0 and all(used(i)==0 for i in range(5)),'invalid caller emits nothing')
    shutdown();check(init(4096)==0,'small budget')
    draw(C.byref(valid),1000,-2.,0);check(status()==4 and all(used(i)==0 for i in range(5)),'reserve fails before input reads or writes')
    shutdown()
    result=dict(status='PASS',checks=checks,original_calls=calls,defined_packet_words_compared=packet_words,
        coverage_groups=len(coverage),all_original_bodies_reached=sorted(seen),native_invalid_cases=len(invalid),
        native_budget_preflight=True,original_function_hooks=False,software_instruction_model=True,physical_hardware_validation=False,
        build=str(d),frames_DLL_sha256=b['frames_DLL_sha256'],line_build=str(a.line_build.resolve()),
        original_binary_sha256=sha(a.binary),numeric_DLL_sha256=sha(a.numeric_dll),reference_hashes=reference_hashes,
        verifier_sha256=sha(__file__),playable=False,overall_completion_percent=10)
    a.output.mkdir(parents=True);(a.output/'verification.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(checks=checks,original_calls=calls,packet_words=packet_words)))

if __name__=='__main__':main()
