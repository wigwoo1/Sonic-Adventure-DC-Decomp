"""Exercise the linked Japanese player-to-world helper against its SDK sequence."""
import argparse, ctypes as C, hashlib, json, math, os, struct
from pathlib import Path

def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','runtime-bundle','output'): ap.add_argument('--'+n,dest=n.replace('-','_'),type=Path,required=True)
    a=ap.parse_args();root=a.workspace.resolve();build=a.build.resolve();out=a.output.resolve();bundle=a.runtime_bundle.resolve()
    assert out.is_relative_to(root/'work/sonic-adventure') and not out.exists()
    meta=json.loads((build/'verification.json').read_bytes());dll=Path(meta['frames_DLL'])
    assert sha(dll)==meta['frames_DLL_sha256']
    assert meta['upstream_commit']=='25a3d3154dbe657325e97dbe8c5291086f6af5c0'
    for dep in ('jp_native_motion_data.dll','jp_native_gdfs.dll','jp_native_read_queue.dll','jp_native_present.dll','jp_native_logo_start.dll','jp_native_game_sound.dll'):
        assert (bundle/dep).is_file(),dep
    handle=os.add_dll_directory(str(bundle));lib=C.CDLL(str(dll));P=C.c_void_p;I=C.c_int32
    prototypes={
      'njInitMatrix':(None,[P,I,I]),'njUnitMatrix':(None,[P]),'njRotateZ':(None,[P,I]),
      'njRotateX':(None,[P,I]),'njRotateY':(None,[P,I]),'njCalcVector':(None,[P,P,P]),
      'njPopMatrix':(I,[I]),'njPushMatrix':(I,[P]),'matrix_push_unit':(I,[]),
      'player_turn_to_world':(None,[P,P]),'jp_ninja_current_matrix_storage':(P,[]),
      'jp_test_camera_placement_layout':(None,[P])
    }
    for name,(ret,args) in prototypes.items(): fn=getattr(lib,name);fn.restype=ret;fn.argtypes=args
    class Vector(C.Structure): _fields_=[('x',C.c_float),('y',C.c_float),('z',C.c_float)]
    out.mkdir();checks=0;cases=[];layout=(C.c_uint32*10)();lib.jp_test_camera_placement_layout(layout)
    assert list(layout[:7])==[88,32,44,56,72,80,84],list(layout)
    checks+=1
    identity=struct.pack('<16f',1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1)
    inputs=[
      ((0,0,0),(1.0,2.0,3.0)),((8192,0,0),(1.0,2.0,3.0)),
      ((0,16384,0),(1.0,2.0,3.0)),((0,0,-8192),(1.0,2.0,3.0)),
      ((10000,-7000,23000),(1.25,-2.5,3.75)),
      ((-65536,32768,-49152),(-8.0,0.125,9.5)),
      ((0x12345,-0x23456,0x34567),(0.0,-4.0,0.5))]
    def setup():
        stack=C.create_string_buffer(b'\xA7'*512,512);start=C.addressof(stack)+64
        lib.njInitMatrix(start,5,0);unit=(C.c_ubyte*64).in_dll(lib,'_unit_matrix_');C.memmove(unit,identity,64)
        base=C.c_void_p.in_dll(lib,'_nj_base_matrix_ptr_');current=C.c_void_p.in_dll(lib,'_nj_current_matrix_ptr_')
        active=lib.jp_ninja_current_matrix_storage();assert current.value==base.value and active
        lib.njUnitMatrix(None)
        sizes=[I.in_dll(lib,n) for n in ('_stack_size_','_max_stack_size_','_nj_matrix_flag_')]
        return stack,active,base,current,sizes
    def state_signature(state):
        stack,active,base,current,sizes=state
        return (base.value-C.addressof(stack),current.value-C.addressof(stack),tuple(x.value for x in sizes),C.string_at(active,64),C.string_at(current.value,64),bytes(stack.raw[:64]),bytes(stack.raw[-64:]))
    for index,(angles,values) in enumerate(inputs):
        work=(C.c_ubyte*88)();C.memset(work,0x5C,88);struct.pack_into('<iii',work,32,*angles);work_before=bytes(work)
        state=setup();source=Vector(*values);expected=Vector()
        assert lib.matrix_push_unit()==1
        for rotate,angle in ((lib.njRotateZ,angles[2]),(lib.njRotateX,angles[0]),(lib.njRotateY,-angles[1])):
            if angle: rotate(None,angle)
        lib.njCalcVector(None,C.byref(source),C.byref(expected));assert lib.njPopMatrix(1)==1
        expected_bits=struct.pack('<fff',expected.x,expected.y,expected.z);expected_state=state_signature(state);expected_stack=bytes(state[0].raw)
        state=setup();guard=C.create_string_buffer(b'\xD3'*40,40);ptr=C.addressof(guard)+8;struct.pack_into('<fff',guard,8,*values)
        lib.player_turn_to_world(C.addressof(work),ptr)
        actual=C.string_at(ptr,12);check_guard=bytes(guard.raw[:8]+guard.raw[20:]);
        assert actual==expected_bits,(index,actual.hex(),expected_bits.hex())
        assert bytes(work)==work_before,('task work changed',index)
        assert check_guard==b'\xD3'*28,('vector guard changed',index)
        assert state_signature(state)==expected_state,('matrix state differs from SDK sequence',index)
        assert bytes(state[0].raw)==expected_stack,('matrix stack effects differ from SDK sequence',index)
        assert all(math.isfinite(x) for x in struct.unpack('<fff',actual)),index
        checks+=5;cases.append(dict(index=index,angles=list(angles),input=list(values),output_bits=actual.hex()))
    result=dict(status='NATIVE_HELPER_VERIFIED_AGAINST_NATIVE_SDK_SEQUENCE',checks=checks,cases=cases,
      build_sha256=meta['frames_DLL_sha256'],object_sha256=meta['object_sha256'],
      task_work_layout=list(layout),task_work_size=88,task_work_angles_offset=32,vector_guards_checked=True,
      initialized_matrix_stack=True,matrix_and_task_state_matches_sdk_sequence=True,
      runtime_bundle=str(bundle),original_instruction_execution=False,
      gameplay_verified=False,playable=False)
    (out/'verification.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:result[k] for k in ('status','checks','cases','matrix_and_task_state_matches_sdk_sequence','original_instruction_execution')}))
    handle.close()

if __name__=='__main__': main()
