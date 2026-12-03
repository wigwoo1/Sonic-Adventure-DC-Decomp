"""Original complete camera-volume calls and native camera-file ownership."""
import argparse,collections,ctypes as C,hashlib,inspect,json,linecache,random,re,struct,sys,types
from pathlib import Path
from native_packet_test_support import bind
from camera_reference_numeric import service_for
from verify_native_read_queue import Disc
I,U,P,S=C.c_int32,C.c_uint32,C.c_void_p,C.c_size_t
class Mode(C.Structure):
    _fields_=[('step',P),('level',C.c_int8),('type',C.c_int8),('unknown',C.c_uint8*2),('pickable',I),('editor',P)]

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def words(v):return struct.pack('<'+'I'*len(v),*v)
def floats(v):return struct.pack('<'+'f'*len(v),*v)
def volume(kind=0,center=(0.,0.,0.),scale=(5.,5.,25.),angles=(0,0),mode=61):
    return struct.pack('<bbBbHH6f',mode,0,0,kind,*angles,*center,*scale)+bytes(32)
def layout(records):return struct.pack('<i',len(records))+bytes(60)+b''.join(records)

def nan_fmac(fpu,n,m):
    """SH-4 single NaN classification only; finite FMAC keeps the integer oracle.
    Same canonical NaN and inverted signaling bit as exceptional_binary.
    No infinity-only, denormal-trap or enabled-trap behavior is supplied here.
    """
    assert fpu.fpscr&0x80f80==0 and fpu.fpscr&0x40003==0x40001
    bank=(fpu.fpscr>>21)&1;values=[fpu.banks[bank][i] for i in (0,m,n)]
    assert any((v&0x7fffffff)>0x7f800000 for v in values)
    invalid=any((v&0x7fffffff)>0x7f800000 and v&0x400000 for v in values)
    fpu.banks[bank][n]=0x7fbfffff;fpu.fpscr=(fpu.fpscr&~0x3f000)|(0x10040 if invalid else 0)

