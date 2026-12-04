"""Compare startup/tracking helpers with complete calls in the pinned SH-4 image."""
import argparse,collections,ctypes as C,hashlib,json,os,random,re,struct,sys
from pathlib import Path
from native_packet_test_support import bind
from camera_reference_numeric import service_for
from verify_native_camera_placement import Control
I,U,P,F=C.c_int32,C.c_uint32,C.c_void_p,C.c_float
class Adjust(C.Structure):_fields_=[('waits',I),('step',P)]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def words(v):return struct.pack('<'+'I'*len(v),*v)
def floats(v):return struct.pack('<'+'f'*len(v),*v)

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','binary','numeric-dll','output'):ap.add_argument('--'+n,dest=n.replace('-','_'),type=Path,required=True)
    ap.add_argument('--tracking-baseline',type=Path)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    current=json.loads((a.build/'verification.json').read_bytes());assert sha(current['frames_DLL'])==current['frames_DLL_sha256']
    b=current
    if a.tracking_baseline:
        baseline=a.tracking_baseline.resolve();b=json.loads((baseline/'verification.json').read_bytes())
        assert Path(current['baseline']).resolve()==baseline and current['baseline_receipt_sha256']==sha(baseline/'verification.json')
        for name,key in (('camera_tracking.obj','object_sha256'),('sub_vector.obj','authored_vector_object_sha256'),('vector_length_rz.obj','authored_length_object_sha256')):
            object_path=str(baseline/name);assert current['kept_objects_sha256'][object_path]==b[key]==sha(object_path)
    assert sha(r/'outputs/sonic-adventure/jp_port_tools/build_native_camera_tracking.py')==b['authored_builder_sha256']
    assert sha(r/'outputs/sonic-adventure/native/jp_native_sub_vector.c')==b['authored_vector_source_sha256']
    assert sha(r/'outputs/sonic-adventure/native/jp_native_vector_length_rz.c')==b['authored_length_source_sha256']
    pin=json.loads((r/'outputs/sonic-adventure/jp_port_tools/jp_camera_external_inputs.json').read_bytes())
    assert sha(a.binary)==pin['original_binary_sha256']==b['original_binary_sha256'] and sha(a.numeric_dll)==pin['numerical_model_DLL_sha256']
    sp=r/'work/sonic-adventure/reshaped-sonic-adventure-review/config/1st_read/symbols.txt';assert sha(sp)==pin['files_sha256']['config/1st_read/symbols.txt']
    symbols={n:int(at,16) for at,n in re.findall(r'^(0x[0-9a-f]+)\s+(\S+)\s*$',sp.read_text(),re.M)}
    sys.path.insert(0,str(r/'outputs/sonic-adventure'));import verify_startup as executor
    from model_reference import make_reference
    from verify_fpu_cleanup_transfer import Fpu
    reference,hashes=make_reference(executor)
    service=service_for(bind(C.CDLL(str(a.numeric_dll.resolve())),'sa_sh4_vector_numeric',I,U,P,U))
    directory=os.add_dll_directory(str(Path(current['frames_DLL']).parent));lib=C.CDLL(current['frames_DLL'])
    ram=bytearray(16<<20);image=a.binary.read_bytes();ram[0x10000:0x10000+len(image)]=image;BASE=0x8c000000
    def put(at,data):ram[at-BASE:at-BASE+len(data)]=data
    def get(at,n):return bytes(ram[at-BASE:at-BASE+n])
    rng=random.Random(0x54524143);checks=0;calls=collections.Counter();last={};seen=set()
    entries={symbols[n]:n for n in b['functions']+['njSubVector','njScalor','camera_set_adjust','camera_place_look_at']}
    def trace(pc,*_):
        if pc in entries:seen.add(entries[pc])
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
        for n,v in regs.items():s.r[n]=v&0xffffffff
        reference(ram,s,fpu=fp,vector_instruction=service,special={'gbr':0,'r_bank':[0]*8},trace=trace,instruction_budget=150000)
        check(s.r[15]==0x8cf00000 and (fp.fpscr>>21)&1==bank,'Original stack and selected floating bank restored '+name)
        if name not in ('camera_start_at_player',):match(words(fp.banks[bank^1]),inactive,'Original inactive floating bank unchanged '+name)
        calls[name]+=1
    def addr(n):return C.addressof((C.c_ubyte*1).in_dll(lib,n))
    state=addr('camera_state_record');control=Control.in_dll(lib,'camera_control_record');adjust=addr('camera_adjust_record')
    moved=addr('camera_moved');player_last=addr('camera_player_last');last_pos=addr('camera_last_pos');still=I.in_dll(lib,'camera_player_still')
    players=(P*8).in_dll(lib,'player_work');work_pointer=P.in_dll(lib,'camera_work');adjusts=P.in_dll(lib,'camera_adjusts')
    table=(Adjust*27).from_address(P.from_address(addr('camera_mode_table')+16).value)
    steps=U.in_dll(lib,'camera_steps');restored=U.in_dll(lib,'camera_restored_steps')
    regions=[(state,84),(C.addressof(control),C.sizeof(control)),(adjust,24),(moved,12),(player_last,12),(last_pos,12),(C.addressof(players),C.sizeof(players))]
    saved=[(p,C.string_at(p,n)) for p,n in regions];old=(work_pointer.value,adjusts.value,still.value,steps.value,restored.value)
    check(C.sizeof(Control)==224 and C.sizeof(Adjust)==16,'Independent native control/adjust layouts')
    def work_guest_to_host(raw,seed):
        out=bytearray(seed);out[:20]=raw[:20]
        for old,new,n in ((20,32,12),(32,44,12),(44,56,12)):out[new:new+n]=raw[old:old+n]
        for old,new in ((56,72),(60,80)):
            pointer=struct.unpack_from('<I',raw,old)[0];struct.pack_into('<Q',out,new,0x100000000+pointer if pointer else 0)
        return bytes(out)
    guest=0x8cd00010;other=0x8cd00110
    try:
        sub=bind(lib,'njSubVector',None,P,P)
        edge=[0,0x80000000,1,0x80000001,0x800000,0x3dcccccc,0x3f800000,0xbf800000,0x7f7fffff,0x7f800000,0xff800000,0x7fc12345]
        for bank in (0,1):
          for offset in (-8,-4,0,4,8,12,16):
           for case in range(32):
            values=[edge[(case+i)%len(edge)] if case<12 else rng.getrandbits(32) for i in range(12)]
            raw=b'\xa5'*16+words(values)+b'\xa5'*16;host=C.create_string_buffer(raw,len(raw));put(guest-16,raw)
            last=dict(function='njSubVector',bank=bank,offset=offset,case=case)
            execute('njSubVector',bank,{4:guest+8,5:guest+8+offset});sub(C.addressof(host)+24,C.addressof(host)+24+offset)
            match(bytes(host),get(guest-16,len(raw)),'Whole SDK subtraction with overlaps/NaNs/denormals and guards')
        measure=bind(lib,'camera_measure_move',None);note=bind(lib,'camera_note_player_still',None)
        length=bind(lib,'njScalor',F,P)
        for bank in (0,1):
          for case in range(128):
            values=words([0x3dcccccc+case%5-2,0,0]) if case<16 else floats([rng.uniform(-2000,2000) for _ in range(3)])
            host=C.create_string_buffer(b'\xa5'*16+values+b'\xa5'*16,44);put(guest,values)
            last=dict(function='njScalor',bank=bank,case=case);fp=Fpu();fp.fpscr=0x40001|(bank<<21)
            s=executor.State();s.pc=symbols['njScalor'];s.pr=0x8cfed000;s.r[15]=0x8cf00000;s.r[4]=guest
            reference(ram,s,fpu=fp,vector_instruction=service,special={'gbr':0,'r_bank':[0]*8},trace=trace,instruction_budget=1000)
            calls['njScalor']+=1
            match(struct.pack('<f',length(C.addressof(host)+16)),words([fp.banks[bank][0]]),'Whole original SDK FIPR/FSQRT length')
            check(bytes(host)==b'\xa5'*16+values+b'\xa5'*16 and s.r[15]==0x8cf00000,'Length preserves input, guards and original stack')
        for bank in (0,1):
          for case in range(128):
            raw=bytearray(rng.randbytes(64));raw[32:44]=floats([rng.uniform(-2000,2000) for _ in range(3)])
            seed=rng.randbytes(88);native=work_guest_to_host(raw,seed);host=C.create_string_buffer(b'\xa5'*16+native+b'\xa5'*16,120)
            work_pointer.value=C.addressof(host)+16;put(symbols['camera_work'],words([guest]));put(guest-16,b'\xa5'*16+raw+b'\xa5'*16)
            previous=floats([rng.uniform(-2000,2000) for _ in range(3)]);C.memmove(last_pos,previous,12);put(symbols['camera_last_pos'],previous)
            last=dict(function='camera_measure_move',bank=bank,case=case);execute('camera_measure_move',bank,{});measure()
            match(C.string_at(moved,12),get(symbols['camera_moved'],12),'Whole original measured displacement')
            match(C.string_at(last_pos,12),get(symbols['camera_last_pos'],12),'Whole original last camera position')
            match(bytes(host),b'\xa5'*16+native+b'\xa5'*16,'Measure preserves borrowed work and guards')
            # Probe both the land flag and adjacent binary32 values around 0.1.
            delta=struct.unpack('<f',words([0x3dcccccc+(case%5)-2]))[0] if case<80 else rng.uniform(-1.,1.)
            raw[32:44]=floats([delta,0.,0.]);struct.pack_into('<H',raw,4,case%4)
            native=work_guest_to_host(raw,seed);C.memmove(C.addressof(host)+16,native,88);put(guest,raw);players[0]=C.addressof(host)+16
            put(symbols['player_work'],words([guest]));C.memset(player_last,0,12);put(symbols['camera_player_last'],bytes(12));still.value=77;put(symbols['camera_player_still'],words([77]))
            last=dict(function='camera_note_player_still',bank=bank,case=case);execute('camera_note_player_still',bank,{});note()
            match(words([still.value]),get(symbols['camera_player_still'],4),'Whole original player still decision at land/distance boundary')
            match(C.string_at(player_last,12),get(symbols['camera_player_last'],12),'Whole original remembered player position')
            match(bytes(host),b'\xa5'*16+native+b'\xa5'*16,'Still test preserves borrowed player and guards')
        settle=bind(lib,'camera_settle_adjust',None,P,P);adjusts.value=C.addressof(table)
        put(symbols['camera_adjusts'],words([symbols['camera_adjust_list']]))
        for bank in (0,1):
          for mode in range(27):
           for case in range(48):
            first=bytearray(64);second=bytearray(64);seed=rng.randbytes(88)
            delta=0. if case<8 else struct.unpack('<f',words([0x3dcccccc+(case%5)-2]))[0]
            first[32:44]=floats([delta,0.,0.]);turn=(0,90,91,92,65535,-65535,32768,-32768)[case%8]
            struct.pack_into('<3i',first,20,turn,0,0)
            if case>=16:
                point=[rng.uniform(-1000.,1000.) for _ in range(3)]
                second[32:44]=floats(point);first[32:44]=floats([v+rng.uniform(-.08,.08) for v in point])
                angles=[0,0,0];angles[case%3]=turn;struct.pack_into('<3i',first,20,*angles)
            h1=work_guest_to_host(first,seed);h2=work_guest_to_host(second,seed)
            one=C.create_string_buffer(b'\xa5'*16+h1+b'\xa5'*16,120);two=C.create_string_buffer(b'\xa5'*16+h2+b'\xa5'*16,120)
            put(guest,first);put(other,second);control_seed=rng.randbytes(224);C.memmove(C.addressof(control),control_seed,224)
            control.adjust=mode;control.adjust_step=table[mode].step
            # SH-4 pointer fields are four bytes; compare the changed fields and
            # all other bytes in each ABI separately, with real adjust tables.
            guest_control=bytearray(rng.randbytes(160));guest_control[9]=mode;guest_control[16:20]=get(symbols['camera_adjust_list']+mode*8+4,4)
            put(symbols['camera_control_record'],guest_control)
            adjust_seed=rng.randbytes(24);C.memmove(adjust,adjust_seed,24);put(symbols['camera_adjust_record'],adjust_seed)
            before_host=C.string_at(C.addressof(control),224)
            last=dict(function='camera_settle_adjust',bank=bank,adjust=mode,case=case)
            execute('camera_settle_adjust',bank,{4:guest,5:other});settle(C.addressof(one)+16,C.addressof(two)+16)
            got=get(symbols['camera_control_record'],160);chosen=got[9]
            expected_host=bytearray(before_host);expected_host[9]=chosen
            struct.pack_into('<Q',expected_host,Control.adjust_step.offset,table[chosen].step)
            match(C.string_at(C.addressof(control),224),bytes(expected_host),'Complete native control matches original chosen adjust/provider')
            expected_guest=bytearray(guest_control);expected_guest[9]=chosen;expected_guest[16:20]=get(symbols['camera_adjust_list']+chosen*8+4,4)
            match(got,bytes(expected_guest),'Original control changes only adjust and its callback pointer')
            match(C.string_at(adjust,24),get(symbols['camera_adjust_record'],24),'Whole original adjust work including step reset')
            check(bytes(one)==b'\xa5'*16+h1+b'\xa5'*16 and bytes(two)==b'\xa5'*16+h2+b'\xa5'*16,'Settle preserves both borrowed work records and guards')
        # Startup uses the real native matrix stack and placement, with each
        # whole original call starting from the same identity matrix stack.
        start=bind(lib,'camera_start_at_player',None);init=bind(lib,'njInitMatrix',None,P,I,I);unit=bind(lib,'njUnitMatrix',None,P)
        identity=floats([1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]);stack=C.create_string_buffer(b'\xa5'*4096,4096);matrix_guest=0x8cd10040
        for bank in (0,1):
          for case in range(32):
            raw=bytearray(rng.randbytes(64));raw[32:44]=floats([rng.uniform(-2000,2000) for _ in range(3)])
            angles=[0,0,0] if case==0 else [rng.randrange(-65536,65536) for _ in range(3)];raw[20:32]=struct.pack('<3i',*angles)
            seed=rng.randbytes(88);native=work_guest_to_host(raw,seed);host=C.create_string_buffer(b'\xa5'*16+native+b'\xa5'*16,120)
            camera_seed=rng.randbytes(88);camera_guest_seed=rng.randbytes(64)
            camera_native=work_guest_to_host(camera_guest_seed,camera_seed)
            camera_host=C.create_string_buffer(b'\xa5'*16+camera_native+b'\xa5'*16,120)
            players[0]=C.addressof(host)+16;work_pointer.value=C.addressof(camera_host)+16
            put(symbols['player_work'],words([guest]));put(symbols['camera_work'],words([other]));put(guest,raw);put(other,camera_guest_seed)
            state_seed=rng.randbytes(84);C.memmove(state,state_seed,84);put(symbols['camera_state_record'],state_seed)
            steps.value=123;restored.value=456;put(symbols['camera_steps'],words([123]));put(symbols['camera_restored_steps'],words([456]))
            init(C.addressof(stack)+64,32,0);C.memmove(addr('_unit_matrix_'),identity,64);unit(None)
            put(symbols['_unit_matrix_'],identity);put(matrix_guest-64,b'\xa5'*4096);put(matrix_guest,identity)
            for n,value in (('_nj_current_matrix_ptr_',matrix_guest),('_nj_base_matrix_ptr_',matrix_guest),('_max_stack_size_',32),('_stack_size_',1)):
                put(symbols[n],words([value]))
            last=dict(function='camera_start_at_player',bank=bank,case=case,angles=angles)
            execute('camera_start_at_player',bank,{});start()
            match(C.string_at(state,84),get(symbols['camera_state_record'],84),'Whole original startup state with rotated player up vector')
            match(bytes(camera_host),b'\xa5'*16+work_guest_to_host(get(other,64),camera_seed)+b'\xa5'*16,'Whole original startup work and native guards')
            check(bytes(host)==b'\xa5'*16+native+b'\xa5'*16 and get(guest,64)==raw,'Startup preserves actual borrowed player work')
            check(steps.value==restored.value==0 and get(symbols['camera_steps'],4)==get(symbols['camera_restored_steps'],4)==bytes(4),'Original startup resets both step counters')
            check(P.in_dll(lib,'_nj_current_matrix_ptr_').value==C.addressof(stack)+64 and I.in_dll(lib,'_stack_size_').value==1,'Startup restores native matrix stack pointer/depth')
            check(get(symbols['_nj_current_matrix_ptr_'],4)==words([matrix_guest]) and get(symbols['_stack_size_'],4)==words([1]),'Original startup restores matrix stack pointer/depth')
            check(bytes(stack[:64])+bytes(stack[-64:])==b'\xa5'*128,'Startup matrix stack guards preserved')
    finally:
        for p,raw in saved:C.memmove(p,raw,len(raw))
        work_pointer.value,adjusts.value,still.value,steps.value,restored.value=old
    for p,h in current['kept_objects_sha256'].items():check(sha(p)==h,'Preserved qualified object '+Path(p).name)
    report=dict(status='VERIFIED_WHOLE_ORIGINAL_STARTUP_TRACKING_CALLS',checks=checks,total_original_calls=sum(calls.values()),original_calls=dict(calls),
        observed_original_entries=sorted(seen),both_floating_banks=True,original_game_function_hooks=False,
        original_binary_sha256=sha(a.binary),numerical_model_DLL_sha256=sha(a.numeric_dll),reference_sha256=hashes,
        frames_DLL_sha256=current['frames_DLL_sha256'],build_receipt_sha256=sha(a.build/'verification.json'),verifier_sha256=sha(__file__),
        tracking_reference_build_receipt_sha256=sha((a.tracking_baseline or a.build)/'verification.json'),
        full_scheduled_camera_task_verified=False,live_gameplay_verified=False,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({n:report[n] for n in ('status','checks','total_original_calls','original_calls')}));directory.close()

if __name__=='__main__':main()
