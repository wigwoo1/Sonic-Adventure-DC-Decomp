"""Execute complete original world removal and mesh invalidation, without hooks."""
import argparse,collections,ctypes as C,hashlib,inspect,json,random,re,struct,sys
from pathlib import Path
from native_packet_test_support import bind
P,I,U=C.c_void_p,C.c_int32,C.c_uint32
class Entry(C.Structure):_fields_=[('flags',I),('object',P),('owner',P)]
class Mesh(C.Structure):
    _fields_=[('next',P),('prev',P),('object',P),('flags',I),('polygons',P),('last',P),('unknown18',I),
              ('near',P),('unknown20',I),('near_count',I),('span',C.c_float),('unknown2c',I),('center',C.c_float*3),('unknown3c',I)]

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','binary','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    b=json.loads((a.build/'verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    assert sha(r/'outputs/sonic-adventure/jp_port_tools/build_native_world_remove.py')==b['authored_builder_sha256']
    assert sha(r/'outputs/sonic-adventure/native/test_native_world_remove.h')==b['fixture_sha256']
    assert sha(a.build/'ground_world.obj')==b['object_sha256']
    pin=json.loads((r/'outputs/sonic-adventure/jp_port_tools/jp_camera_external_inputs.json').read_bytes())
    assert sha(a.binary)==pin['original_binary_sha256']
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review'
    for path,h in b['original_source_sha256'].items():assert sha(u/path)==h
    symbols_path=u/'config/1st_read/symbols.txt';assert sha(symbols_path)==pin['files_sha256']['config/1st_read/symbols.txt']
    symbols={n:int(v,16) for v,n in re.findall(r'^(0x[0-9a-f]+)\s+(\S+)',symbols_path.read_text(),re.M)}
    sys.path.insert(0,str(r/'outputs/sonic-adventure'));import verify_startup as executor
    f=C.CDLL(b['frames_DLL']);layout=(U*6)();bind(f,'jp_test_world_remove_layout',None,P)(layout)
    capacity=layout[0];assert list(layout)==[256,C.sizeof(Entry),Entry.object.offset,Entry.owner.offset,C.sizeof(Mesh),Mesh.object.offset]
    seed=bind(f,'jp_test_world_remove_seed',I,P,I,P);observe=bind(f,'jp_test_world_remove_observe',I,P)
    mesh_head=bind(f,'jp_test_world_remove_mesh_head',P)
    functions={'world_remove':bind(f,'world_remove',None,P,P),'collision_mesh_forget':bind(f,'collision_mesh_forget',None,P)}
    BASE=0x8c000000;OBJECTS=0x8cd40000;OWNERS=0x8cd50000;MESHES=0x8cd70010
    ram=bytearray(16<<20);raw=a.binary.read_bytes();ram[0x10000:0x10000+len(raw)]=raw
    def put(at,raw):ram[at-BASE:at-BASE+len(raw)]=raw
    def get(at,n):return bytes(ram[at-BASE:at-BASE+n])
    objects=[C.create_string_buffer(bytes([0x50+i])*96,96) for i in range(16)]
    owners=[C.create_string_buffer(bytes([0x70+i])*96,96) for i in range(16)]
    object_ids=[0]+[OBJECTS+i*96 for i in range(16)];owner_ids=[0]+[OWNERS+i*96 for i in range(16)]
    object_host={g:C.addressof(v) for g,v in zip(object_ids[1:],objects)};object_host[0]=0
    owner_host={g:C.addressof(v) for g,v in zip(owner_ids[1:],owners)};owner_host[0]=0
    for g,v in zip(object_ids[1:],objects):put(g,bytes(v))
    for g,v in zip(owner_ids[1:],owners):put(g,bytes(v))
    object_input=get(OBJECTS,len(objects)*96);owner_input=get(OWNERS,len(owners)*96)
    host_inputs=[bytes(v) for v in objects+owners]
    rng=random.Random(0x52454d56);checks=0;calls=collections.Counter();seen=set();outcomes=collections.Counter();case_count=0
    addresses={symbols[n]:n for n in functions}
    def trace(pc,*_):
        if pc in addresses:seen.add(addresses[pc])
    def check(ok,label):
        nonlocal checks
        assert ok,label;checks+=1
    counts=(0,1,2,3,7,16,255,256)
    for name in functions:
      for n in counts:
       for pattern in range(8):
        for cycle in range(4):
            entries=C.create_string_buffer(rng.randbytes(capacity*C.sizeof(Entry)),capacity*C.sizeof(Entry))
            guest_entries=bytearray(rng.randbytes(capacity*12));target=owner_ids[9]
            rows=[]
            for i in range(capacity):
                owner=owner_ids[rng.randrange(1,9)];obj=object_ids[rng.randrange(1,9)];flags=rng.getrandbits(32)
                rows.append([flags,obj,owner])
            if n:
                if pattern==1:rows[0][2]=target
                elif pattern==2:rows[n//2][2]=target
                elif pattern==3:rows[n-1][2]=target
                elif pattern in (4,5):rows[0][2]=rows[n-1][2]=target
                elif pattern==6:target=0;rows[n//2][2]=0
                elif pattern==7:
                    for i in range(min(n,3)):rows[i][2]=target
            object_arg=object_ids[9 if pattern==0 else 1+cycle]
            for i,(flags,obj,owner) in enumerate(rows):
                struct.pack_into('<III',guest_entries,i*12,flags,obj,owner)
                host=Entry.from_buffer(entries,i*C.sizeof(Entry));host.flags=C.c_int32(flags).value;host.object=object_host[obj];host.owner=owner_host[owner]
            mesh_count=(0,1,2,7,16)[(n+pattern+cycle)%5]
            mesh_arena=C.create_string_buffer(rng.randbytes(max(1,mesh_count)*128),max(1,mesh_count)*128)
            mesh_before=[];guest_before=[]
            for i in range(mesh_count):
                at=MESHES+i*96;guest=bytearray(rng.randbytes(96));mesh=Mesh.from_buffer(mesh_arena,i*128+16)
                mesh.next=C.addressof(mesh_arena)+(i+1)*128+16 if i+1<mesh_count else None
                obj=object_ids[1+rng.randrange(8)]
                if pattern in (1,4):obj=object_arg if i in (0,mesh_count-1) else obj
                elif pattern==2 and i==mesh_count//2:obj=object_arg
                elif pattern==3 and i==mesh_count-1:obj=object_arg
                elif pattern==6 and i==0:obj=0
                mesh.object=object_host[obj]
                struct.pack_into('<I',guest,16,(at+96 if i+1<mesh_count else 0));struct.pack_into('<I',guest,24,obj)
                put(at-16,guest);guest_before.append(bytes(guest));mesh_before.append(C.string_at(C.addressof(mesh_arena)+i*128,128))
            head=C.addressof(mesh_arena)+16 if mesh_count else None
            check(seed(entries,n,head)==0,'Seed actual world registry and existing mesh owner')
            put(symbols['world_added'],guest_entries);put(symbols['world_added_count'],struct.pack('<h',n))
            put(symbols['collision_mesh_list'],struct.pack('<I',MESHES if mesh_count else 0))
            native_before=bytes(entries);loops=3 if pattern==7 and name=='world_remove' else 1
            cleared_before=set();previous_count=n
            for repeat in range(loops):
                s=executor.State();s.pc=symbols[name];s.pr=0x8cfed000;s.sr=0x70000000;s.r[15]=0x8cf00000
                saved={i:rng.getrandbits(32) for i in range(8,15)}
                for i,v in saved.items():s.r[i]=v
                s.r[4]=target if name=='world_remove' else object_arg;s.r[5]=object_arg
                executor.reference(ram,s,trace=trace,instruction_budget=100000)
                calls[name]+=1
                if name=='world_remove':functions[name](owner_host[target],object_host[object_arg])
                else:functions[name](object_host[object_arg])
                check(s.r[15]==0x8cf00000 and all(s.r[i]==v for i,v in saved.items()),'Original stack and callee-saved registers restored')
                expected_count=struct.unpack('<h',get(symbols['world_added_count'],2))[0]
                output=C.create_string_buffer(b'\xa5'*16+bytes(capacity*C.sizeof(Entry))+b'\x5a'*16,capacity*C.sizeof(Entry)+32)
                check(observe(C.addressof(output)+16)==expected_count,'Complete original registry count')
                expected=bytearray(native_before);original=get(symbols['world_added'],capacity*12)
                for i in range(capacity):
                    flags,obj,owner=struct.unpack_from('<III',original,i*12)
                    struct.pack_into('<I',expected,i*C.sizeof(Entry),flags)
                    struct.pack_into('<Q',expected,i*C.sizeof(Entry)+Entry.object.offset,object_host[obj])
                    struct.pack_into('<Q',expected,i*C.sizeof(Entry)+Entry.owner.offset,owner_host[owner])
                check(bytes(output)[16:-16]==bytes(expected),'Every registry record, retained tail and native padding')
                check(bytes(output)[:16]==b'\xa5'*16 and bytes(output)[-16:]==b'\x5a'*16,'Snapshot output guards')
                invalidated=[]
                for i in range(mesh_count):
                    at=MESHES+i*96;original=get(at-16,96);before=guest_before[i]
                    obj=struct.unpack_from('<I',original,24)[0];oldobj=struct.unpack_from('<I',before,24)[0]
                    expected_guest=bytearray(before);struct.pack_into('<I',expected_guest,24,obj)
                    check(original==expected_guest,'Original entire mesh/guard region changes only its object pointer')
                    expected_mesh=bytearray(mesh_before[i]);struct.pack_into('<Q',expected_mesh,16+Mesh.object.offset,object_host[obj])
                    check(C.string_at(C.addressof(mesh_arena)+i*128,128)==bytes(expected_mesh),'Native entire mesh/guard region matches original invalidation')
                    if oldobj and not obj:invalidated.append(i)
                newly_invalidated=set(invalidated)-cleared_before;cleared_before=set(invalidated)
                check(len(newly_invalidated)<=1,'Only first matching mesh is invalidated per call')
                check(mesh_head()==head,'Existing mesh list head remains unchanged')
                check([bytes(v) for v in objects+owners]==host_inputs and get(OBJECTS,len(object_input))==object_input and
                      get(OWNERS,len(owner_input))==owner_input,'Borrowed tasks and objects are never modified')
                outcomes[name+('_owner_absent' if expected_count==previous_count else '_removed') if name=='world_remove' else name+('_mesh_cleared' if newly_invalidated else '_unchanged')]+=1
                previous_count=expected_count
            case_count+=1
      print(name,'complete original calls passed',flush=True)
    check(seen==set(functions),'Both original bodies reached without hooks')
    for p,h in b['kept_objects_sha256'].items():check(sha(p)==h,'Preserved baseline object '+Path(p).name)
    result=dict(status='VERIFIED_WHOLE_ORIGINAL_WORLD_REMOVAL',checks=checks,cases=case_count,original_calls=dict(calls),outcomes=dict(outcomes),
        native_registry_capacity=capacity,full_registry_records_compared=True,full_mesh_records_and_guards_compared=True,
        original_function_hooks=False,software_instruction_model=True,physical_hardware_validation=False,
        frames_DLL_sha256=b['frames_DLL_sha256'],original_binary_sha256=sha(a.binary),
        reference_sha256=hashlib.sha256(inspect.getsource(executor.reference).encode()).hexdigest(),verifier_sha256=sha(__file__),
        playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(dict(checks=checks,original_calls=dict(calls))))

if __name__=='__main__':main()