def with_nan_fmac(ex):
    original=inspect.getsource(ex.reference);statement='            execute_fmac(fpu,n,m)';assert original.count(statement)==1
    source=original.replace(statement,'            if any((fpu.banks[(fpu.fpscr>>21)&1][i]&0x7fffffff)>0x7f800000 for i in (0,m,n)):\n                nan_fmac(fpu,n,m)\n            else:\n    '+statement)
    filename='<camera-pushout-nan-fmac-reference>';linecache.cache[filename]=(len(source),None,source.splitlines(keepends=True),filename)
    namespace=dict(vars(ex),nan_fmac=nan_fmac);exec(compile(source,filename,'exec'),namespace)
    return types.SimpleNamespace(**dict(vars(ex),reference=namespace['reference'],nan_fmac=nan_fmac)),dict(frozen_scalar_reference_sha256=hashlib.sha256(original.encode()).hexdigest(),nan_fmac_extension_sha256=hashlib.sha256(source.encode()).hexdigest(),nan_fmac_class_service_sha256=hashlib.sha256(inspect.getsource(nan_fmac).encode()).hexdigest())

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','track','output'):ap.add_argument('--'+n,type=Path,required=True)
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
    proxy,extension_hashes=with_nan_fmac(ex);reference,hashes=make_reference(proxy);hashes.update(extension_hashes)
    service=service_for(bind(C.CDLL(str(numeric)),'sa_sh4_vector_numeric',I,U,P,U));f=C.CDLL(b['frames_DLL'])
    image=binary.read_bytes();ram=bytearray(16<<20);ram[0x10000:0x10000+len(image)]=image;rng=random.Random(0x50555348)
    def offset(at):return (at&0x1fffffff)-0x0c000000
    def put(at,data):at=offset(at);ram[at:at+len(data)]=data
    def get(at,n):at=offset(at);return bytes(ram[at:at+n])
    checks=0;calls=collections.Counter();last={};seen=set()
    def check(ok,label):
        nonlocal checks
        if not ok:(d/'mismatch.json').write_text(json.dumps(dict(label=label,last=last),indent=2)+'\n')
        assert ok,label;checks+=1
    # Direct class tests independently state the canonical NaN and FPSCR
    # invalid bits. Exercise every operand slot and both register banks.
    nan_class_checks=0
    for bank in (0,1):
     for slot in (0,2,3):
      for value in (0x7fbfffff,0xffbfffff,0x7fc00001,0xffc00001):
        fp=Fpu();fp.fpscr=0x40001|(bank<<21)|0x3f000;fp.banks[bank^1][:]=range(16)
        for i in (0,2,3):fp.banks[bank][i]=0x3f800000
        fp.banks[bank][slot]=value;nan_fmac(fp,3,2)
        check(fp.banks[bank][3]==0x7fbfffff and fp.fpscr==(0x40001|(bank<<21)|(0x10040 if value&0x400000 else 0)) and list(fp.banks[bank^1])==list(range(16)),'Explicit NaN FMAC classification/result/flag/bank');nan_class_checks+=1
    def trace(pc,*_):
        if pc in entries:seen.add(entries[pc])
    entries={sym[n]:n for n in ('sphere_holds','push_out_of_sphere','push_out_of_block','camera_push_out','njInvertMatrix','njCalcPoint','njUnitVector')}
    def execute(name,bank,regs):
        # The inactive bank is XMTRX, the initialized game's current matrix.
        # Rotate's memory variant temporarily replaces only two matrix rows;
        # unused rows still participate in FTRV as zero products. Arbitrary NaN
        # bits here would describe an uninitialized global matrix, not a game
        # call with the identity current matrix we also put in RAM below.
        fp=Fpu();fp.fpscr=0x40001|(bank<<21);inactive=identity;fp.banks[bank^1][:]=struct.unpack('<16I',inactive)
        s=ex.State();s.pc=sym[name];s.pr=0x8cfed000;s.r[15]=0x8cf00000;s.sr=0x70000000
        for i,v in regs.items():s.r[i]=v&0xffffffff
        reference(ram,s,fpu=fp,vector_instruction=service,special={'gbr':0,'r_bank':[0]*8},trace=trace,instruction_budget=300000)
        check(s.r[15]==0x8cf00000 and (fp.fpscr>>21)&1==bank,'Original stack/floating bank preserved')
        check(words(fp.banks[bank^1])==inactive,'Original inactive floating bank preserved');calls[name]+=1;return s.r[0]
    abi=(U*2)();bind(f,'jp_test_camera_push_layout',None,P)(abi);check(list(abi)==[64,C.sizeof(Mode)] and C.sizeof(Mode)==24,'Independent native camera collision/mode ABI')
    identity=words([0x3f800000 if i%5==0 else 0 for i in range(16)]);stack=0x8cd10000
    put(stack,identity*32);put(sym['_unit_matrix_'],identity)
    for n,v in (('_nj_current_matrix_ptr_',stack),('_nj_base_matrix_ptr_',stack),('_stack_size_',1),('_max_stack_size_',32),('_nj_matrix_flag_',0)):put(sym[n],words([v]))
    def compare(name,native,bank,record,position):
        nonlocal last
        last=dict(function=name,bank=bank,record=record.hex(),position=position)
        guard=b'\xa5'*16;point=floats(position);host=C.create_string_buffer(guard+point+guard,44);collision=C.create_string_buffer(guard+record+guard,96)
        guest,shape=0x8cd00010,0x8cd00210;put(guest-16,guard+point+guard);put(shape-16,bytes(collision))
        expected=execute(name,bank,{4:shape,5:guest});code=native(C.addressof(collision)+16,C.addressof(host)+16)
        actual=bytes(host);wanted=get(guest-16,44)
        if actual!=wanted:last.update(actual=actual.hex(),expected=wanted.hex())
        check(code==expected and actual==wanted,'Complete original return/point/guards '+name)
        check(bytes(collision)==guard+record+guard and get(shape-16,96)==bytes(collision),'Complete collision and guards read-only')
    sphere=bind(f,'jp_test_camera_push_sphere',I,P,P);holds=bind(f,'jp_test_camera_sphere_holds',I,P,P);block=bind(f,'jp_test_camera_push_block',I,P,P)
    for bank in (0,1):
     for center in ((0.,0.,0.),(1.25,-2.5,3.75)):
      for radius in (0.,1.,5.,17.25):
       record=volume(center=center,scale=(radius,0,radius*radius))
       for delta in ((0,0,0),(.25,.5,-.75),(1,0,0),(-1,0,0),(0,5,0),(0,0,-5),(3,4,0),(20,30,-40)):
        pos=tuple(x+y for x,y in zip(center,delta));compare('sphere_holds',holds,bank,record,pos);compare('push_out_of_sphere',sphere,bank,record,pos)
     for angles in ((0,0),(0,0x4000),(0x2000,0),(0x1234,0xabcd),(0x8000,0xc000)):
      for center in ((0.,0.,0.),(1.25,-2.5,3.75)):
       for scale in ((1.,2.,3.),(5.,5.,5.)):
        record=volume(2,center,scale,angles)
        for delta in ((0,0,0),(.25,.5,-.75),(1,0,0),(-1,0,0),(0,2,0),(0,-2,0),(0,0,3),(0,0,-3),(20,30,-40)):
         compare('push_out_of_block',block,bank,record,tuple(x+y for x,y in zip(center,delta)))
    load=bind(f,'jp_camera_area_import',I,U,P,S);select=bind(f,'jp_camera_area_select',I,U);view=bind(f,'jp_camera_area_view',I,U,P,P);clear=bind(f,'jp_camera_areas_clear',None)
    count_ptr=P.in_dll(f,'camera_collision_count');collisions_ptr=P.in_dll(f,'camera_collisions');modes_ptr=P.in_dll(f,'camera_modes');stage=C.c_int16.in_dll(f,'stage_current');act=C.c_int16.in_dll(f,'act_current')
    saved=(count_ptr.value,collisions_ptr.value,modes_ptr.value,stage.value,act.value);modes=(Mode*72)()
    original_modes=get(sym['camera_mode_list'],72*16)
    for i in range(72):
        modes[i].level,modes[i].type=struct.unpack_from('<bb',original_modes,i*16+4)
        check(0<=modes[i].level<6,'Original mode table has valid camera level')
    check(modes[61].level==4,'Original COLLI mode level');modes_ptr.value=C.addressof(modes)
    put(sym['camera_modes'],words([sym['camera_mode_list']]))
    push=bind(f,'camera_push_out',I,P);area_pointers={};retail=[];full_calls=0
    def import_data(area,raw):
        buf=C.create_string_buffer(raw,len(raw));check(load(area,buf,len(raw))==0,'Import complete bounded camera file')
        ptr=P();size=S();check(view(area,C.byref(ptr),C.byref(size))==0 and size.value==len(raw) and C.string_at(ptr,size.value)==raw,'Owned camera file matches exact input bytes');return ptr.value
    def full(stage_act,raw,positions):
        nonlocal last,full_calls
        stage.value=stage_act>>8;act.value=stage_act&255;put(sym['stage_current'],struct.pack('<h',stage.value));put(sym['act_current'],struct.pack('<h',act.value))
        address=struct.unpack('<I',get(sym['camera_layouts']+4*((stage_act>>8)*8+(stage_act&255)),4))[0]
        if address:
            check(select(stage_act)==0,'Real layout table selects loaded native area')
            put(address,raw);put(sym['camera_collision_count'],words([address]));put(sym['camera_collisions'],words([address+64]))
        for bank in (0,1):
         for pos in positions:
            last=dict(function='camera_push_out',bank=bank,stage_act=stage_act,position=pos,layout_sha256=hashlib.sha256(raw).hexdigest())
            guard=b'\xa5'*16;host=C.create_string_buffer(guard+floats(pos)+guard,44);put(0x8cd00000,bytes(host));code=execute('camera_push_out',bank,{4:0x8cd00010});actual=push(C.addressof(host)+16)
            if bytes(host)!=get(0x8cd00000,44):last.update(actual=bytes(host).hex(),expected=get(0x8cd00000,44).hex())
            check(actual==code and bytes(host)==get(0x8cd00000,44),'Whole original push-out return and guarded position');full_calls+=1
            if address:check(C.string_at(count_ptr.value,len(raw))==raw and get(address,len(raw))==raw,'Camera file remains read-only after full push-out')
    try:
        seed=layout([volume(mode=0)])
        for i in range(6):area_pointers[i]=import_data(i,seed)
        table=(P*(43*8)).in_dll(f,'camera_layouts');address_map={int(k,16):v for k,v in b['camera_pushout_build']['area_addresses'].items()}
        for i in range(43*8):
            old=struct.unpack('<I',get(sym['camera_layouts']+4*i,4))[0];check(table[i]==(area_pointers[address_map[old]] if old else None),'Every original layout pointer relocates to its actual native area')
        fixture=layout([volume(),volume(),volume(center=(7.,0.,0.)),volume(1),volume(mode=0),volume(2,center=(0.,0.,0.),scale=(1.,2.,3.),angles=(0x1234,0xabcd))])
        import_data(0,fixture);full(0x100,fixture,((0,0,0),(3,0,0),(.25,.5,-.75),(5,0,0),(20,30,-40)))
        import_data(0,layout([volume()]));full(0x100,layout([volume()]),((0,0,0),(.25,0,0)))
        full(0xb00,b'',((0,0,0),(3,0,0))) # Original null-layout short circuit.
        disc=Disc(a.track)
        try:
            files=disc.files()
            for area in range(3):
                name=f'CAM010{area}S.BIN';fad,size,_=files[name];raw=disc.sectors(fad,(size+2047)//2048)[:size];import_data(area,raw)
                n=struct.unpack_from('<i',raw)[0];positions=[(0.,0.,0.),(1.,2.,3.)]
                for i in range(1,n):
                    at=(i+1)*64
                    if raw[at]==61:
                        center=struct.unpack_from('<3f',raw,at+8);positions.extend([center,(center[0]+.25,center[1]+.5,center[2]-.75)])
                full(0x100+area,raw,positions);retail.append(dict(name=name,bytes=size,count=n,sha256=hashlib.sha256(raw).hexdigest(),positions=len(positions)))
        finally:disc.f.close()
        # Rejected imports must preserve a previously usable area and binding.
        good=fixture;import_data(0,good);check(select(0x100)==0,'Select fixture for transactional import checks');before=(count_ptr.value,collisions_ptr.value)
        bads=[(0,None,64),(6,good,len(good)),(0,good,63),(0,bytes(16385),16385),(0,struct.pack('<i',-1)+bytes(60),64),(0,struct.pack('<i',256)+bytes(16380),16384),(0,struct.pack('<i',2)+bytes(60),64)]
        for value in (-1,72):
            bad=bytearray(seed);bad[64]=value&255;bads.append((0,bytes(bad),len(bad)))
        for area,data,size in bads:
            buf=None if data is None else C.create_string_buffer(data,len(data))
            check(load(area,buf,size)==-1 and before==(count_ptr.value,collisions_ptr.value) and C.string_at(before[0],len(good))==good,'Invalid import leaves live area and camera bindings unchanged')
        for invalid in (0xb00,0x108,0x2b00,0x10000):check(select(invalid)==-1 and before==(count_ptr.value,collisions_ptr.value),'Invalid or absent stage selection preserves live bindings')
        full_size=layout([volume(mode=0)]*255);check(len(full_size)==16384,'Largest bounded camera file size');ptr=import_data(5,full_size);check(load(5,ptr,len(full_size))==0,'Stable owned view can be reimported')
        clear();check(count_ptr.value is None and collisions_ptr.value is None,'Clear retires bindings into owned areas')
        data=P();size=S();check(all(view(i,C.byref(data),C.byref(size))==-1 for i in range(6)) and select(0x100)==-1,'Cleared camera areas cannot be selected or viewed')
    finally:
        clear();count_ptr.value,collisions_ptr.value,modes_ptr.value,stage.value,act.value=saved
    for p,h in b['camera_pushout_build']['kept_objects_sha256'].items():check(sha(p)==h,'Preserved baseline '+Path(p).name)
    report=dict(status='PASS',checks=checks,whole_original_calls=sum(calls.values()),calls=dict(calls),full_pushout_calls=full_calls,original_dependencies_seen=sorted(seen),retail_camera_files=retail,
        all_344_layout_entries_relocated=True,complete_point_and_collision_guards_compared=True,current_XMTRX_initialized_to_identity=True,nan_FMAC_class_checks=nan_class_checks,
        original_mode_levels_sha256=hashlib.sha256(bytes(v.level for v in modes)).hexdigest(),original_binary_sha256=sha(binary),numeric_DLL_sha256=sha(numeric),reference_sha256=hashes,
        verifier_sha256=sha(__file__),build_metadata_sha256=sha(a.build/'build_verification.json'),game_function_hooks=False,stage_loader_import_wired=False,production_camera_mode_table_linked=False,
        finite_sampled_volumes_only=True,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:report[k] for k in ('status','checks','whole_original_calls','full_pushout_calls')}))
if __name__=='__main__':main()
