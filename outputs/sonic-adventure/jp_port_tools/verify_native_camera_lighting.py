"""Compare complete original light setters and camera/view/light calls."""
import argparse,collections,ctypes as C,hashlib,json,random,re,struct,sys
from pathlib import Path
from native_packet_test_support import bind
from camera_reference_numeric import service_for
from verify_native_easy_projection import Work
U,I,P,F=C.c_uint32,C.c_int32,C.c_void_p,C.c_float
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def floats(v):return struct.pack('<'+'f'*len(v),*v)
def words(v):return struct.pack('<'+'I'*len(v),*v)

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','binary','numeric-dll','output'):ap.add_argument('--'+n,dest=n.replace('-','_'),type=Path,required=True)
    ap.add_argument('--cases',type=int,default=64)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    p=r/'outputs/sonic-adventure';b=json.loads((a.build/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    for n,h in b['authored_source_sha256'].items():assert sha(r/n)==h,n
    pin=json.loads((p/'jp_port_tools/jp_camera_external_inputs.json').read_bytes());assert sha(a.binary)==pin['original_binary_sha256'] and sha(a.numeric_dll)==pin['numerical_model_DLL_sha256']
    sys.path.insert(0,str(p));import verify_startup as executor
    from verify_fpu_cleanup_transfer import Fpu
    from model_reference import make_reference
    reference,reference_hashes=make_reference(executor);f=C.CDLL(b['frames_DLL'])
    numeric=bind(C.CDLL(str(a.numeric_dll.resolve())),'sa_sh4_vector_numeric',I,U,P,U);service=service_for(numeric)
    upstream=r/'work/sonic-adventure/reshaped-sonic-adventure-review'
    symbols={n:int(at,16) for at,n in re.findall(r'^(0x[0-9a-f]+)\s+(\S+)\s*$',(upstream/'config/1st_read/symbols.txt').read_text(),re.M)}
    ram=bytearray(16<<20);raw=a.binary.read_bytes();ram[0x10000:0x10000+len(raw)]=raw;BASE=0x8c000000
    def store(at,raw):ram[at-BASE:at-BASE+len(raw)]=raw
    def read(at,n):return bytes(ram[at-BASE:at-BASE+n])
    checks=0;records=[];seen=set();calls={};light_ops=[];rng=random.Random(0x4c495445)
    def check(ok,label):
        nonlocal checks
        assert ok,label;checks+=1
    layout=(U*6)();bind(f,'jp_test_camera_light_layout',None,P)(layout);check(list(layout)==[352,296,24,32,0x1650,0x650],'native light ABI and original pointer-free file layout')
    grouped=(C.c_ubyte*0x1650).in_dll(f,'sources_file');check(C.addressof(I.in_dll(f,'light_ry'))==C.addressof(grouped)+0x5a0 and C.addressof(I.in_dll(f,'light_rz'))==C.addressof(grouped)+0x5a4,'actual COFF light aliases point into single grouped file owner')
    def native_light(raw,opaque=0):
        out=bytearray(b'\xa5'*352);out[:292]=raw[:292];out[296:320]=raw[292:316];out[320:328]=struct.pack('<Q',opaque);out[328:352]=raw[320:344];return bytes(out)
    def blank_light():
        raw=bytearray(344);struct.pack_into('<f',raw,0x84,1.);struct.pack_into('<f',raw,0x148,1.);return raw
    def diagnose(actual,expected,label):
        if actual!=expected:(d/'mismatch.json').write_text(json.dumps(dict(label=label,actual=actual.hex(),expected=expected.hex(),last=records[-1:] if records else []),indent=2)+'\n')
        check(actual==expected,label)
    dependencies=['camera_apply_view','light_apply','njSetLightIntensity','njSetLightColor','njSetLightAngle','njSetLightDirection','njSetView','njCameraAction','njSetCamera','draw_set_light','draw_take_point_lights','njSetEasyLight','njSetEasyLightIntensity','njSetEasyLightColor']
    addresses={symbols[n]:n for n in dependencies}
    def trace(pc,op,registers,sr,pr,fp):
        if symbols['light_apply']<=pc<symbols['light_apply']+238:
            state=Fpu.from_buffer_copy(fp);bank=(state.fpscr>>21)&1
            light_ops.append(dict(pc=hex(pc),op=hex(op),fr=[hex(v) for v in state.banks[bank][:8]]))
        if pc in addresses:
            fp=Fpu.from_buffer_copy(fp)
            name=addresses[pc];seen.add(name);calls[name]=(list(registers),list(fp.banks[(fp.fpscr>>21)&1]))
    def execute(name,bank,regs,params,active=None):
        fp=Fpu();fp.fpscr=0x40001|(bank<<21)
        if active is not None:fp.banks[bank^1][:]=struct.unpack('<16I',active)
        for i,value in enumerate(params):fp.banks[bank][4+i]=struct.unpack('<I',floats((value,)))[0]
        s=executor.State();s.pc=symbols[name];s.pr=0x8cfed000;s.r[15]=0x8cf00000;s.sr=0x70000000
        for i,value in regs.items():s.r[i]=value&0xffffffff
        calls.clear();light_ops.clear();reference(ram,s,fpu=fp,vector_instruction=service,special={'gbr':symbols['draw_work'],'r_bank':[0]*8},trace=trace,instruction_budget=100000)
        check(s.r[15]==0x8cf00000,'original complete call restores stack');return fp
    for name in ('njSetLightIntensity','njSetLightColor','njSetLightDirection','njSetLightAngle'):
        fn=bind(f,name,None,P,I,I) if name=='njSetLightAngle' else bind(f,name,None,P,F,F,F)
        for bank in (0,1):
            for case in range(a.cases):
                original=bytearray(floats([rng.uniform(-2,2) for _ in range(86)]));struct.pack_into('<I',original,316,0x8cd70000)
                opaque=0x123456789abcdef0;buffer=C.create_string_buffer(b'\xa5'*16+native_light(original,opaque)+b'\xa5'*16,384)
                guest=0x8cd00010;store(guest-16,b'\xa5'*16+original+b'\xa5'*16)
                if name=='njSetLightAngle':
                    params=();angles=(case*1234567-0x7fffffff,case*7654321-0x7fffffff);regs={4:guest,5:angles[0],6:angles[1]};native_args=angles
                else:params=tuple(rng.uniform(-2,2) for _ in range(3));regs={4:guest};native_args=params
                execute(name,bank,regs,params);fn(C.addressof(buffer)+16,*native_args)
                diagnose(bytes(buffer)[16:368],native_light(read(guest,344),opaque),('complete translated light',name,bank,case))
                check(bytes(buffer)[:16]==b'\xa5'*16 and bytes(buffer)[368:]==b'\xa5'*16 and read(guest-16,16)==b'\xa5'*16 and read(guest+344,16)==b'\xa5'*16,'all light record guards preserved')
                records.append(dict(function=name,bank=bank,case=case))
        print(name,'verified',flush=True)
    # Complete original parent path, through all actual SDK/drawing calls.
    stack=(C.c_ubyte*512)();view=(C.c_ubyte*120).in_dll(f,'view');active_matrix=bind(f,'jp_ninja_current_matrix_storage',P)
    matrix=bind(f,'njGetMatrix',None,P);apply_work=bind(f,'jp_test_camera_view_work',None,P,P,P);seed=bind(f,'jp_test_camera_light_seed',None,I,I,P)
    canonical=words([0x3f800000 if i%5==0 else 0 for i in range(16)])
    pointer_fields={'_nj_base_matrix_ptr_':0x8cd10040,'_nj_current_matrix_ptr_':0x8cd100c0,'_nj_view_':symbols['view']}
    shared={'_unit_matrix_':64,'_nj_view_matrix_':64,'_nj_camera_matrix_':64,'_nj_screen_':20,'_nj_scr_aspect_x_':4,'_nj_scr_aspect_y_':4,'_nj_near_clip_':4,'_nj_far_clip_':4}
    def set_shared(name,raw):C.memmove((C.c_ubyte*shared[name]).in_dll(f,name),bytes(raw),len(raw));store(symbols[name],raw)
    def host_pointer(at):return C.addressof(view) if at==symbols['view'] else C.addressof(stack)+at-0x8cd10000
    class Motion(C.Structure):_fields_=[('data',P),('frames',U),('kind',C.c_uint16),('interpolation',C.c_uint16)]
    class Data(C.Structure):_fields_=[('keys',P),('count',U)]
    class Action(C.Structure):_fields_=[('camera',P),('motion',P)]
    action_state=I.in_dll(f,'camera_action_state');action_pointer=P.in_dll(f,'camera_action');action_frame=F.in_dll(f,'camera_action_frame')
    for animated in (False,True):
        for bank in (0,1):
            for case in range(a.cases):
                bind(f,'njInitMatrix',None,P,I,I)(C.addressof(stack)+64,6,case%2);raw_stack=rng.randbytes(512);C.memmove(stack,raw_stack,512);store(0x8cd10000,raw_stack)
                for n,at in pointer_fields.items():P.in_dll(f,n).value=host_pointer(at);store(symbols[n],words([at]))
                for n,v in (('_stack_size_',3),('_max_stack_size_',6),('_nj_matrix_flag_',case%2)):I.in_dll(f,n).value=v;store(symbols[n],words([v]))
                set_shared('_unit_matrix_',canonical);set_shared('_nj_view_matrix_',canonical);set_shared('_nj_camera_matrix_',canonical)
                set_shared('_nj_screen_',floats((500,640,480,320,240)))
                for n in ('_nj_scr_aspect_x_','_nj_scr_aspect_y_'):set_shared(n,floats((1.25 if n.endswith('x_') else .75,)))
                F.in_dll(f,'port_draw_aspect').value=1.25
                set_shared('_nj_near_clip_',floats((-1,)));set_shared('_nj_far_clip_',floats((-1000,)))
                pose=bytearray(120);pose[:64]=canonical;struct.pack_into('<6fi6fi',pose,64,0,0,0,0,0,-1,0,2,-3,1,0,0,-1,0x10)
                C.memmove(view,bytes(pose),120);store(symbols['view'],pose)
                settings=(F*6)(.8,1,.25,.75,.5,1);ry,rz=case*193,case*257;seed(ry,rz,settings)
                store(symbols['light_sources'],bytes(grouped));store(symbols['light_down'],floats((0,-1,0)));store(symbols['light_world_dir'],floats((0,0,0)))
                store(symbols['light_main'],blank_light())
                store(symbols['point_light_count'],words([0]))
                position=(F*3)(case-20,10,-40);angles=(I*3)(-0x1000+case*11,-0x3000+case*73,case*17);offset=(F*3)(1.25,-2.5,4.)
                work=bytearray(64);struct.pack_into('<3i3f',work,20,*angles,*position);store(0x8cd20000,work)
                store(symbols['camera_control_record'],bytes(160));store(symbols['camera_control_record']+0x94,bytes(offset))
                action_state.value=int(animated);store(symbols['camera_action_state'],words([int(animated)]))
                initial=floats([rng.uniform(-2,2) for _ in range(16)]);C.memmove(active_matrix(),initial,64)
                if animated:
                    camera=C.create_string_buffer(floats((2,3,30,0,-.5,-1))+struct.pack('<ii',0x100,0x3000)+floats((1,1000,-1,0,0,0,1,0)),64)
                    keys=C.create_string_buffer(struct.pack('<I3fI3f',0,2,3,30,8,4,8,40),32);data=Data(C.addressof(keys),2);motion=Motion(C.addressof(data),16,1,1);action=Action(C.addressof(camera),C.addressof(motion))
                    action_pointer.value=C.addressof(action);action_frame.value=4.
                    store(0x8cd30000,camera.raw);store(0x8cd30100,keys.raw);store(0x8cd30200,words([0x8cd30100,2]));store(0x8cd30300,struct.pack('<IIHH',0x8cd30200,16,1,1));store(0x8cd30400,words([0x8cd30000,0x8cd30300]))
                    store(symbols['camera_action'],words([0x8cd30400]));store(symbols['camera_action_frame'],floats((4,)))
                I.in_dll(f,'jp_sdk_math_errno').value=0;store(int(pin['original_errno_address'],16),words([0]))
                fp=execute('camera_apply_view',bank,{4:0x8cd20000},(),initial);apply_work(position,angles,offset)
                context=dict(animated=animated,bank=bank,case=case)
                for n,size in shared.items():diagnose(bytes((C.c_ubyte*size).in_dll(f,n)),read(symbols[n],size),('whole shared state',n,context))
                diagnose(bytes(view),read(symbols['view'],120),('complete original view',context));diagnose(bytes(stack),read(0x8cd10000,512),('complete stack and guards',context))
                for n in pointer_fields:check(P.in_dll(f,n).value==host_pointer(struct.unpack('<I',read(symbols[n],4))[0]),('translated owner pointer',n,context))
                out=(U*16)();matrix(out);diagnose(bytes(out),words(list(fp.banks[bank^1])),('actual active matrix',context))
                main=(C.c_ubyte*352)();world=(F*3)();bind(f,'jp_test_camera_light_data',None,P,P)(main,world)
                # Static native light starts zeroed, including native padding.
                expected=bytearray(native_light(read(symbols['light_main'],344)));expected[292:296]=bytes(4)
                diagnose(bytes(main),bytes(expected),('complete actual main light',context));diagnose(bytes(world),read(symbols['light_world_dir'],12),('actual world direction',context))
                got_offset=(F*3)();bind(f,'jp_test_camera_view_offset',None,P)(got_offset);diagnose(bytes(got_offset),read(symbols['camera_control_record']+0x94,12),('original offset consumption',context))
                check(bytes(grouped)==read(symbols['light_sources'],0x1650),'whole grouped file state preserved')
                shading=(C.c_ubyte*32)();bind(f,'draw_get_shading',None,P)(shading)
                light_words=words(calls['draw_set_light'][1][4:7]);diagnose(bytes(shading)[:24],light_words*2,('renderer direction and base',context))
                easy=Work();bind(f,'jp_easy_light_snapshot',None,P)(C.byref(easy));diagnose(bytes(easy.light_direction),words(calls['njSetEasyLight'][1][4:7]),('actual Easy light direction',context))
                if struct.pack('<f',easy.ambient)!=words(calls['njSetEasyLightIntensity'][1][5:6]):
                    (d/'ambient_mismatch.json').write_text(json.dumps(dict(actual=struct.pack('<f',easy.ambient).hex(),expected=words(calls['njSetEasyLightIntensity'][1][5:6]).hex(),ops=light_ops),indent=2)+'\n')
                check(easy.negative_diffuse==-settings[1] and struct.pack('<f',easy.ambient)==words(calls['njSetEasyLightIntensity'][1][5:6]),'actual Easy intensity and ambient')
                records.append(dict(function='camera_apply_view',**context))
        print('camera_apply_view animated='+str(animated),'verified',flush=True)
    check(set(dependencies)<=seen,('complete original dependency closure executed',seen))
    report=dict(status='sampled_original_light_setters_and_complete_camera_view_lighting_match',checks=checks,original_complete_calls=len(records),per_function=dict(collections.Counter(v['function'] for v in records)),records=records,
        original_dependencies_executed=sorted(seen),original_dependency_hooks_used=False,reference_hashes=reference_hashes,original_binary_sha256=sha(a.binary),numeric_DLL_sha256=sha(a.numeric_dll),
        build_verification_sha256=sha(a.build/'build_verification.json'),verifier_sha256=sha(__file__),native_light_layout=list(layout),real_COFF_group_aliases_verified=True,original_point_light_queue_cases='empty only',playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print(checks,'checks;',len(records),'whole original calls',flush=True)

if __name__=='__main__':main()
