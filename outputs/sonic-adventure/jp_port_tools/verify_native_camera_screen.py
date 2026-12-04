"""Whole pinned original screen-projection/material calls on the combined Frame."""
import argparse,collections,ctypes as C,hashlib,json,os,random,re,struct,sys
from pathlib import Path
from native_packet_test_support import bind
from camera_reference_numeric import service_for
P,I,U,F=C.c_void_p,C.c_int32,C.c_uint32,C.c_float
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def words(v):return struct.pack('<'+'I'*len(v),*v)
def floats(v):return struct.pack('<'+'f'*len(v),*v)

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','binary','numeric-dll','task-audit','output'):ap.add_argument('--'+n,dest=n.replace('-','_'),type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    b=json.loads((a.build/'verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    assert sha(r/'outputs/sonic-adventure/jp_port_tools/build_native_camera_screen.py')==b['authored_builder_sha256']
    assert sha(r/'outputs/sonic-adventure/native/jp_native_project_screen.c')==b['sources']['project_screen']['source_sha256']
    pin=json.loads((r/'outputs/sonic-adventure/jp_port_tools/jp_camera_external_inputs.json').read_bytes());assert sha(a.binary)==pin['original_binary_sha256'] and sha(a.numeric_dll)==pin['numerical_model_DLL_sha256']
    symbols_file=r/'work/sonic-adventure/reshaped-sonic-adventure-review/config/1st_read/symbols.txt';assert sha(symbols_file)==pin['files_sha256']['config/1st_read/symbols.txt']
    symbols={n:int(at,16) for at,n in re.findall(r'^(0x[0-9a-f]+)\s+(\S+)\s*$',symbols_file.read_text(),re.M)}
    sys.path.insert(0,str(r/'outputs/sonic-adventure'));import verify_startup as executor
    from model_reference import make_reference
    from verify_fpu_cleanup_transfer import Fpu
    reference,hashes=make_reference(executor);service=service_for(bind(C.CDLL(str(a.numeric_dll.resolve())),'sa_sh4_vector_numeric',I,U,P,U))
    directory=os.add_dll_directory(str(Path(b['frames_DLL']).parent));lib=C.CDLL(b['frames_DLL'])
    ram=bytearray(16<<20);image=a.binary.read_bytes();ram[0x10000:0x10000+len(image)]=image;BASE=0x8c000000
    def put(at,data):ram[at-BASE:at-BASE+len(data)]=data
    def get(at,n):return bytes(ram[at-BASE:at-BASE+n])
    def addr(n):return C.addressof((C.c_ubyte*1).in_dll(lib,n))
    rng=random.Random(0x5343524e);checks=0;last={};calls=collections.Counter();seen=set()
    entries={symbols[n]:n for n in ('njProjectScreen','draw_set_material','njSetConstantMaterial')}
    def trace(pc,*_):
        if pc in entries:seen.add(entries[pc])
    def check(ok,label):
        nonlocal checks
        if not ok:(d/'mismatch.json').write_text(json.dumps(dict(label=label,last=last),indent=2)+'\n')
        assert ok,label;checks+=1
    def match(actual,expected,label):
        if actual!=expected:last.update(actual=actual.hex(),expected=expected.hex())
        check(actual==expected,label)
    def execute(name,bank,regs,matrix,params=()):
        fp=Fpu();fp.fpscr=0x40001|(bank<<21);fp.banks[bank^1][:]=struct.unpack('<16I',matrix)
        for i,v in enumerate(params):fp.banks[bank][4+i]=v
        s=executor.State();s.pc=symbols[name];s.pr=0x8cfed000;s.r[15]=0x8cf00000;s.sr=0x70000000
        for n,v in regs.items():s.r[n]=v
        reference(ram,s,fpu=fp,vector_instruction=service,special={'gbr':0,'r_bank':[0]*8},trace=trace,instruction_budget=10000)
        check(s.r[15]==0x8cf00000 and (fp.fpscr>>21)&1==bank,'Original stack/selected bank restored '+name)
        match(words(fp.banks[bank^1]),matrix,'Original inactive matrix bank unchanged '+name);calls[name]+=1
    project=bind(lib,'njProjectScreen',None,P,P,P);material=bind(lib,'draw_set_material',None,F,F,F,F)
    active=bind(lib,'jp_ninja_current_matrix_storage',P);init=bind(lib,'njInitMatrix',None,P,I,I)
    identity=floats([1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]);stack=C.create_string_buffer(bytes(4096),4096);init(C.addressof(stack)+64,32,0)
    regions=[(addr(n),size) for n,size in (('_nj_screen_',20),('_nj_scr_aspect_x_',4),('_nj_scr_aspect_y_',4),('_nj_constant_material_',16))]
    saved=[(p,C.string_at(p,n)) for p,n in regions]
    edge=[0,0x80000000,1,0x80000001,0x800000,0x3f800000,0xbf800000,0x7f7fffff,0x7f800000,0xff800000,0x7fc12345]
    try:
        for bank in (0,1):
          for memory in (0,1):
           for overlap in (0,4,32):
            for case in range(128):
                matrix=identity if case<32 else floats([rng.uniform(-4.,4.) for _ in range(16)])
                point=words([edge[case%len(edge)],edge[(case+3)%len(edge)],edge[(case+6)%len(edge)]]) if case<32 else floats([rng.uniform(-1000,1000) for _ in range(3)])
                arena=bytearray(rng.randbytes(96));arena[16:28]=point;host=C.create_string_buffer(bytes(arena),96);guest=0x8cd10000;put(guest,arena)
                m=C.create_string_buffer(b'\xa5'*16+matrix+b'\xa5'*16,96);matrix_guest=0x8cd20010;put(matrix_guest-16,bytes(m));C.memmove(active(),matrix,64)
                screen=floats([rng.uniform(100,1500),640.,480.,rng.uniform(-500,500),rng.uniform(-500,500)])
                aspect=floats([rng.uniform(-2.,2.),rng.uniform(-2.,2.)])
                C.memmove(addr('_nj_screen_'),screen,20);put(symbols['_nj_screen_'],screen)
                for i,n in enumerate(('_nj_scr_aspect_x_','_nj_scr_aspect_y_')):
                    raw=aspect[i*4:i*4+4];C.memmove(addr(n),raw,4);put(symbols[n],raw)
                pointers=tuple(P.in_dll(lib,n).value for n in ('_nj_current_matrix_ptr_','_nj_base_matrix_ptr_'))
                last=dict(function='njProjectScreen',bank=bank,memory=memory,overlap=overlap,case=case)
                execute('njProjectScreen',bank,{4:matrix_guest if memory else 0,5:guest+16,6:guest+16+overlap},matrix)
                project(C.addressof(m)+16 if memory else None,C.addressof(host)+16,C.addressof(host)+16+overlap)
                match(bytes(host),get(guest,96),'Whole original projection output, overlapped input and guards')
                match(C.string_at(active(),64),matrix,'Projection preserves actual live native matrix')
                match(bytes(m),b'\xa5'*16+matrix+b'\xa5'*16,'Projection preserves memory matrix and guards')
                check(tuple(P.in_dll(lib,n).value for n in ('_nj_current_matrix_ptr_','_nj_base_matrix_ptr_'))==pointers and I.in_dll(lib,'_stack_size_').value==1,'Projection preserves native matrix ownership and depth')
                match(C.string_at(addr('_nj_screen_'),20),screen,'Projection preserves shared screen')
        for bank in (0,1):
          for case in range(128):
            values=[rng.uniform(-2.,2.) for _ in range(4)];raw=floats(values)
            last=dict(function='draw_set_material',bank=bank,case=case)
            execute('draw_set_material',bank,{},identity,struct.unpack('<4I',raw));material(*struct.unpack('<4f',raw))
            match(C.string_at(addr('_nj_constant_material_'),16),get(symbols['_nj_constant_material_'],16),'Whole original material helper changes actual shared SDK material')
            match(C.string_at(addr('_nj_constant_material_'),16),raw,'Material retains all four argument words in order')
    finally:
        for p,raw in saved:C.memmove(p,raw,len(raw))
    task=json.loads((a.task_audit/'verification.json').read_bytes())
    check(task['baseline_receipt_sha256']==sha(a.build/'verification.json'),'Full task audit uses this provider build')
    check(task['missing']==['njDistanceL2PL','njDistancePL2PL','njDrawLine2D','polygon_find_model_heights'],'Full original camera task retains exactly four real missing providers')
    check(len(task['functions'])==25 and all(c['exit_code']==0 for c in task['commands'][:-1]),'Complete 25-body original scheduled task closure compiles without diagnostics')
    for p,h in b['kept_objects_sha256'].items():check(sha(p)==h,'Preserved qualified object '+Path(p).name)
    report=dict(status='VERIFIED_WHOLE_ORIGINAL_SCREEN_MATERIAL_CALLS',checks=checks,total_original_calls=sum(calls.values()),original_calls=dict(calls),
        original_game_function_hooks=False,both_floating_banks=True,observed_original_entries=sorted(seen),
        frames_DLL_sha256=b['frames_DLL_sha256'],build_receipt_sha256=sha(a.build/'verification.json'),task_audit_receipt_sha256=sha(a.task_audit/'verification.json'),
        original_binary_sha256=sha(a.binary),numerical_model_DLL_sha256=sha(a.numeric_dll),reference_sha256=hashes,verifier_sha256=sha(__file__),
        scheduled_task_linked=False,scheduled_task_executed=False,remaining_task_providers=task['missing'],playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:report[k] for k in ('status','checks','total_original_calls','original_calls')}));directory.close()

if __name__=='__main__':main()
