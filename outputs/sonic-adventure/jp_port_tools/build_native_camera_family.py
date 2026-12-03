"""Compile original camera families and inventory real remaining providers.

This is a private, unlinked integration checkpoint, not gameplay qualification.
Retail camera data is reproduced locally by export_native_camera_inputs.py.
"""
import argparse,hashlib,json,re,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols
from build_native_sdk_motion import convert_casts
from rewrite_sprite_float_operations import rewrite,span
from native_movie_plan import PIN


def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def nested_integer_floats(raw,tree,names):
    """Preserve conversions nested inside degree macros and integer casts."""
    spans={}
    def visit(node):
        kind=node.get('castKind')
        if node.get('kind')=='ImplicitCastExpr' and kind in ('IntegralToFloating','FloatingToIntegral'):
            child=node['inner'][0]
            floating=node if kind=='IntegralToFloating' else child
            integer=child if kind=='IntegralToFloating' else node
            t=floating['type'];assert t.get('desugaredQualType',t['qualType'])=='float'
            t=integer['type'];t=t.get('desugaredQualType',t['qualType'])
            assert t in ('int','long','short','unsigned short','signed char','unsigned char'),t
            if kind=='FloatingToIntegral':assert t in ('int','long'),t
            s=span(node);assert s and span(child)==s
            assert s not in spans or spans[s]==kind;spans[s]=kind
        for child in node.get('inner',[]):visit(child)
    for n in tree['inner']:
        if n.get('kind')=='FunctionDecl' and n.get('name') in names:
            for c in n.get('inner',[]):
                if c.get('kind')=='CompoundStmt':visit(c)
    rows=sorted(spans,key=lambda s:(s[0],-s[1]))
    for i,s in enumerate(rows):
        for t in rows[i+1:]:
            if t[0]>=s[1]:break
            assert t[1]<=s[1],('crossing conversion spans',s,t)
    def render(lo,hi,exclude=None):
        out=[];at=lo
        for s in rows:
            if s==exclude or s[0]<at or s[1]>hi:continue
            helper=b'jp_sdk_motion_from_int' if spans[s]=='IntegralToFloating' else b'jp_sdk_motion_to_int'
            out.extend([raw[at:s[0]],helper+b'('+render(*s,exclude=s)+b')']);at=s[1]
        out.append(raw[at:hi]);return b''.join(out)
    return render(0,len(raw)),{kind:sum(v==kind for v in spans.values()) for kind in ('IntegralToFloating','FloatingToIntegral')}


