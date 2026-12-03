"""Whole original camera assembly and motion calls; no dependency-body hooks."""
import argparse,ctypes as C,hashlib,json,math,random,re,struct,sys
from pathlib import Path
from native_packet_test_support import bind
from camera_reference_numeric import service_for
U,I,P,F=C.c_uint32,C.c_int32,C.c_void_p,C.c_float
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def words(values):return struct.pack('<'+'I'*len(values),*values)
def floats(values):return struct.pack('<'+'f'*len(values),*values)

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','binary','numeric-dll','output'):ap.add_argument('--'+n,dest=n.replace('-','_'),type=Path,required=True)
    ap.add_argument('--cases',type=int,default=64)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    p=r/'outputs/sonic-adventure';b=json.loads((a.build/'build_verification.json').read_bytes())
    assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    for n,h in b['authored_source_sha256'].items():assert sha(r/n)==h,n
    pin=json.loads((p/'jp_port_tools/jp_camera_external_inputs.json').read_bytes())
    assert sha(a.binary)==pin['original_binary_sha256'] and sha(a.numeric_dll)==pin['numerical_model_DLL_sha256']
    sys.path.insert(0,str(p));import verify_startup as executor
    from verify_fpu_cleanup_transfer import Fpu
    from model_reference import make_reference
    reference,reference_hashes=make_reference(executor)
    f=C.CDLL(b['frames_DLL']);numeric=bind(C.CDLL(str(a.numeric_dll.resolve())),'sa_sh4_vector_numeric',I,U,P,U);service=service_for(numeric)
    upstream=r/'work/sonic-adventure/reshaped-sonic-adventure-review'
    symbols={n:int(at,16) for at,n in re.findall(r'^(0x[0-9a-f]+)\s+(\S+)\s*$',(upstream/'config/1st_read/symbols.txt').read_text(),re.M)}
    ram=bytearray(16<<20);raw=a.binary.read_bytes();ram[0x10000:0x10000+len(raw)]=raw;BASE=0x8c000000
    def store(at,raw):ram[at-BASE:at-BASE+len(raw)]=raw
    def read(at,n):return bytes(ram[at-BASE:at-BASE+n])
    rng=random.Random(0x43414d4d);checks=0;records=[];seen=set();camera_calls=[]
    def check(ok,label):
        nonlocal checks
        assert ok,label;checks+=1
    arenas=[(0x8cd00000,(C.c_ubyte*512)()),(0x8cd10000,(C.c_ubyte*256)()),(0x8cd20000,(C.c_ubyte*256)()),(0x8cd30000,(C.c_ubyte*256)()),(0x8cd40000,(C.c_ubyte*2048)())]
    def host(guest):
        if not guest:return None
        for address,native in arenas:
            if address<=guest<address+C.sizeof(native):return C.addressof(native)+guest-address
        raise AssertionError(('unmapped pointer',hex(guest)))
    globals32={'_unit_matrix_':64,'_nj_view_matrix_':64,'_nj_camera_matrix_':64,'_nj_screen_':20,'_nj_scr_aspect_x_':4,'_nj_near_clip_':4,'_nj_far_clip_':4}
    canonical=words([0x3f800000 if i%5==0 else 0 for i in range(16)])
    camera_at=0x8cd10040;view_at=0x8cd20040;axis_at=0x8cd30040;matrix_at=0x8cd30080
    def global_bytes(name):return (C.c_ubyte*globals32[name]).in_dll(f,name)
    def set_global(name,raw):C.memmove(global_bytes(name),raw,len(raw));store(symbols[name],raw)
    def set_bytes(at,raw):C.memmove(host(at),bytes(raw),len(raw));store(at,raw)
    def initialize(case):
        bind(f,'njInitMatrix',None,P,I,I)(host(0x8cd00040),6,case%2)
        for at,native in arenas:
            raw=rng.randbytes(C.sizeof(native));C.memmove(native,raw,len(raw));store(at,raw)
        depth=case%6+1
        for name,value in (('_stack_size_',depth),('_max_stack_size_',6),('_nj_matrix_flag_',case%2)):
            I.in_dll(f,name).value=value;store(symbols[name],words([value]))
        for name,at in (('_nj_base_matrix_ptr_',0x8cd00040),('_nj_current_matrix_ptr_',0x8cd00040+64*(depth-1)),('_nj_view_',view_at)):
            P.in_dll(f,name).value=host(at);store(symbols[name],words([at]))
        set_global('_unit_matrix_',canonical);set_global('_nj_view_matrix_',rng.randbytes(64));set_global('_nj_camera_matrix_',rng.randbytes(64))
        set_global('_nj_screen_',floats((320,640,480,320,240)));set_global('_nj_scr_aspect_x_',floats((1.25,)))
        set_global('_nj_near_clip_',floats((-7,)));set_global('_nj_far_clip_',floats((-700,)))
        I.in_dll(f,'jp_sdk_math_errno').value=-case;store(int(pin['original_errno_address'],16),struct.pack('<i',-case))
        direction=[rng.uniform(-2,2) for _ in range(3)]
        if case<6:direction=[(0,0,-1),(0,0,1),(1,0,0),(-1,0,0),(0,1,0),(0,-1,0)][case]
        length=math.sqrt(sum(v*v for v in direction));direction=[v/length for v in direction]
        pose=floats([rng.uniform(-100,100) for _ in range(3)]+list(direction))+struct.pack('<ii',case*257-0x1000,0x3000+case*17)+floats((1.5,1000,-1,0,0,0,1,0))
        assert len(pose)==64;set_bytes(camera_at,pose)
        view=bytearray(rng.randbytes(120));struct.pack_into('<6f',view,64,1,2,3,0,0,-1);struct.pack_into('<3f',view,92,5,-3,7);set_bytes(view_at,view)
        set_bytes(axis_at,floats(direction));set_bytes(matrix_at,floats([rng.uniform(-2,2) for _ in range(16)]))
        active=floats([rng.uniform(-2,2) for _ in range(16)]);C.memmove(bind(f,'jp_ninja_current_matrix_storage',P)(),active,64)
        return active
    dependencies=['njRotate','njTranslateViewAbsolute','njSetCameraAngle','njPointCameraInterest','njRollCameraInterest','njSetCamera','njCameraAction','njCameraMotion','njUnitVector','njCalcVector','njRotateX','njRotateY','njRotateZ','njTranslate','njMultiMatrix','njScale','njTan','acosf']
    addresses={symbols[n]:n for n in dependencies}
    def trace(pc,op,registers,*_):
        if pc in addresses:seen.add(addresses[pc])
        if pc==symbols['njSetCamera']:camera_calls.append(registers[4])
    def run(name,case,bank,active,registers,native_args,parameters=()):
        fp=Fpu();fp.fpscr=0x40001|(bank<<21);fp.banks[bank][:]=[rng.getrandbits(32) for _ in range(16)];fp.banks[bank^1][:]=struct.unpack('<16I',active)
        for i,value in enumerate(parameters):fp.banks[bank][4+i]=struct.unpack('<I',floats((value,)))[0]
        s=executor.State();s.pc=symbols[name];s.pr=0x8cfed000;s.r[15]=0x8cf00000;s.sr=0x70000000
        for index,value in registers.items():s.r[index]=value&0xffffffff
        camera_calls.clear()
        reference(ram,s,fpu=fp,vector_instruction=service,special={'gbr':0,'r_bank':[0]*8},instruction_budget=100000,trace=trace)
        getattr(f,name)(*native_args)
        context=dict(function=name,case=case,bank=bank)
        (d/'last_case.json').write_text(json.dumps(context,indent=2)+'\n')
        check(s.r[15]==0x8cf00000,('original stack restored',context))
        for at,native in arenas:
            expected=read(at,C.sizeof(native));actual=bytes(native)
            if expected!=actual:
                (d/'mismatch.json').write_text(json.dumps(dict(**context,address=hex(at),expected=expected.hex(),actual=actual.hex()),indent=2)+'\n')
            check(expected==actual,('complete arena and guards',hex(at),context))
        for n in globals32:
            actual=bytes(global_bytes(n));expected=read(symbols[n],globals32[n])
            if actual!=expected:(d/'mismatch.json').write_text(json.dumps(dict(**context,field=n,expected=expected.hex(),actual=actual.hex()),indent=2)+'\n')
            check(actual==expected,('whole shared field',n,context))
        for n in ('_stack_size_','_max_stack_size_','_nj_matrix_flag_'):check(bytes(I.in_dll(f,n))==read(symbols[n],4),('metadata',n,context))
        for n in ('_nj_base_matrix_ptr_','_nj_current_matrix_ptr_','_nj_view_'):
            check(P.in_dll(f,n).value==host(struct.unpack('<I',read(symbols[n],4))[0]),('native pointer translation',n,context))
        check(bytes(I.in_dll(f,'jp_sdk_math_errno'))==read(int(pin['original_errno_address'],16),4),('original math error data',context))
        out=(U*16)();bind(f,'njGetMatrix',None,P)(out);check(bytes(out)==words(list(fp.banks[bank^1])),('actual shared active matrix',context))
        records.append(context)
    for name,ret,args in [('njRotate',None,[P,P,I]),('njTranslateViewAbsolute',None,[P,F,F,F]),('njSetCameraAngle',None,[P,I]),('njPointCameraInterest',None,[P,F,F,F]),('njRollCameraInterest',None,[P,I]),('njSetCamera',None,[P])]:
        bind(f,name,ret,*args)
        for bank in (0,1):
            for case in range(a.cases):
                for location in ((0,1) if name in ('njRotate','njTranslateViewAbsolute') else (0,)):
                    active=initialize(case);value=case*12347-0x8001
                    if name=='njRotate':regs={4:matrix_at if location else 0,5:axis_at,6:value};native=[host(regs[4]),host(axis_at),value];params=()
                    elif name=='njTranslateViewAbsolute':regs={4:view_at if location else 0};params=(1.25,-2.5,7.);native=[host(regs[4]),*params]
                    elif name=='njSetCameraAngle':regs={4:camera_at,5:value};native=[host(camera_at),value];params=()
                    elif name=='njPointCameraInterest':regs={4:camera_at};params=(4.,-5.,9.);native=[host(camera_at),*params]
                    elif name=='njRollCameraInterest':regs={4:camera_at,5:value};native=[host(camera_at),value];params=()
                    else:regs={4:camera_at};native=[host(camera_at)];params=()
                    run(name,case,bank,active,regs,native,params)
        print(name,'verified',len(records),'cumulative original calls',flush=True)
    assembly_calls=len(records)
    class Motion(C.Structure):_fields_=[('mdata',P),('frames',U),('kind',C.c_uint16),('interpolation',C.c_uint16)]
    class Action(C.Structure):_fields_=[('camera',P),('motion',P)]
    assert C.sizeof(Motion)==16 and C.sizeof(Action)==16
    action_call=bind(f,'njCameraAction',None,P,F);motion_call=bind(f,'njCameraMotion',None,P,P,F)
    working=bind(f,'jp_test_sdk_camera_working',None,P)
    profiles=[(1,['pos']),(8,['dir']),(0x40,['target']),(0x80,['roll']),(0x100,['fov']),
              (9,['pos','dir']),(0x41,['pos','target']),(0x181,['pos','roll','fov']),
              (0x1c1,['pos','target','roll','fov']),(0x1c3,['pos','skip','target','roll','fov']),
              (0xc7,['pos','skip','skip','target','roll']),(0x1c9,['pos','target','roll','fov']),
              (0x1fc1,['pos','target','roll','fov']),(0,['skip'])]
    frames=(0.,.5,4.,8.,12.25,16.,24.,31.)
    for name in ('njCameraAction','njCameraMotion'):
        for bank in (0,1):
            for profile,(bits,factors) in enumerate(profiles):
                for interpolation in (0,0x40):
                    for frame_index,frame in enumerate(frames):
                        case=profile*100+interpolation+frame_index;active=initialize(case)
                        count=len(factors)
                        class Data(C.Structure):_fields_=[('keys',P*count),('counts',U*count)]
                        data=Data();key_addresses=[]
                        for i,kind in enumerate(factors):
                            at=0x8cd40100+i*0x100
                            if kind in ('roll','fov'):
                                values=(0x1000,0x2000,-0x1000,0x3000) if kind=='roll' else (0x2800,0x4000,0x5000,0x3000)
                                key_raw=b''.join(struct.pack('<Ii',j*8,v) for j,v in enumerate(values))
                            else:
                                values=[(3.,4.,15.),(-4.,5.,-8.),(12.,-10.,9.),(8.,-3.,-10.)]
                                if kind=='target':values=[(6.,9.,-14.),(3.,2.,11.),(-4.,7.,-8.),(2.,11.,6.)]
                                key_raw=b''.join(struct.pack('<I3f',j*8,*v) for j,v in enumerate(values))
                            set_bytes(at,key_raw)
                            # Null factor arrays retain the working camera's
                            # incoming fields and still consume their factor.
                            key_at=0 if frame_index==1 and i==0 else at
                            key_addresses.append(key_at);data.keys[i]=host(key_at);data.counts[i]=4
                        motion=Motion(C.addressof(data),32,bits,count|interpolation);action=Action(host(camera_at),C.addressof(motion))
                        guest_data=0x8cd50000;guest_motion=0x8cd50100;guest_action=0x8cd50200
                        guest_raw=words(key_addresses+[4]*count);motion_raw=struct.pack('<IIHH',guest_data,32,bits,count|interpolation);action_raw=words([camera_at,guest_motion])
                        store(guest_data,guest_raw);store(guest_motion,motion_raw);store(guest_action,action_raw)
                        before=(bytes(data),bytes(motion),bytes(action))
                        regs={4:guest_action} if name=='njCameraAction' else {4:camera_at,5:guest_motion}
                        native=[C.byref(action),frame] if name=='njCameraAction' else [host(camera_at),C.byref(motion),frame]
                        run(name,case,bank,active,regs,native,(frame,))
                        check((bytes(data),bytes(motion),bytes(action))==before,'all native source descriptors unchanged')
                        check(read(guest_data,len(guest_raw))==guest_raw and read(guest_motion,12)==motion_raw and read(guest_action,8)==action_raw,'all original source descriptors unchanged')
                        applied=not (name=='njCameraMotion' and count==5)
                        check(bool(camera_calls)==applied,'original supported factor-count dispatch')
                        if applied:
                            check(len(camera_calls)==1 and 0x8c8c2670<=camera_calls[0]<=0x8c8c26d8-64,'camera passed to actual njSetCamera lies inside original private camera state')
                            out=(C.c_ubyte*64)();working(out);check(bytes(out)==read(camera_calls[0],64),'complete native working camera agrees with original copy')
                        # prepare_camera keeps prior state for invalid inputs,
                        # including an already consumed factor cursor. General
                        # invalid-frame/channel reuse is unsafe in the original.
                        # Exercise reuse only on a channel-free valid record.
                        if applied and bits==0 and frame_index==2 and interpolation==0:
                            for stale in ('past end','null motion'):
                                stale_frame=32. if stale=='past end' else 0.
                                if stale=='null motion':
                                    action.motion=None;store(guest_action,words([camera_at,0]));regs={4:guest_action} if name=='njCameraAction' else {4:camera_at,5:0}
                                out_active=(U*16)();bind(f,'njGetMatrix',None,P)(out_active)
                                native=[C.byref(action),stale_frame] if name=='njCameraAction' else [host(camera_at),C.byref(motion) if stale=='past end' else None,stale_frame]
                                run(name,case,bank,bytes(out_active),regs,native,(stale_frame,))
                                out=(C.c_ubyte*64)();working(out);check(bytes(out)==read(camera_calls[0],64),'original stale-playback camera semantics preserved')
        print(name,'verified',len(records),'cumulative original calls',flush=True)
    check(set(dependencies)<=seen,('actual original camera dependency entries executed',seen))
    report=dict(status='sampled_original_camera_services_and_complete_motion_channels_match',checks=checks,original_complete_calls=len(records),assembly_service_calls=assembly_calls,camera_motion_parent_calls=len(records)-assembly_calls,records=records,original_dependencies_executed=sorted(seen),
        original_dependency_hooks_used=False,reference_hashes=reference_hashes,original_binary_sha256=sha(a.binary),numeric_DLL_sha256=sha(a.numeric_dll),
        build_verification_sha256=sha(a.build/'build_verification.json'),verifier_sha256=sha(__file__),playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print(checks,'checks;',len(records),'whole original calls',flush=True)

if __name__=='__main__':main()
