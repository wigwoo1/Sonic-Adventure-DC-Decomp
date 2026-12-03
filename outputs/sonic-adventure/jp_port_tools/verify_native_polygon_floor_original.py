"""One actual original polygon sweep: exact floor contact result/Y comparison."""
import json,sys,struct,ctypes as C,re,hashlib
from pathlib import Path
import argparse
ap=argparse.ArgumentParser()
for n in ('workspace','build','output'):ap.add_argument('--'+n,type=Path,required=True)
a=ap.parse_args();r=a.workspace.resolve();assert not a.output.exists() and a.output.resolve().is_relative_to(r/'work/sonic-adventure')
build=json.loads((a.build/'build_verification.json').read_bytes());native=json.loads((a.build/'triangle-test/verification.json').read_bytes())
assert native['status']=='PASS' and native['build_metadata_sha256']==hashlib.sha256((a.build/'build_verification.json').read_bytes()).hexdigest()
assert native['frames_DLL_sha256']==hashlib.sha256(Path(build['frames_DLL']).read_bytes()).hexdigest()
sys.path[:0]=[str(r/'outputs/sonic-adventure/jp_port_tools'),str(r/'outputs/sonic-adventure')]
from native_packet_test_support import bind
from camera_reference_numeric import service_for
from model_reference import make_reference
from verify_fpu_cleanup_transfer import Fpu
import verify_startup as ex
ref,hashes=make_reference(ex);numeric=bind(C.CDLL(str(r/'work/sonic-adventure/build/sh4_vector_numeric.dll')),'sa_sh4_vector_numeric',C.c_int,C.c_uint32,C.c_void_p,C.c_uint32);svc=service_for(numeric)
sym={n:int(a,16) for a,n in re.findall(r'^(0x[0-9a-f]+)\s+(\S+)\s*$',(r/'work/sonic-adventure/reshaped-sonic-adventure-review/config/1st_read/symbols.txt').read_text(),re.M)}
image=(r/'work/sonic-adventure/jp-ninja-math-reference/1ST_READ.BIN').read_bytes();assert hashlib.sha256(image).hexdigest()=='e038db9029bc0ea8ffdb8ec8fc2e0690d1c324f5f7179f3dc58f56574b1aeeaf';ram=bytearray(16<<20);ram[0x10000:0x10000+len(image)]=image
B=0x8c000000
def put(at,data):ram[at-B:at-B+len(data)]=data
def words(v):return struct.pack('<'+'I'*len(v),*v)
def floats(v):return struct.pack('<'+'f'*len(v),*v)
mesh,poly,near,obj,ball,stack=0x8cd00000,0x8cd00100,0x8cd00200,0x8cd00300,0x8cd00400,0x8cd10000
# Original pointer layouts from the pinned C declarations.
put(sym['collision_mesh_list'],words([mesh]));put(mesh,words([0,0,obj,1,poly,poly,0,near,0,1])+floats([16,0,0,0,0])+words([0]));put(near,words([poly]))
put(poly,words([0,0])+floats([0,0,0,256,-8,0,-8,0,0,8,8,0,-8])+words([0]))
put(ball,floats([1,0,3,0,0,-4,0,0,1,0])+bytes(92));put(sym['debug_hidden'],b'\xff')
identity=words([0x3f800000 if i%5==0 else 0 for i in range(16)])
for name,value in [('_nj_current_matrix_ptr_',stack),('_nj_base_matrix_ptr_',stack),('_stack_size_',1),('_max_stack_size_',32),('_nj_matrix_flag_',0)]:put(sym[name],words([value]))
put(stack,identity*32);put(sym['_unit_matrix_'],identity)
fp=Fpu();fp.fpscr=0x40001;fp.banks[1][:]=struct.unpack('<16I',identity)
s=ex.State();s.pc=sym['polygon_sweep'];s.pr=0x8cfed000;s.r[15]=0x8cf00000;s.sr=0x70000000;s.r[4]=ball;s.r[5]=obj;s.r[6]=1
ref(ram,s,fpu=fp,vector_instruction=svc,special={'gbr':0,'r_bank':[0]*8},instruction_budget=500000)
out=bytes(ram[ball-B:ball-B+132]);result=dict(return_value=s.r[0],ball=out.hex(),hit_pos_y_word=hex(struct.unpack_from('<I',out,100)[0]),hit_pos_y=struct.unpack_from('<f',out,100)[0],stack=struct.unpack_from('<I',ram,sym['_stack_size_']-B)[0],reference_sha256=hashes,original_binary_sha256=hashlib.sha256(image).hexdigest())
assert s.r[0]==1 and result['stack']==1
native_y=struct.unpack('<I',struct.pack('<f',native['observations'][1]))[0]
assert native_y==struct.unpack_from('<I',out,100)[0]
result.update(status='PASS',native_y_word=hex(native_y),comparison_scope='One floor contact result and Y word only; not complete ball or general numeric qualification',original_game_hooks=False,verifier_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),native_report_sha256=hashlib.sha256((a.build/'triangle-test/verification.json').read_bytes()).hexdigest(),playable=False,overall_completion_percent=10)
a.output.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