def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','inputs','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,bdir,inputs,d=(getattr(a,n).resolve() for n in ('workspace','baseline','inputs','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((bdir/'build_verification.json').read_bytes())
    assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    recipe=next(b[k] for k in ('stage_camera_loader_build','camera_pushout_build','camera_paths_build','polygon_sweep_build','sdk_inner_product_build','camera_placement_build','camera_support_build','act_lighting_build') if k in b)
    link=recipe['command'];kept={p:sha(p) for p in link if p.endswith('.obj')}
    existing={}
    for p in kept:
        for s in coff_symbols(Path(p)):
            if s['section']>0:existing.setdefault(s['name'],[]).append(p)
    proof=json.loads((inputs/'verification.json').read_bytes());assert proof['upstream_commit']==PIN
    for n,v in proof['files'].items():
        if n.startswith('include/'):assert sha(inputs/n)==v['sha256']
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review'
    originals={}
    for n in ('modes','mode_table','advertise','pathcam','layouts'):
        p='src/camera/'+n+'.c';raw=(u/p).read_bytes()
        assert raw==subprocess.check_output(['git','-C',str(u),'show',PIN+':'+p])
        assert hashlib.sha256(raw).hexdigest()==proof['files'][p]['sha256']
        originals[n]=raw
    d.mkdir();commands=[];units={};objects=[]
    sdk=b['event_queues_build']['compile_commands'][0];sdk=sdk[:sdk.index('-c')]
    sdk+=['-I'+str(inputs/'include'),'-Wno-missing-braces','-Wno-unused-variable','-Wno-unused-but-set-variable',
          '-Wno-unused-label','-Wno-self-assign']
    def run(cmd,label):
        x=subprocess.run(cmd,capture_output=True);(d/(label+'.log')).write_bytes(x.stderr)
        commands.append(dict(command=cmd,exit_code=x.returncode,diagnostic_bytes=len(x.stderr)))
        assert not x.returncode and not x.stderr,(label,x.stderr.decode(errors='replace')[-9000:])
        return x.stdout
    for tag in ('modes','mode_table','advertise','pathcam'):
        raw=originals[tag];changes=[]
        if tag=='modes':
            old=function(raw,'camera_step_event');assert raw.count(old)==1
            assert len(existing['camera_step_event'])==1
            raw=raw.replace(old,b'');changes.append(dict(reuse_existing_function='camera_step_event',original_sha256=hashlib.sha256(old).hexdigest()))
            anchor=b'#include "system/vector.h"\n';assert raw.count(anchor)==1
            degree=re.search(rb'^#define NJM_DEG_ANG\(n\) [^\r\n]+',(u/'sdk/include/ninja.h').read_bytes(),re.M).group()
            assert degree.count(b'.0')==2;degree=degree.replace(b'.0',b'.0F')
            radians=re.search(rb'^#define ANGLE_PER_RADIAN (0x[^\r\n]+)',(u/'src/system/util.h').read_bytes(),re.M).group(1)
            raw=raw.replace(anchor,anchor+b'''#define GCC 1
#include "jp_native_sprite_numeric.h"
float jp_sdk_motion_from_int(int32_t);
int32_t jp_sdk_motion_to_int(float);
#undef ANGLE_PER_RADIAN
'''+b'#define ANGLE_PER_RADIAN '+radians+b'F\n'+b'''
#undef NJM_DEG_ANG
'''+degree+b'\n')
            changes+=['Enable the three pinned GCC repair branches after SDK/game declarations; reuse existing original angle providers.',
                      'Use binary32 degree-macro literals for the original single-only ABI.']
        source=d/('external_camera_'+tag+'.c');source.write_bytes(raw)
        flat=d/(tag+'_flat.c');flat.write_bytes(run(sdk+['-E','-P',str(source)],tag+'_preprocess'))
        tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(flat)],tag+'_ast'))
        names=[n['name'] for n in tree['inner'] if n.get('kind')=='FunctionDecl' and any(c.get('kind')=='CompoundStmt' for c in n.get('inner',[]))]
        assert len(names)==len(set(names))
        adapted=flat.read_bytes();arithmetic=casts={};implicit=0
        if names:
            adapted,arithmetic=rewrite(adapted,tree,names)
            rz=d/(tag+'_rz.c');rz.write_bytes(adapted)
            tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(rz)],tag+'_cast_ast'))
            adapted,casts=convert_casts(adapted,tree,names)
            cast=d/(tag+'_casts.c');cast.write_bytes(adapted)
            tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(cast)],tag+'_implicit_ast'))
            adapted,implicit=nested_integer_floats(adapted,tree,names)
        final=d/(tag+'_native.c');final.write_bytes(adapted)
        obj=d/('camera_'+tag+'.obj');run(sdk+['-c',str(final),'-o',str(obj)],tag+'_compile');objects.append(obj)
        ir=d/(tag+'.ll');run(sdk+['-S','-emit-llvm',str(final),'-o',str(ir)],tag+'_llvm')
        residual=re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
        assert not residual,(tag,residual)
        # LLVM's linkonce __real@/__xmm@ constant pools may coalesce with
        # identical pools in existing objects; they are not state owners.
        syms=coff_symbols(obj);constants=sorted(s['name'] for s in syms if s['section']>0 and s['name'].startswith(('__real@','__xmm@')))
        defined=sorted(s['name'] for s in syms if s['section']>0 and s['name'] not in constants)
        undefined=sorted(s['name'] for s in syms if s['section']==0)
        units[tag]=dict(functions=names,defined=defined,undefined=undefined,compiler_constant_pools=constants,arithmetic_rewrite=arithmetic,
            cast_rewrite=casts,implicit_conversions=implicit,adaptations=changes,object=str(obj),object_sha256=sha(obj),
            original_source_sha256=hashlib.sha256(originals[tag]).hexdigest(),
            source_sha256={p.name:sha(p) for p in (source,flat,final)},LLVM_sha256=sha(ir),residual_FP_operators=0)
    new={n:[] for unit in units.values() for n in unit['defined']}
    for tag,unit in units.items():
        for n in unit['defined']:new[n].append(tag)
    duplicate={n:v for n,v in new.items() if len(v)>1 or n in existing};assert not duplicate,duplicate
    missing=sorted({n for unit in units.values() for n in unit['undefined']}-set(new)-set(existing))
    # These are Dreamcast fixed addresses, NOT native pointers. Leave the
    # original layout table uncompiled until the stage-loader owns typed areas.
    layouts=(inputs/'include/camera/layouts/camera_layouts.inc').read_text()
    addresses=sorted(set(re.findall(r'0x[0-9a-fA-F]+',layouts)))
    assert addresses and all(0xcb50000<=int(v,16)<=0xcb78000 for v in addresses)
    for p,h in kept.items():assert sha(p)==h
    result=dict(status='COMPILE_VERIFIED_NOT_LINKED',private_only=True,upstream_commit=PIN,
        baseline=str(bdir),baseline_metadata_sha256=sha(bdir/'build_verification.json'),
        baseline_DLL_sha256=sha(b['frames_DLL']),input_manifest_sha256=sha(inputs/'verification.json'),
        builder_sha256=sha(__file__),commands=commands,units=units,kept_objects_sha256=kept,
        duplicate_providers=duplicate,unresolved_from_existing_Frame_objects=missing,
        deferred_layout_table=dict(original_source_sha256=hashlib.sha256(originals['layouts']).hexdigest(),
            fixed_Dreamcast_addresses=addresses,native_stage_loader_mapping_required=True),
        runtime_verified=False,original_instruction_comparisons=0,
        limitations=['No linked camera task or playable stage.',
            'Pending imports include actual game/SDK providers; no placeholders are supplied.',
            'Float arithmetic routes through existing RZ services; decimal pool values and whole-mode behavior still require original comparisons.'])
    (d/'verification.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(functions=sum(len(v['functions']) for v in units.values()),missing=missing,status=result['status'])))


if __name__=='__main__':main()
