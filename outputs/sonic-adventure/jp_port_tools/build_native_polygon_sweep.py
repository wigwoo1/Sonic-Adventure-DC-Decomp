"""Adapt the original polygon collect/sweep family with one real state owner.

Linking is an integration checkpoint. Full numeric/runtime qualification is a
separate gate; generated upstream code/data and combined DLL remain private.
"""
import argparse,copy,hashlib,json,re,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols
from build_native_sdk_motion import convert_casts
from build_native_camera_family import nested_integer_floats
from rewrite_sprite_float_operations import rewrite,span
from native_movie_plan import PIN

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','inputs','sweep','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    link=b['sdk_inner_product_build']['command'][:];kept={p:sha(p) for p in link if p.endswith('.obj')}
    providers={s['name'] for p in kept for s in coff_symbols(Path(p)) if s['section']>0}
    assert {'collision_mesh_list','world_count','world_objects','polygon_find_heights'}<=providers
    names=['triangle_normal','polygon_collect_near','polygon_sweep','polygon_cast_ray'];assert not set(names)&providers
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';raw=(u/'src/collision/polygon.c').read_bytes()
    assert raw==subprocess.check_output(['git','-C',str(u),'show',PIN+':src/collision/polygon.c'])
    proof=json.loads((a.inputs/'verification.json').read_bytes());assert hashlib.sha256(raw).hexdigest()==proof['source_sha256']
    for n,h in proof['files_sha256'].items():assert sha(a.inputs/n)==h
    prefix=raw[:raw.index(b'/* as polygon_normal does */')]
    # Select GCC's body repairs after all SDK/game headers have their native ABI.
    anchor=b'#include "system/vector.h"\n';assert prefix.count(anchor)==1
    prefix=prefix.replace(anchor,anchor+b'''#define GCC 1
#include "jp_native_sprite_numeric.h"
float jp_sdk_motion_from_int(int32_t);
int32_t jp_sdk_motion_to_int(float);
float jp_camera_atan2(float,float);
#define atan2f jp_camera_atan2
''')
    radians=re.search(rb'^#define ANGLE_PER_RADIAN (0x[^\r\n]+)',(u/'src/system/util.h').read_bytes(),re.M).group(1)
    prefix+=b'#undef ANGLE_PER_RADIAN\n#define ANGLE_PER_RADIAN '+radians+b'F\n'
    bodies={n:function(raw,n) for n in names}
    original_body_hashes={n:hashlib.sha256(v).hexdigest() for n,v in bodies.items()}
    sweep_body=bodies['polygon_sweep'];start=sweep_body.index(b'if (++touch_polygon_count == POLYGON_CONTACTS)')
    stop=sweep_body.index(b'\n                break;',start)
    bodies['polygon_sweep']=sweep_body[:stop]+b'\n                njPopMatrix(1); /* native repair: capped contact still owns this push */'+sweep_body[stop:]
    triangle_source=u/'sdk/ninja/njDrawTriangle3D.c';triangle_raw=triangle_source.read_bytes()
    assert triangle_raw==subprocess.check_output(['git','-C',str(u),'show',PIN+':sdk/ninja/njDrawTriangle3D.c'])
    triangle=function(triangle_raw,'njDrawTriangle3D');original_triangle_sha256=hashlib.sha256(triangle).hexdigest()
    at=triangle.index(b'{')+1
    triangle=triangle[:at]+b'''
    if (!p || !p->p || !p->col || ((attr & NJD_USE_TEXTURE) && !p->tex) || n < 1 || n > INT32_MAX/16) return;
    if (jp_queue_reserve((attr & NJD_TRANSPARENT)?JP_QUEUE_TRANSLUCENT:JP_QUEUE_OPAQUE,1u+(uint32_t)n*((attr & NJD_FILL)?4u:16u))) return;
'''+triangle[at:]
    triangle=triangle.replace(b'    njGetkmPointer();',b'    njGetkmPointer();\n    if (jp_queue_status()) return;')
    prefix+=b'#include "jp_native_queue_intensity.h"\n#define CLIPPED_CORNERS 4\n'
    names.append('njDrawTriangle3D');bodies['njDrawTriangle3D']=triangle
    original_body_hashes['njDrawTriangle3D']=original_triangle_sha256
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle);commands=[]
    sdk=b['event_queues_build']['compile_commands'][0];sdk=sdk[:sdk.index('-c')]
    sdk+=['-I'+str(a.inputs.resolve()/'include'),'-Wno-unused-variable','-Wno-unused-but-set-variable','-Wno-unused-function','-Wno-missing-braces','-Wno-unused-label']
    def run(cmd,label):
        x=subprocess.run(cmd,capture_output=True);(d/(label+'.log')).write_bytes(x.stderr);commands.append(cmd)
        assert not x.returncode and not x.stderr,(label,x.stderr.decode(errors='replace')[-6000:]);return x.stdout
    src=d/'external_polygon_sweep.c';src.write_bytes(prefix+b'\n'.join(bodies.values()))
    flat=d/'polygon_flat.c';flat.write_bytes(run(sdk+['-E','-P',str(src)],'preprocess'))
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(flat)],'ast'))
    needed={'near_polygon_count','near_polygons','polygon_contacts','touch_matrix','touch_points','touch_polygon_count','touch_polygons','touch_triangle','touch_colors'}
    # Discard unused original pool/editor state; do not allocate a second mesh
    # pool or replace the existing native collision_mesh_list/height owner.
    adapted=flat.read_bytes();removed=[]
    for n in reversed(tree['inner']):
        if n.get('kind')=='VarDecl' and n.get('storageClass')=='static' and n['name'] not in needed:
            s=span(n);assert s;end=s[1]
            while adapted[end:end+1] in (b' ',b'\n',b'\r',b'\t'):end+=1
            if adapted[end:end+1]!=b';':
                attribute=b'__attribute__((aligned(32)))';assert adapted[end:end+len(attribute)]==attribute
                end+=len(attribute)
            assert adapted[end:end+1]==b';';adapted=adapted[:s[0]]+adapted[end+1:];removed.append(n['name'])
    selected=d/'polygon_selected.c';selected.write_bytes(adapted)
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(selected)],'selected_ast'))
    adapted,arithmetic=rewrite(adapted,tree,names);rz=d/'polygon_rz.c';rz.write_bytes(adapted)
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(rz)],'cast_ast'))
    adapted,casts=convert_casts(adapted,tree,names);cast=d/'polygon_casts.c';cast.write_bytes(adapted)
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(cast)],'implicit_ast'))
    adapted,implicit=nested_integer_floats(adapted,tree,names)
    final=d/'polygon_native.c';final.write_bytes(adapted);obj=d/'polygon_sweep.obj'
    run(sdk+['-c',str(final),'-o',str(obj)],'compile');ir=d/'polygon.ll'
    run(sdk+['-S','-emit-llvm',str(final),'-o',str(ir)],'llvm')
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
    new={s['name'] for s in coff_symbols(obj) if s['section']>0 and not s['name'].startswith(('__real@','__xmm@'))};assert not new&providers,new&providers
    sw=json.loads((a.sweep/'verification.json').read_bytes());sweep_obj=a.sweep/'world_sweep.obj';assert sha(sweep_obj)==sw['object_sha256'] and sw['baseline_metadata_sha256']==sha(base/'build_verification.json')
    for p in (obj,sweep_obj):link.insert(link.index('-o'),str(p.resolve()))
    fixture=r/'outputs/sonic-adventure/native/test_native_polygon_sweep.c';fixture_obj=d/'test_polygon_sweep.obj'
    run(sdk+['-c',str(fixture),'-o',str(fixture_obj)],'fixture');link.insert(link.index('-o'),str(fixture_obj))
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in ['polygon_collect_near','polygon_sweep','polygon_cast_ray','world_sweep_ball','world_sweep_all_hit','world_sweep_ball_hit','camera_sweep_hits']:link+=['-Xlinker','/export:'+n]
    link+=['-Xlinker','/export:njDrawTriangle3D']
    link+=['-Xlinker','/export:polygon_contacts,DATA'];rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]));run([link[0],'@'+str(rsp)],'link')
    for p,h in kept.items():assert sha(p)==h
    out=copy.deepcopy(b)
    authored=[Path(__file__).resolve(),fixture,r/'outputs/sonic-adventure/jp_port_tools/verify_native_polygon_sweep.py']
    out['authored_source_sha256'].update({p.relative_to(r).as_posix():sha(p) for p in authored})
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['polygon_sweep_build']=dict(command=link,commands=commands,upstream_commit=PIN,private_only=True,runtime_verified=False,
        original_source_sha256=hashlib.sha256(raw).hexdigest(),original_bodies_sha256=original_body_hashes,
        adapted_bodies_sha256={n:hashlib.sha256(v).hexdigest() for n,v in bodies.items()},contact_limit_matrix_pop_repaired=True,
        baseline_metadata_sha256=sha(base/'build_verification.json'),kept_objects_sha256=kept,new_objects_sha256={str(p.resolve()):sha(p) for p in (obj,sweep_obj,fixture_obj)},
        original_triangle_source_sha256=sha(triangle_source),original_triangle_body_sha256=original_triangle_sha256,bounded_triangle_queue_reservation=True,
        arithmetic_rewrite=arithmetic,casts=casts,implicit_casts=implicit,removed_unused_static_state=removed,LLVM_sha256=sha(ir),
        generated_source_sha256={p.name:sha(p) for p in (src,flat,selected,rz,cast,final)},authored_builder_sha256=sha(__file__),
        full_numeric_order_and_collision_behavior_verified=False)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original polygon and world-sweep families linked; runtime/numeric qualification pending.')

if __name__=='__main__':main()
