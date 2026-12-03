"""Complete original/native ray-query records through actual world listing."""
import argparse,ctypes as C,hashlib,json,re,struct,sys
from pathlib import Path
from native_packet_test_support import bind
from camera_reference_numeric import service_for
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def words(v):return struct.pack('<'+'I'*len(v),*v)
def floats(v):return struct.pack('<'+'f'*len(v),*v)
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    b=json.loads((a.build/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    for n,h in b['authored_source_sha256'].items():assert sha(r/n)==h,n
    pin=json.loads((r/'outputs/sonic-adventure/jp_port_tools/jp_camera_external_inputs.json').read_bytes())
    binary=r/'work/sonic-adventure/jp-ninja-math-reference/1ST_READ.BIN';numeric=r/'work/sonic-adventure/build/sh4_vector_numeric.dll'
    assert sha(binary)==pin['original_binary_sha256'] and sha(numeric)==pin['numerical_model_DLL_sha256']
    symbols=r/'work/sonic-adventure/reshaped-sonic-adventure-review/config/1st_read/symbols.txt';assert sha(symbols)==pin['files_sha256']['config/1st_read/symbols.txt']
    sym={n:int(at,16) for at,n in re.findall(r'^(0x[0-9a-f]+)\s+(\S+)\s*$',symbols.read_text(),re.M)}
    sys.path.insert(0,str(r/'outputs/sonic-adventure'));import verify_startup as ex
    from model_reference import make_reference
    from verify_fpu_cleanup_transfer import Fpu
    reference,hashes=make_reference(ex);service=service_for(bind(C.CDLL(str(numeric)),'sa_sh4_vector_numeric',C.c_int,C.c_uint32,C.c_void_p,C.c_uint32))
    fn=bind(C.CDLL(b['frames_DLL']),'jp_test_polygon_ray_case',C.c_int,C.c_void_p,C.c_void_p,C.c_uint32,C.c_int,C.c_void_p,C.c_void_p)
    image=binary.read_bytes();ram=bytearray(16<<20);ram[0x10000:0x10000+len(image)]=image;B=0x8c000000
    def put(at,data):ram[at-B:at-B+len(data)]=data
    mesh,poly,obj,model,query,stack=0x8cd00000,0x8cd00100,0x8cd00300,0x8cd00500,0x8cd00400,0x8cd10000
    identity=words([0x3f800000 if i%5==0 else 0 for i in range(16)]);records=[]
    families=[('floor',[-8,0,-8,0,0,8,8,0,-8],0),('slope_x',[-8,-4,-8,0,0,8,8,4,-8],0),('slope_z',[-8,-4,-8,0,4,8,8,-4,-8],0),('back_double',[-8,0,-8,8,0,-8,0,0,8],0x00800000)]
    for name,vertices,attr in families:
     for bank in (0,1):
      for origin,direction in [((0,3,0),(0,-1,0)),((8,3,-8),(0,-1,0)),((30,3,30),(0,-1,0)),((0,-3,0),(0,1,0)),((0,3,0),(0.70710677,-0.70710677,0)),((0,3,0),(1,0,0))]:
       for length in (0,0.005,0.01,1,3,10,400,401):
        for copies in (0,1,2):
            data=floats([length,*origin,*direction])+b'\xa5'*48
            vertices2=vertices[:]
            for j in (1,4,7):vertices2[j]+=2
            put(sym['collision_mesh_list'],words([mesh]));put(mesh,words([0,0,obj,1,poly if copies else 0,poly+64 if copies==2 else poly,0,0,0,0])+floats([16,0,0,0,0])+words([0]))
            for i in range(copies):put(poly+64*i,words([poly+64 if copies==2 and i==0 else 0,poly if i==1 else 0])+floats([0,0,0,256,*(vertices if i==0 else vertices2)])+words([attr]))
            put(obj,words([0,model])+bytes(24)+floats([1,1,1])+words([0,0]));put(model,bytes(24)+floats([0,0,0,64]))
            put(sym['world_near_added_count'],words([1]));put(sym['world_near_added'],words([1,obj,0]))
            put(sym['world_near_land_count'],words([0]));put(sym['world_land'],words([0]));put(query,data);put(sym['debug_hidden'],b'\xff')
            for n,value in [('_nj_current_matrix_ptr_',stack),('_nj_base_matrix_ptr_',stack),('_stack_size_',1),('_max_stack_size_',32),('_nj_matrix_flag_',0)]:put(sym[n],words([value]))
            put(stack,identity*32);put(sym['_unit_matrix_'],identity)
            fp=Fpu();fp.fpscr=0x40001|(bank<<21);fp.banks[bank^1][:]=struct.unpack('<16I',identity)
            state=ex.State();state.pc=sym['polygon_cast_ray'];state.pr=0x8cfed000;state.r[15]=0x8cf00000;state.sr=0x70000000;state.r[4]=query
            reference(ram,state,fpu=fp,vector_instruction=service,special={'gbr':0,'r_bank':[0]*8},instruction_budget=1000000)
            expected=bytes(ram[query-B:query-B+76]);original_stack=struct.unpack_from('<I',ram,sym['_stack_size_']-B)[0]
            inp=C.create_string_buffer(data,76);out=C.create_string_buffer(76);v=C.create_string_buffer(floats(vertices+vertices2),72);native_stack=C.c_int()
            result=fn(v,inp,attr,copies,out,C.byref(native_stack))
            row=dict(family=name,bank=bank,origin=origin,direction=direction,length=length,copies=copies,original_result=state.r[0],native_result=result,original_stack=original_stack,native_stack=native_stack.value)
            if bytes(out)!=expected or result!=state.r[0] or native_stack.value!=original_stack:
                row.update(actual=bytes(out).hex(),expected=expected.hex(),differing_word_offsets=[i for i in range(0,76,4) if bytes(out)[i:i+4]!=expected[i:i+4]],passed_cases=len(records))
                (d/'mismatch.json').write_text(json.dumps(row,indent=2)+'\n');raise AssertionError(row)
            records.append(row)
    report=dict(status='PASS',whole_original_calls=len(records),complete_76_byte_queries_compared=True,records=records,
        original_binary_sha256=sha(binary),numeric_DLL_sha256=sha(numeric),reference_sha256=hashes,verifier_sha256=sha(__file__),
        build_metadata_sha256=sha(a.build/'build_verification.json'),game_function_hooks=False,fresh_process_only=True,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print('Complete original ray queries matched:',len(records))
if __name__=='__main__':main()
