"""Compile the original scheduled-camera closure; never stub missing providers."""
import argparse,hashlib,json,re,shutil,struct,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols
from rewrite_sprite_float_operations import rewrite
from build_native_sdk_motion import convert_casts
from native_movie_plan import PIN
def sha(p):return hashlib.sha256(p if isinstance(p,bytes) else Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','binary','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,binary,d=(getattr(a,n).resolve() for n in ('workspace','baseline','binary','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    link=[b['commands'][-1]['command'][0]]+[json.loads(v) for v in (base/'runtime-link.rsp').read_text().splitlines()]
    kept={p:sha(p) for p in link if p.endswith('.obj')};providers={s['name'] for p in kept for s in coff_symbols(Path(p)) if s['section']>0}
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';path='src/camera/camera.c'
    raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+path]);assert raw==(u/path).read_bytes()
    main_header=subprocess.check_output(['git','-C',str(u),'show',PIN+':src/main.h']);assert main_header==(u/'src/main.h').read_bytes()
    names=['camera_collisions_enabled','camera_enable_collisions','camera_disable_collisions','camera_create','camera_create_advertise',
        'camera_set_default_mode','camera_task_destroy','camera_task_draw','camera_change_act','camera_task_step','camera_test_collisions',
        'camera_start_or_end_survey','test_at_normal','test_at_area','test_at_event','sphere_holds_player','plane_crossed_by_player',
        'block_holds_player','camera_pick_next_mode','camera_enter_collision','camera_leave_collision','camera_override_mode_high',
        'camera_mode_change_step','camera_draw_tint','camera_task_draw_tint']
    all_names=names[:];shapes={'sphere_holds_player','plane_crossed_by_player','block_holds_player'}
    reused=shapes&providers;assert not reused or reused==shapes
    names=[n for n in names if n not in reused]
    assert not (set(names)-{'camera_set_default_mode','camera_mode_change_step','camera_override_mode_high'})&providers
    originals={n:function(raw,n) for n in names}
    # The three existing private control helpers have no mutable data. Extract
    # them as local bodies here, reusing all original shared records.
    local={'camera_set_default_mode','camera_mode_change_step','camera_override_mode_high'}
    bodies={n:v if n in local else v.removeprefix(b'static ') for n,v in originals.items()}
    old=b'(Sint16)screen.y';assert bodies['camera_draw_tint'].count(old)==1
    bodies['camera_draw_tint']=bodies['camera_draw_tint'].replace(old,b'(Sint16)jp_sdk_motion_to_int(screen.y)')
    assert bodies['camera_draw_tint'].count(b'(Float)y')==2
    bodies['camera_draw_tint']=bodies['camera_draw_tint'].replace(b'(Float)y',b'(Float)(int)y')
    # SDK n counts separate lines in DRAW_NORMAL mode. The original tint
    # supplies two points/colors, so requesting two lines reads off the arrays.
    old=b'njDrawLine2D(&polygon, 2, -2.0F, NJD_TRANSPARENT);';assert bodies['camera_draw_tint'].count(old)==1
    bodies['camera_draw_tint']=bodies['camera_draw_tint'].replace(old,b'njDrawLine2D(&polygon, 1, -2.0F, NJD_TRANSPARENT);')
    macros=raw[raw.index(b'#define PERSPECTIVE '):raw.index(b'struct camera_place camera_place;')]
    macros+=raw[raw.index(b'#define SAVE_SLOT'):raw.index(b'/* run the mode of the act\'s first collision')]
    macros+=raw[raw.index(b'#define PLAYER_INSIDE'):raw.index(b'/* at CAMERA_LEVEL_AREA')]
    declarations=[]
    for pattern in (rb'^static Bool camera_collisions_on = [^;]+;',rb'^static NJS_PLANE collision_plane = [^;]+;',rb'^static NJS_COLOR tint_colors\[4\] = \{.*?^\};'):
        if reused and b'collision_plane' in pattern:continue
        found=re.findall(pattern,raw,re.M|re.S if b'.*?' in pattern else re.M);assert len(found)==1;declarations+=found
    input_proof=json.loads((r/'outputs/sonic-adventure/jp_port_tools/jp_camera_external_inputs.json').read_bytes())
    assert sha(binary)==input_proof['original_binary_sha256']
    symbols=u/'config/1st_read/symbols.txt';assert sha(symbols)==input_proof['files_sha256']['config/1st_read/symbols.txt']
    tint_address=re.findall(r'^(0x[0-9a-f]+)\s+tint_colors$',symbols.read_text(),re.M);assert len(tint_address)==1
    tint_address=int(tint_address[0],16);tint=binary.read_bytes()[tint_address-0x8c010000:tint_address-0x8c010000+16];assert len(tint)==16
    declarations[-1]=declarations[-1].replace(b'#include "camera/camera/tint_colors.inc"',b'\n'.join(('{.color=0x%08xu},'%v).encode() for v in struct.unpack('<4I',tint)))
    prefix=raw[:raw.index(b'/* the field of view')].replace(b'#include "main.h"',b'\n'.join(re.findall(rb'^#define SCREEN_(?:WIDTH|HEIGHT) [^\r\n]+',main_header,re.M)))+b'''\n#include "jp_native_sprite_numeric.h"
float jp_sdk_motion_from_int(int32_t);
int32_t jp_sdk_motion_to_int(float);
void camera_start_at_player(void);
void camera_run_mode(struct task_work *);
void camera_settle_adjust(struct task_work *,struct task_work *);
void camera_note_player_still(void);
void camera_measure_move(void);
void jp_camera_apply_view(struct task_work *);
#define camera_apply_view jp_camera_apply_view
static struct camera_control *const camera_control=&camera_control_record;
static struct camera_adjust_work *const camera_adjust=&camera_adjust_record;
static struct task_work *const camera_last=&camera_last_record;
'''
    prototypes=b'\n'.join(v[:v.index(b'{')].rstrip()+b';' for v in bodies.values())
    for n in sorted(reused):
        body=function(raw,n).removeprefix(b'static ');prototypes+=b'\n'+body[:body.index(b'{')].rstrip()+b';'
    d.mkdir();commands=[];sdk=b['commands'][0]['command'];sdk=sdk[:sdk.index('-E') if '-E' in sdk else sdk.index('-c')]
    def run(cmd,label):
        p=subprocess.run(cmd,capture_output=True);(d/(label+'.stderr')).write_bytes(p.stderr)
        commands.append(dict(command=cmd,exit_code=p.returncode,diagnostic_bytes=len(p.stderr)))
        assert not p.returncode and not p.stderr,(label,p.stderr.decode(errors='replace')[-6000:]);return p.stdout
    src=d/'external_camera_task.c';src.write_bytes(prefix+macros+b'\n'+b'\n'.join(declarations)+b'\n'+prototypes+b'\n'+b'\n'.join(bodies.values()))
    flat=d/'flat.c';flat.write_bytes(run(sdk+['-E','-P',str(src)],'preprocess'))
    def ast(p,label):return json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(p)],label))
    adapted,arithmetic=rewrite(flat.read_bytes(),ast(flat,'ast'),names);rz=d/'rz.c';rz.write_bytes(adapted)
    adapted,casts=convert_casts(adapted,ast(rz,'cast_ast'),names);cast=d/'casts.c';cast.write_bytes(adapted)
    # The remaining implicit double conversions are NJM_DEG_ANG(70), a
    # compile-time integer perspective constant, not runtime arithmetic.
    # The LLVM audit below rejects any surviving runtime FP operation/cast.
    implicit=dict(constant_double_degree_macro_folded=True);final=d/'native.c';final.write_bytes(adapted)
    obj=d/'camera_task.obj';run(sdk+['-c',str(final),'-o',str(obj)],'compile');ir=d/'native.ll';run(sdk+['-S','-emit-llvm',str(final),'-o',str(ir)],'llvm')
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
    syms=coff_symbols(obj);defined={s['name'] for s in syms if s['section']>0 and not s['name'].startswith('__')};assert not defined&providers
    bundle=d/'runtime-bundle';bundle.mkdir()
    for p in Path(b['frames_DLL']).parent.glob('*.dll'):
        if p.name!='jp_native_frames.dll':shutil.copy2(p,bundle/p.name)
    link.insert(link.index('-o'),str(obj));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in sorted(defined):link+=['-Xlinker','/export:'+n]
    # Test observations use the existing world owner. Export its counters
    # in this private research DLL; never create duplicate world state.
    observations=['world_count']
    assert set(observations)<=providers
    for n in observations:link+=['-Xlinker','/export:'+n+',DATA']
    rsp=d/'runtime-link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]))
    p=subprocess.run([link[0],'@'+str(rsp)],capture_output=True);(d/'link.stderr').write_bytes(p.stderr)
    commands.append(dict(command=[link[0],'@'+str(rsp)],exit_code=p.returncode,diagnostic_bytes=len(p.stderr)))
    diagnostic=p.stderr.decode(errors='replace')
    missing=sorted(set(re.findall(r'undefined symbol: ([^\r\n]+)',diagnostic)))
    errors=[line for line in diagnostic.splitlines() if 'error:' in line]
    unexpected=[line for line in errors if not line.startswith(('lld-link: error: undefined symbol: ','clang: error: linker command failed with exit code '))]
    assert not unexpected and (not p.returncode or missing),diagnostic
    if missing:assert not (bundle/'jp_native_frames.dll').exists(),'Unlinked task must not leave a stale Frame DLL'
    for object_path,h in kept.items():assert sha(object_path)==h
    report=dict(status='ORIGINAL_CAMERA_TASK_LINK_PENDING' if missing else 'ORIGINAL_CAMERA_TASK_LINKED_RUNTIME_PENDING',
        functions=all_names,compiled_functions=names,reused_functions=sorted(reused),missing=missing,upstream_commit=PIN,baseline=str(base),baseline_receipt_sha256=sha(base/'verification.json'),
        authored_builder_sha256=sha(__file__),original_source_sha256={path:sha(raw),'src/main.h':sha(main_header)},original_bodies_sha256={n:sha(v) for n,v in originals.items()},
        original_binary_sha256=sha(binary),tint_colors_address=hex(tint_address),tint_colors_sha256=sha(tint),
        generated_source_sha256={p.name:sha(p) for p in (src,flat,rz,cast,final,ir)},object_sha256=sha(obj),kept_objects_sha256=kept,
        arithmetic_rewrite=arithmetic,cast_rewrite=casts,implicit_conversion_rewrite=implicit,commands=commands,
        observation_data_exports=observations,runtime_verified=False,private_only=True,playable=False,overall_completion_percent=10)
    report['native_tint_line_count_repair']=dict(original_lines=2,native_lines=1,available_points=2,original_source_unchanged=True)
    if not missing:report.update(frames_DLL=str(bundle/'jp_native_frames.dll'),frames_DLL_sha256=sha(bundle/'jp_native_frames.dll'))
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(dict(status=report['status'],missing=missing)))

if __name__=='__main__':main()
