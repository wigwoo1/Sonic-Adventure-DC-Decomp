"""Recover original camera level/override state, preserving existing camera_work."""
import argparse,copy,hashlib,json,re,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols
from native_movie_plan import PIN


def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    link=b['event_controls_build']['command'][:];kept={x:sha(x) for x in link if x.endswith('.obj')};providers={}
    for obj in kept:
        for s in coff_symbols(Path(obj)):
            if s['section']>0:providers.setdefault(s['name'],[]).append(obj)
    assert len(providers['camera_work'])==1
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':src/camera/camera.c'])
    assert raw==(u/'src/camera/camera.c').read_bytes()
    names=('camera_set_start_mode','camera_set_restore_mode','camera_get_perspective','camera_set_default_mode',
        'camera_set_mode','camera_override_mode','camera_override','camera_restore','camera_override_high',
        'camera_override_mode_high','camera_restore_high','camera_take','camera_release','camera_mode_change_step',
        'camera_at_event_level','camera_at_comp_level','camera_get_steps','camera_reset_steps','camera_set_adjust',
        'camera_get_adjust','camera_get_mode')
    bodies={n:function(raw,n) for n in names};assert not set(names)&set(providers)
    globals=raw[raw.index(b'struct camera_place camera_place;'):raw.index(b'/* the camera\'s work as it was')]
    variables=re.findall(rb'^.*?\b([A-Za-z_]\w*)(?:\[[^\n]*\])?;',globals,re.M)
    assert len(variables)==len(set(variables)) and b'camera_control_record' in variables and b'camera_work' not in variables
    assert not {n.decode() for n in variables}&set(providers)
    pointers=raw[raw.index(b'struct camera_state *const camera_state'):raw.index(b'/* how far above its target')]
    macros=raw[raw.index(b'#define SAVE_SLOT'):raw.index(b'/* run the mode of the act\'s first collision')]
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    source=d/'external_camera_overrides.c'
    source.write_bytes(b'#include <string.h>\n#undef NULL\n#include "system/task.h"\n#include "camera/camera.h"\n'+globals+pointers+macros+
        b'\nstatic void camera_mode_change_step(struct task *);\n'+b'\n'.join(bodies.values())+b'\n#include "test_native_camera_overrides.h"\n')
    cmd=b['event_queues_build']['compile_commands'][0][:];obj=d/'camera_overrides.obj';cmd[cmd.index('-c')+1]=str(source);cmd[cmd.index('-o')+1]=str(obj)
    cmd+=['-Wno-missing-braces'];run=subprocess.run(cmd,capture_output=True);(d/'compile.log').write_bytes(run.stdout+run.stderr)
    assert run.returncode==0 and not run.stdout and not run.stderr,run.stderr.decode(errors='replace')
    link.insert(link.index('-o'),str(obj));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    public=[n for n in names if not bodies[n].startswith(b'static ')]
    for n in public:link+=['-Xlinker','/export:'+n]
    for n in [x.decode() for x in variables]+['camera_state']:link+=['-Xlinker','/export:'+n+',DATA']
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]))
    run=subprocess.run([link[0],'@'+str(rsp)],capture_output=True);(d/'link.log').write_bytes(run.stdout+run.stderr)
    assert run.returncode==0 and not run.stdout and not run.stderr,run.stderr.decode(errors='replace')
    for x,h in kept.items():assert sha(x)==h,x
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    authored=[r/'outputs/sonic-adventure/native/test_native_camera_overrides.h',Path(__file__).resolve()]+[r/'outputs/sonic-adventure/jp_port_tools'/n for n in ('verify_native_camera_overrides.py','verify_native_menu_entry.py')]
    out['authored_source_sha256'].update({x.relative_to(r).as_posix():sha(x) for x in authored})
    out['camera_overrides_build']=dict(command=link,compile_command=cmd,private_only=True,runtime_verified=False,
        baseline_sha256=sha(base/'build_verification.json'),original_camera_source_sha256=hashlib.sha256(raw).hexdigest(),
        original_bodies_sha256={n:hashlib.sha256(v).hexdigest() for n,v in bodies.items()},public_functions=public,
        original_global_block_sha256=hashlib.sha256(globals).hexdigest(),original_pointer_block_sha256=hashlib.sha256(pointers).hexdigest(),
        original_slot_macros_sha256=hashlib.sha256(macros).hexdigest(),generated_source_sha256=sha(source),
        kept_objects_sha256=kept,original_global_names=[x.decode() for x in variables]+['camera_state'],reused_camera_work_provider=providers['camera_work'])
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print(len(public),'original camera APIs and shared original saved-state records linked; camera_work reused.',flush=True)


if __name__=='__main__':main()
