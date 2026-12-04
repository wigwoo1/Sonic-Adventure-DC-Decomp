"""Whole original height queries and shared asin/acos numeric-owner checks."""
import argparse,collections,ctypes as C,hashlib,json,os,random,re,struct,sys
from pathlib import Path
from native_packet_test_support import bind
from camera_reference_numeric import service_for,sqrt_word
P,I,U,F,H=C.c_void_p,C.c_int32,C.c_uint32,C.c_float,C.c_uint16
class Mesh(C.Structure):_fields_=[('kind',H),('count',H),('indices',P),('attrs',P),('normals',P),('colors',P),('uv',P)]
class Model(C.Structure):_fields_=[('points',P),('normals',P),('point_count',I),('meshes',P),('materials',P),('mesh_count',H),('material_count',H),('center',F*3),('radius',F)]
class Object(C.Structure):_fields_=[('flags',U),('model',P),('pos',F*3),('ang',I*3),('scale',F*3),('child',P),('sibling',P)]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def words(v):return struct.pack('<'+'I'*len(v),*v)
def floats(v):return struct.pack('<'+'f'*len(v),*v)

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','binary','numeric-dll','task-audit','output'):ap.add_argument('--'+n,dest=n.replace('-','_'),type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    b=json.loads((a.build/'verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    assert sha(r/'outputs/sonic-adventure/jp_port_tools/build_native_model_heights.py')==b['authored_builder_sha256']
    assert sha(r/'outputs/sonic-adventure/native/jp_native_camera_asin_extension.inc')==b['math_extension_sha256']
    assert sha(r/'outputs/sonic-adventure/native/test_native_model_heights.c')==b['test_source_sha256']
    assert sha(r/'outputs/sonic-adventure/native/jp_ninja_camera_math_rz.c')==b['reused_math_source_sha256']
    pin=json.loads((r/'outputs/sonic-adventure/jp_port_tools/jp_camera_external_inputs.json').read_bytes());assert sha(a.binary)==pin['original_binary_sha256']==b['original_binary_sha256'] and sha(a.numeric_dll)==pin['numerical_model_DLL_sha256']
    sp=r/'work/sonic-adventure/reshaped-sonic-adventure-review/config/1st_read/symbols.txt';assert sha(sp)==pin['files_sha256']['config/1st_read/symbols.txt']
    symbols={n:int(at,16) for at,n in re.findall(r'^(0x[0-9a-f]+)\s+(\S+)\s*$',sp.read_text(),re.M)}
    sys.path.insert(0,str(r/'outputs/sonic-adventure'));import verify_startup as executor
    from model_reference import make_reference
    from verify_fpu_cleanup_transfer import Fpu
    reference,hashes=make_reference(executor);service=service_for(bind(C.CDLL(str(a.numeric_dll.resolve())),'sa_sh4_vector_numeric',I,U,P,U))
    directory=os.add_dll_directory(str(Path(b['frames_DLL']).parent));lib=C.CDLL(b['frames_DLL'])
    ram=bytearray(16<<20);image=a.binary.read_bytes();ram[0x10000:0x10000+len(image)]=image;BASE=0x8c000000
    def put(at,raw):ram[at-BASE:at-BASE+len(raw)]=raw
    def get(at,n):return bytes(ram[at-BASE:at-BASE+n])
    def addr(n):return C.addressof((C.c_ubyte*1).in_dll(lib,n))
    checks=0;calls=collections.Counter();last={};seen=set();rng=random.Random(0x48454947);outcomes=collections.Counter()
    entries={symbols[n]:n for n in b['functions']+['asinf','acosf','njUnitVector','njScalor']}
    def trace(pc,*_):
        if pc in entries:seen.add(entries[pc])
    def check(ok,label):
        nonlocal checks
        if not ok:(d/'mismatch.json').write_text(json.dumps(dict(label=label,last=last),indent=2)+'\n')
        assert ok,label;checks+=1
    def match(actual,expected,label):
        if actual!=expected:last.update(actual=actual.hex(),expected=expected.hex())
        check(actual==expected,label)
    def execute(name,bank,regs,params=(),matrix=None):
        fp=Fpu();fp.fpscr=0x40001|(bank<<21);inactive=matrix if matrix is not None else rng.randbytes(64);fp.banks[bank^1][:]=struct.unpack('<16I',inactive)
        for i,v in enumerate(params):fp.banks[bank][4+i]=v
        s=executor.State();s.pc=symbols[name];s.pr=0x8cfed000;s.r[15]=0x8cf00000;s.sr=0x70000000
        for n,v in regs.items():s.r[n]=v
        reference(ram,s,fpu=fp,vector_instruction=service,special={'gbr':0,'r_bank':[0]*8},trace=trace,instruction_budget=500000)
        check(s.r[15]==0x8cf00000 and (fp.fpscr>>21)&1==bank,'Original stack and selected bank restored '+name)
        match(words(fp.banks[bank^1]),inactive,'Original inactive matrix bank restored '+name);calls[name]+=1;return s,fp
    error=I.in_dll(lib,'jp_sdk_math_errno');old_error=error.value
    asin=bind(lib,'jp_rz_camera_asin',U,U);acos=bind(lib,'jp_rz_camera_acos',U,U);root=bind(lib,'jp_rz_camera_sqrt',U,U)
    edge=[0,0x80000000,1,0x80000001,0x7fffff,0x800000,0x3effffff,0x3f000000,0x3f000001,0xbeffffff,0xbf000000,0xbf000001,0x3f7fffff,0x3f800000,0x3f800001,0xbf7fffff,0xbf800000,0xbf800001,0x7f7fffff,0x7f800000,0xff800000,0x7f800001,0x7fbfffff,0x7fc12345]
    inputs=edge+[rng.getrandbits(32) for _ in range(1024)]+[struct.unpack('<I',floats([rng.uniform(-1.25,1.25)]))[0] for _ in range(1024)]
    for value in inputs:check(root(value)==sqrt_word(value),'Retained shared FSQRT value service')
    for bank in (0,1):
      for value in inputs:
       for name,fn in (('asinf',asin),('acosf',acos)):
        last=dict(function=name,bank=bank,input=hex(value));error.value=31337;put(symbols['_errno'],struct.pack('<i',31337))
        _,fp=execute(name,bank,{},[value]);actual=fn(value)
        check(actual==fp.banks[bank][0],('Complete original scalar result',name,hex(actual),hex(fp.banks[bank][0])))
        match(struct.pack('<i',error.value),get(symbols['_errno'],4),'Complete original SDK errno '+name)
    print('Shared asin/acos owner and retained sqrt verified against pinned behavior.',flush=True)
    layout=(U*12)();bind(lib,'jp_test_model_height_layout',None,P)(layout)
    check(list(layout)==[C.sizeof(Object),Object.model.offset,Object.pos.offset,Object.ang.offset,Object.scale.offset,C.sizeof(Model),Model.meshes.offset,Model.mesh_count.offset,C.sizeof(Mesh),Mesh.indices.offset,76,32],'Independent native object/model/mesh/query layouts')
    query=bind(lib,'polygon_find_model_heights',I,P,P);init=bind(lib,'njInitMatrix',None,P,I,I);active=bind(lib,'jp_ninja_current_matrix_storage',P)
    identity=floats([1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]);stack=C.create_string_buffer(b'\xa7'*4096,4096);stack_guest=0x8cd20040
    def guarded(raw):return C.create_string_buffer(b'\xa5'*16+raw+b'\xa5'*16,len(raw)+32)
    for bank in (0,1):
      for kind in (0,0x4000,0x8000,0xc000):
       for flags in (7,6,0,3):
        for case in range(24):
            width=.04 if case==22 else 10.
            slope_x=(case%3-1)*.125;slope_z=(case%5-2)*.0625
            corners=[(-width,-width),(-width,width),(width,-width),(width,width)]
            points=[(x,level+slope_x*x+slope_z*z,z) for level in (0.,10.) for x,z in corners]
            if case==21:points=[(0.,x,z) for x,_,z in points]
            point_raw=floats([v for p in points for v in p]);point_host=guarded(point_raw);gp=0x8cd10010;put(gp-16,bytes(point_host))
            indices=[]
            for layer in (0,1):
                if kind==0:values=[layer*4+i for i in (0,1,2,1,3,2)];count=2
                elif kind==0x4000:values=[layer*4+i for i in range(4)];count=1
                else:values=[4|(0x8000 if case%2 else 0)]+[layer*4+i for i in range(4)];count=1
                raw=struct.pack('<'+'H'*len(values),*values);indices.append((guarded(raw),0x8cd14010+layer*0x1000,count))
            meshes=guarded(bytes(2*C.sizeof(Mesh)));gm=0x8cd13010;guest_meshes=bytearray(48)
            for layer,(index_host,gi,count) in enumerate(indices):
                mesh=Mesh.from_buffer(meshes,16+layer*C.sizeof(Mesh));mesh.kind=kind|layer;mesh.count=0 if case==23 else count;mesh.indices=C.addressof(index_host)+16
                struct.pack_into('<HH5I',guest_meshes,layer*24,mesh.kind,mesh.count,gi,0,0,0,0);put(gi-16,bytes(index_host))
            put(gm-16,b'\xa5'*16+guest_meshes+b'\xa5'*16)
            model_host=guarded(bytes(C.sizeof(Model)));model=Model.from_buffer(model_host,16);model.points=C.addressof(point_host)+16;model.point_count=8;model.meshes=C.addressof(meshes)+16;model.mesh_count=0 if case==20 else 2;model.radius=100.
            gmodel=0x8cd11010;model_raw=struct.pack('<IIiIIHH4f',gp,0,8,gm,0,model.mesh_count,0,0.,0.,0.,100.);put(gmodel-16,b'\xa5'*16+model_raw+b'\xa5'*16)
            object_host=guarded(bytes(C.sizeof(Object)));obj=Object.from_buffer(object_host,16);obj.flags=flags;obj.model=C.addressof(model_host)+16;obj.pos[:]=(5.,3.,-7.);obj.ang[:]=(0x1000,0x0800,0x0400);obj.scale[:]=(1.5,.75,2.)
            go=0x8cd12010;object_raw=struct.pack('<II3f3i3fII',flags,gmodel,*obj.pos,*obj.ang,*obj.scale,0,0);put(go-16,b'\xa5'*16+object_raw+b'\xa5'*16)
            native_inputs=[bytes(x) for x in (point_host,meshes,model_host,object_host)]+[bytes(x[0]) for x in indices]
            x=11. if case%5==4 else (10. if case%4==3 else 0.);z=0.;y=(-20.,-1.,0.,5.,10.,20.)[case%6]
            if not flags&1:x+=5.;z-=7.
            record=bytearray(rng.randbytes(76));record[:12]=floats([x,y,z]);q=guarded(bytes(record));gq=0x8cd16010;put(gq-16,bytes(q))
            init(C.addressof(stack)+64,32,0);C.memmove(active(),identity,64);C.memmove(C.addressof(stack)+64,identity,64);C.memmove((C.c_ubyte*64).in_dll(lib,'_unit_matrix_'),identity,64)
            put(symbols['_unit_matrix_'],identity);put(stack_guest-64,b'\xa7'*4096);put(stack_guest,identity)
            for n,v in (('_nj_base_matrix_ptr_',stack_guest),('_nj_current_matrix_ptr_',stack_guest),('_stack_size_',1),('_max_stack_size_',32),('_nj_matrix_flag_',0)):put(symbols[n],words([v]))
            error.value=12345;put(symbols['_errno'],struct.pack('<i',12345));last=dict(function='polygon_find_model_heights',bank=bank,kind=hex(kind),flags=flags,case=case,query=[x,y,z])
            s,_=execute('polygon_find_model_heights',bank,{4:gq,5:go},matrix=identity);actual=query(C.addressof(q)+16,C.addressof(object_host)+16)
            check(actual==s.r[0],'Whole original model-height return');outcomes[str(actual)]+=1
            match(bytes(q),get(gq-16,108),'Complete original height query, untouched fields and guards')
            match(struct.pack('<i',error.value),get(symbols['_errno'],4),'Height query preserves original SDK error behavior')
            check([bytes(v) for v in (point_host,meshes,model_host,object_host)]+[bytes(v[0]) for v in indices]==native_inputs,'Height query preserves all borrowed native model data and guards')
            for at,raw in ((gp,point_raw),(gm,guest_meshes),(gmodel,model_raw),(go,object_raw)):
                match(get(at-16,len(raw)+32),b'\xa5'*16+raw+b'\xa5'*16,'Height query preserves original borrowed model data and guards')
            for index_host,gi,_ in indices:match(get(gi-16,C.sizeof(index_host)),bytes(index_host),'Original strip index data and guards preserved')
            check(C.string_at(active(),64)==identity and P.in_dll(lib,'_nj_current_matrix_ptr_').value==P.in_dll(lib,'_nj_base_matrix_ptr_').value==C.addressof(stack)+64 and I.in_dll(lib,'_stack_size_').value==1,'Native height query restores actual live matrix and stack ownership')
            check(get(symbols['_nj_current_matrix_ptr_'],4)==get(symbols['_nj_base_matrix_ptr_'],4)==words([stack_guest]) and get(symbols['_stack_size_'],4)==words([1]),'Original query restores actual matrix-stack pointer/depth')
            check(bytes(stack[:64])+bytes(stack[-64:])==b'\xa7'*128,'Native matrix stack guards preserved')
            match(get(stack_guest-64,64)+get(stack_guest+3968,64),b'\xa7'*128,'Original matrix stack guards preserved')
    check(outcomes['0']>0 and outcomes['1']>0 and set(b['functions'])<=seen,'Both height outcomes and all three actual strip paths observed')
    task=json.loads((a.task_audit/'verification.json').read_bytes());check(task['baseline_receipt_sha256']==sha(a.build/'verification.json') and task['missing']==['njDrawLine2D'],'Scheduled camera task now lacks only real line drawing')
    for p,h in b['kept_objects_sha256'].items():check(sha(p)==h,'Preserved qualified object '+Path(p).name)
    for p,h in b['replaced_objects_sha256'].items():check(sha(p)==h,'Preserved previous numeric-owner object '+Path(p).name)
    error.value=old_error
    report=dict(status='VERIFIED_WHOLE_ORIGINAL_MODEL_HEIGHT_QUERIES',checks=checks,total_original_calls=sum(calls.values()),original_calls=dict(calls),height_outcomes=dict(outcomes),
        observed_original_entries=sorted(seen),native_layout=list(layout),both_floating_banks=True,original_game_function_hooks=False,
        frames_DLL_sha256=b['frames_DLL_sha256'],build_receipt_sha256=sha(a.build/'verification.json'),task_audit_receipt_sha256=sha(a.task_audit/'verification.json'),
        original_binary_sha256=sha(a.binary),numerical_model_DLL_sha256=sha(a.numeric_dll),reference_sha256=hashes,verifier_sha256=sha(__file__),
        shared_asin_acos_sqrt_owner_checked=True,single_math_errno_owner=True,scheduled_camera_task_linked=False,live_gameplay_verified=False,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({n:report[n] for n in ('status','checks','total_original_calls','original_calls','height_outcomes')}));directory.close()

if __name__=='__main__':main()
