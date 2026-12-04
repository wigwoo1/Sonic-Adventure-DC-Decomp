"""Execute original camera sphere/plane/block predicates with genuine history."""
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
    for n in ('workspace','build','binary','numeric-dll','task-audit','output'):ap.add_argument('--'+n,dest=n.replace('-','_'),type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    b=json.loads((a.build/'verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    assert sha(r/'outputs/sonic-adventure/jp_port_tools/build_native_camera_shapes.py')==b['authored_builder_sha256']
    pin=json.loads((r/'outputs/sonic-adventure/jp_port_tools/jp_camera_external_inputs.json').read_bytes());assert sha(a.binary)==pin['original_binary_sha256']==b['original_binary_sha256'] and sha(a.numeric_dll)==pin['numerical_model_DLL_sha256']
    sp=r/'work/sonic-adventure/reshaped-sonic-adventure-review/config/1st_read/symbols.txt';assert sha(sp)==pin['files_sha256']['config/1st_read/symbols.txt']
    symbols={n:int(at,16) for at,n in re.findall(r'^(0x[0-9a-f]+)\s+(\S+)\s*$',sp.read_text(),re.M)}
    sys.path.insert(0,str(r/'outputs/sonic-adventure'));import verify_startup as executor
    from model_reference import make_reference
    from verify_fpu_cleanup_transfer import Fpu
    reference,hashes=make_reference(executor);service=service_for(bind(C.CDLL(str(a.numeric_dll.resolve())),'sa_sh4_vector_numeric',I,U,P,U))
    directory=os.add_dll_directory(str(Path(b['frames_DLL']).parent));lib=C.CDLL(b['frames_DLL'])
    ram=bytearray(16<<20);image=a.binary.read_bytes();ram[0x10000:0x10000+len(image)]=image;BASE=0x8c000000
    def put(at,data):ram[at-BASE:at-BASE+len(data)]=data
    def get(at,n):return bytes(ram[at-BASE:at-BASE+n])
    def address(n):return C.addressof((C.c_ubyte*1).in_dll(lib,n))
    rng=random.Random(0x53485045);checks=0;last={};calls=collections.Counter();seen=set();outcomes=collections.Counter()
    entries={symbols[n]:n for n in b['functions']+['player_get_history','player_set_history','njDistanceL2PL','njInvertMatrix','njCalcPoint']}
    def trace(pc,op,regs,*_):
        if pc in entries:seen.add(entries[pc])
        if last.get('function')=='plane_crossed_by_player':
            snapshots={0x8c01b1c4:('forward_matrix',80,64),0x8c01b1cc:('inverse_matrix',80,64),0x8c01b1dc:('local_before',68,12),0x8c01b200:('local_after',68,12),0x8c01b2e4:('hit',32,12)}
            if pc in snapshots:
                key,offset,size=snapshots[pc];last.setdefault('original_trace',{})[key]=get(regs[15]+offset,size).hex()
    def check(ok,label):
        nonlocal checks
        if not ok:(d/'mismatch.json').write_text(json.dumps(dict(label=label,last=last),indent=2)+'\n')
        assert ok,label;checks+=1
    def match(actual,expected,label):
        if actual!=expected:last.update(actual=actual.hex(),expected=expected.hex())
        check(actual==expected,label)
    def execute(name,bank,regs):
        # The inactive bank is the live XMTRX. The SDK's memory-rotation
        # implementation borrows its unused rows, so compare the same live
        # identity matrix as the native process, rather than random NaN rows.
        fp=Fpu();fp.fpscr=0x40001|(bank<<21);inactive=C.string_at(active(),64);fp.banks[bank^1][:]=struct.unpack('<16I',inactive)
        s=executor.State();s.pc=symbols[name];s.pr=0x8cfed000;s.r[15]=0x8cf00000;s.sr=0x70000000
        for n,v in regs.items():s.r[n]=v
        reference(ram,s,fpu=fp,vector_instruction=service,special={'gbr':0,'r_bank':[0]*8},trace=trace,instruction_budget=100000)
        check(s.r[15]==0x8cf00000 and (fp.fpscr>>21)&1==bank,'Original stack and floating bank restored '+name)
        match(words(fp.banks[bank^1]),inactive,'Original inactive floating bank preserved '+name);calls[name]+=1;return s
    players=(P*8).in_dll(lib,'player_work');saved_players=bytes(players)
    history_set=bind(lib,'player_set_history',I,C.c_uint8,I,P,P);history_get=bind(lib,'player_get_history',I,C.c_uint8,I,P,P)
    init=bind(lib,'njInitMatrix',None,P,I,I);active=bind(lib,'jp_ninja_current_matrix_storage',P)
    funcs={n:bind(lib,n,I,P) for n in b['functions']}
    identity=floats([1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]);stack=C.create_string_buffer(b'\xa5'*4096,4096);init(C.addressof(stack)+64,32,0)
    C.memmove(active(),identity,64)
    try:
      for bank in (0,1):
       for case in range(256):
        player=bytearray(rng.randbytes(64));collision=bytearray(rng.randbytes(64))
        centre=[0.,0.,0.];scale=[10.,20.,15.];position=[0.,4.,0.];before=[0.,-4.,-1.];after=[0.,-4.,1.]
        angles=[0,0]
        if case<64:
            pattern=case%8
            if pattern==0:position[1]=-4.
            if pattern==1:before[2]=2.;after[2]=3.
            if pattern==2:before[2]=-3.;after[2]=-2.
            if pattern==3:before[0]=after[0]=10.
            if pattern==4:before[0]=after[0]=10.0001
            if pattern==5:position[0]=100.
            if pattern==6:before[2]=after[2]=0.
            if pattern==7:before[1]=after[1]=16.
        else:
            centre=[rng.uniform(-100,100) for _ in range(3)];scale=[rng.uniform(1,60) for _ in range(3)]
            position=[centre[0]+rng.uniform(-20,20),centre[1]+4.+rng.uniform(-20,20),centre[2]+rng.uniform(-20,20)]
            before=[centre[i]+rng.uniform(-40,40) for i in range(3)];after=[centre[i]+rng.uniform(-40,40) for i in range(3)]
            angles=[rng.randrange(65536),rng.randrange(65536)]
            if case>=128:position=[centre[0]+rng.uniform(-5,5),centre[1]-4.+rng.uniform(-5,5),centre[2]+rng.uniform(-5,5)]
        player[32:44]=floats(position);struct.pack_into('<HH',collision,4,*angles);collision[8:20]=floats(centre);collision[20:32]=floats(scale)
        # Native task_work pointers differ, but these predicates read only the
        # common position and untouched input bytes; keep full guarded work.
        native=bytearray(rng.randbytes(88));native[:20]=player[:20];native[32:68]=player[20:56]
        work=C.create_string_buffer(b'\xa5'*16+bytes(native)+b'\xa5'*16,120);players[0]=C.addressof(work)+16
        guest_work=0x8cd00010;put(guest_work-16,b'\xa5'*16+player+b'\xa5'*16);put(symbols['player_work'],words([guest_work]))
        for back,point in ((1,after),(2,before)):
            raw=floats(point);p=C.create_string_buffer(raw,12);point_guest=0x8cd00100;put(point_guest,raw)
            last=dict(function='player_set_history',bank=bank,case=case,back=back)
            s=execute('player_set_history',bank,{4:0,5:back,6:point_guest,7:0})
            check(s.r[0]==history_set(0,back,p,None)==1,'Seed genuine native/original player history through matching APIs')
        history_before=[]
        for back in (1,2):
            p=C.create_string_buffer(12);check(history_get(0,back,p,None)==1,'Actual native history available');history_before.append(bytes(p))
        for name,func in funcs.items():
            guarded=b'\xa5'*16+collision+b'\xa5'*16;host=C.create_string_buffer(guarded,96);guest=0x8cd01010;put(guest-16,guarded)
            matrix_before=C.string_at(active(),64);pointers=tuple(P.in_dll(lib,n).value for n in ('_nj_base_matrix_ptr_','_nj_current_matrix_ptr_'))
            last=dict(function=name,bank=bank,case=case,collision=collision.hex(),position=position,before=before,after=after)
            if name=='plane_crossed_by_player':last.update(original_collision_plane=get(symbols['collision_plane'],24).hex(),original_history_index=get(symbols['player_history_index'],8).hex())
            s=execute(name,bank,{4:guest});actual=func(C.addressof(host)+16)
            check(actual==s.r[0],('Whole original camera shape result',name,actual,s.r[0]));outcomes[name+':'+str(actual)]+=1
            match(bytes(host),guarded,'Native predicate preserves complete collision and guards '+name)
            match(get(guest-16,96),guarded,'Original predicate preserves complete collision and guards '+name)
            match(bytes(work),b'\xa5'*16+bytes(native)+b'\xa5'*16,'Native predicate preserves borrowed player work '+name)
            match(get(guest_work-16,96),b'\xa5'*16+player+b'\xa5'*16,'Original predicate preserves borrowed player work '+name)
            check(C.string_at(active(),64)==matrix_before and tuple(P.in_dll(lib,n).value for n in ('_nj_base_matrix_ptr_','_nj_current_matrix_ptr_'))==pointers and I.in_dll(lib,'_stack_size_').value==1,'Camera shape leaves live native matrix ownership/depth unchanged')
            for back,expected in enumerate(history_before,1):
                p=C.create_string_buffer(12);check(history_get(0,back,p,None)==1 and bytes(p)==expected,'Shape preserves real native player history')
        check(bytes(stack[:64])+bytes(stack[-64:])==b'\xa5'*128,'Matrix stack guards preserved')
    finally:C.memmove(players,saved_players,len(saved_players))
    for n in b['functions']:check(outcomes[n+':0']>0 and outcomes[n+':1']>0,'Original true and false outcomes covered '+n)
    check(seen==set(entries.values()),'Complete original predicates and genuine history/matrix/plane callees observed')
    task=json.loads((a.task_audit/'verification.json').read_bytes())
    check(task['baseline_receipt_sha256']==sha(a.build/'verification.json') and task['missing']==['njDrawLine2D','polygon_find_model_heights'],'Full scheduled task audit now has exactly two unresolved providers')
    check(set(task['reused_functions'])==set(b['functions']),'Scheduled task reuses qualified collision bodies and their sole private plane')
    for p,h in b['kept_objects_sha256'].items():check(sha(p)==h,'Preserved qualified object '+Path(p).name)
    report=dict(status='VERIFIED_WHOLE_ORIGINAL_CAMERA_COLLISION_SHAPES',checks=checks,total_original_calls=sum(calls.values()),original_calls=dict(calls),
        outcomes=dict(outcomes),observed_original_entries=sorted(seen),both_floating_banks=True,original_game_function_hooks=False,real_player_history_APIs=True,
        frames_DLL_sha256=b['frames_DLL_sha256'],build_receipt_sha256=sha(a.build/'verification.json'),task_audit_receipt_sha256=sha(a.task_audit/'verification.json'),
        original_binary_sha256=sha(a.binary),numerical_model_DLL_sha256=sha(a.numeric_dll),reference_sha256=hashes,verifier_sha256=sha(__file__),
        scheduled_camera_task_linked=False,live_gameplay_verified=False,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({n:report[n] for n in ('status','checks','total_original_calls','original_calls','outcomes')}));directory.close()

if __name__=='__main__':main()
