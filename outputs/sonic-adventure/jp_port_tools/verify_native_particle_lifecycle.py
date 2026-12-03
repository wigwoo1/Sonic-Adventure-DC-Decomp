"""Exercise linked original particle pools and borrowed buffers on the real heap."""
import argparse,ctypes as C,hashlib,json,os
from pathlib import Path
from verify_native_audio import bind
P=C.c_void_p;I=C.c_int32;U=C.c_uint32;F=C.c_float
class Vars(C.Union):_fields_=[('l',I*2),('f',F*2),('p',P*2)]
class Particle(C.Structure):
    _fields_=[('next',P),('step',P),('life',C.c_uint8),('unknown',C.c_uint8),('frame',C.c_int16),('angle',I),('time',F),('scale',F),('pos',F*3),('speed',F*3),('color',F*4),('depth',F),('vars',Vars)]
class Pool(C.Structure):
    _fields_=[('next',P),('particles',P),('step',P),('count',I),('anim',P),('flags',I),('work',P)]
class Anim(C.Structure):_fields_=[('textures',P),('frames',P),('count',I),('src',I),('dst',I)]
p=argparse.ArgumentParser();p.add_argument('--build',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
b=json.loads((a.build/'build_verification.json').read_bytes());dll=Path(b['frames_DLL']);assert hashlib.sha256(dll.read_bytes()).hexdigest()==b['frames_DLL_sha256']
keep=os.add_dll_directory(str(dll.parent));present=C.CDLL(b['present_DLL']);f=C.CDLL(str(dll))
bind(f,'jp_heap_reset',None)();stats=bind(f,'jp_heap_statistics',None,P,P)
def heap():
    total=I();largest=I();stats(C.byref(total),C.byref(largest));return total.value,largest.value
before=heap();buffer=(Particle*8)();anim=Anim();init=bind(f,'particle_init',None,P,U)
create=bind(f,'particle_pool_create',P,P,U);allocate=bind(f,'particle_alloc',P,P,P)
free=bind(f,'particle_free_all',None);release=bind(f,'particle_pool_release',None,P)
init(buffer,8);assert not create(None,0)
pool=create(C.byref(anim),32);assert pool;state=Pool.from_address(pool)
assert state.count==0 and C.string_at(state.work,32)==bytes(32)
bind(f,'particle_set_depth',None,F)(12.5)
items=[allocate(pool,None) for _ in range(8)]
assert len(set(items))==8 and all(items) and not allocate(pool,None)
assert set(items)=={C.addressof(buffer)+i*C.sizeof(Particle) for i in range(8)}
assert all(Particle.from_address(x).depth==12.5 for x in items) and state.count==8
step=bind(f,'particle_pool_step',I,P)
assert step(pool)==1
bind(f,'particle_pool_pause',None,P)(pool);assert step(pool)==0
bind(f,'particle_pool_resume',None,P)(pool);assert step(pool)==1
release(pool);assert state.count==0 and not state.particles and step(pool)==0
release(pool);assert state.count==0
other=create(C.byref(anim),0);assert other and not Pool.from_address(other).work
reused=[allocate(other,None) for _ in range(8)];assert set(reused)==set(items) and not allocate(other,None)
free();assert heap()==before
free();assert heap()==before
other=create(C.byref(anim),0);assert other
assert all(allocate(other,None) for _ in range(8)) and not allocate(other,None)
free();assert heap()==before
# Exercise the real update path on a non-drawing substep.
assert bind(f,'jp_clock_initialize',I,P,P,C.c_uint64)(None,None,0)==0
assert bind(f,'jp_clock_reset_timer1',I,U)(12500000)==0
bind(f,'jp_clock_write_tstr',None,C.c_uint8)(2)
frame=I.in_dll(f,'frame_step');saved_frame=frame.value;frame.value=1
sound=C.CDLL(b['game_sound_DLL']);debug=I.in_dll(sound,'debug_page');saved_debug=debug.value;debug.value=0
calls=[]
callback_type=C.CFUNCTYPE(None,P,P)
@callback_type
def particle_step(ptr,owner):
    calls.append((ptr,owner));Particle.from_address(ptr).life+=1
run=bind(f,'particle_run',None)
try:
    pool=create(C.byref(anim),0);assert pool
    item=allocate(pool,C.cast(particle_step,P));assert item
    Particle.from_address(item).life=0
    bind(f,'particle_pool_pause',None,P)(pool)
    run();assert calls==[(item,pool)] and Particle.from_address(item).life==1
    bind(f,'particle_pool_kill',None,P)(pool)
    run();assert len(calls)==2 and Particle.from_address(item).life==2
    bind(f,'particle_kill',None,P)(item)
    run();assert len(calls)==2 and Pool.from_address(pool).count==0
    run();assert heap()==before  # Empty dead pool is retired next pass.
    other=create(C.byref(anim),0);assert other
    assert all(allocate(other,None) for _ in range(8)) and not allocate(other,None)
    free();assert heap()==before
    assert bind(f,'jp_clock_status',I)()==0
finally:
    frame.value=saved_frame;debug.value=saved_debug
    bind(f,'jp_clock_shutdown',None)()
result={'status':'original_particle_lifecycle_update_and_heap_recovery_verified','particle_bytes':C.sizeof(Particle),'pool_bytes':C.sizeof(Pool),'capacity':8,'frames_DLL_sha256':b['frames_DLL_sha256'],'verifier_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'heap_before_after':before,'verified':['zeroed pool work','capacity exhaustion','borrowed buffer addresses','depth initialization','pause/resume','release and particle reuse','repeat free-all','full heap recovery'],'particle_run_verified':True,'particle_render_verified':False,'update_callback_count':len(calls),'dead_pool_cleanup_verified':True,'overall_completion_percent':10}
assert not a.output.exists();a.output.write_text(json.dumps(result,indent=2)+'\n');print(result['status'])
