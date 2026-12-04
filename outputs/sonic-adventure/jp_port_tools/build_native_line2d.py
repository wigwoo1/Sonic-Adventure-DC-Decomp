"""Adapt the complete original 2D line producer to the existing native queue."""
import argparse,hashlib,json,re,shutil,struct,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols
from rewrite_sprite_float_operations import rewrite
from build_native_camera_family import nested_integer_floats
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
    assert 'njDrawLine2D' not in providers and {'jp_queue_reserve','jp_queue_status','jp_primitive_sqrt','jp_sdk_motion_from_int','_builtin_prefetch'}<=providers
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';path='sdk/ninja/njDrawLine2D.c'
    raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+path]);assert raw==(u/path).read_bytes()
    names=['start_plain','start_textured','send_plain','send_textured','lines_plain','lines_textured','strip_plain','strip_textured','fan_plain','fan_textured','njDrawLine2D']
    original={n:sha(function(raw,n)) for n in names}
    pin=json.loads((r/'outputs/sonic-adventure/jp_port_tools/jp_camera_external_inputs.json').read_bytes());assert sha(binary)==pin['original_binary_sha256']
    image=binary.read_bytes();assert struct.unpack_from('<I',image,0x8c616dc8-0x8c010000)[0]==0x3f066666
    raw=raw.replace(b'#define LINE_HALF_WIDTH 0.525F',b'#define LINE_HALF_WIDTH 0x1.0cccccp-1F')
    assert raw.count(b'    struct line_vertex spare;')==2;raw=raw.replace(b'    struct line_vertex spare;',b'')
    raw=b'#include <string.h>\n#undef NULL\n'+raw
    anchor=b'#include <sg_xpt.h>';assert raw.count(anchor)==1
    raw=raw.replace(anchor,anchor+b'''\n#include "jp_native_queue_intensity.h"
#include "jp_native_sprite_numeric.h"
float jp_primitive_sqrt(float);
float jp_sdk_motion_from_int(int32_t);
''')
    raw=raw.replace(b'_builtin_sqrtf(',b'jp_primitive_sqrt(')
    body=function(raw,'njDrawLine2D');at=body.index(b'{')+1
    guard=b'''
    unsigned mode=(attr & NJD_DRAW_MASK);
    uint32_t segments;
    if(!p || !p->p || !p->col || ((attr & NJD_USE_TEXTURE) && !p->tex) ||
       mode>2 || n<(mode?2:1) || n>INT32_MAX/8)return;
    segments=mode?(uint32_t)n-1u:(uint32_t)n;
    if(jp_queue_reserve((attr & NJD_TRANSPARENT)?JP_QUEUE_TRANSLUCENT:JP_QUEUE_OPAQUE,1u+4u*segments))return;
'''
    adapted=body[:at]+guard+body[at:]
    assert adapted.count(b'    njGetkmPointer();')==1;adapted=adapted.replace(b'    njGetkmPointer();',b'    njGetkmPointer();\n    if(jp_queue_status())return;')
    old=b'    line_start[textured](pri, (attr & NJD_TRANSPARENT) > 0);';assert adapted.count(old)==1
    adapted=adapted.replace(old,old+b'\n    if(!line_out)return;\n    memset(line_out,0,(size_t)segments*128u);')
    assert raw.count(body)==1;raw=raw.replace(body,adapted)
    d.mkdir();sdk=b['commands'][0]['command'];sdk=sdk[:sdk.index('-E') if '-E' in sdk else sdk.index('-c')];commands=[]
    def run(cmd,label):
        p=subprocess.run(cmd,capture_output=True);(d/(label+'.stderr')).write_bytes(p.stderr);commands.append(dict(command=cmd,exit_code=p.returncode,diagnostic_bytes=len(p.stderr)))
        assert not p.returncode and not p.stderr,(label,p.stderr.decode(errors='replace')[-5000:]);return p.stdout
    src=d/'external_line2d.c';src.write_bytes(raw);flat=d/'flat.c';flat.write_bytes(run(sdk+['-E','-P',str(src)],'preprocess'))
    def ast(p,label):return json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(p)],label))
    adapted,stats=rewrite(flat.read_bytes(),ast(flat,'ast'),names);rz=d/'rz.c';rz.write_bytes(adapted)
    adapted,conversions=nested_integer_floats(adapted,ast(rz,'conversion_ast'),names);final=d/'native.c';final.write_bytes(adapted)
    obj=d/'line2d.obj';run(sdk+['-c',str(final),'-o',str(obj)],'compile');ir=d/'native.ll';run(sdk+['-S','-emit-llvm',str(final),'-o',str(ir)],'llvm')
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
    defined={s['name'] for s in coff_symbols(obj) if s['section']>0 and s['function']};assert defined=={'njDrawLine2D'} and not defined&providers
    bundle=d/'runtime-bundle';bundle.mkdir()
    for p in Path(b['frames_DLL']).parent.glob('*.dll'):
        if p.name!='jp_native_frames.dll':shutil.copy2(p,bundle/p.name)
    link.insert(link.index('-o'),str(obj));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll');link+=['-Xlinker','/export:njDrawLine2D']
    rsp=d/'runtime-link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]));run([link[0],'@'+str(rsp)],'link')
    for p,h in kept.items():assert sha(p)==h
    result=dict(status='ORIGINAL_LINE2D_LINKED_RUNTIME_PENDING',frames_DLL=str(bundle/'jp_native_frames.dll'),frames_DLL_sha256=sha(bundle/'jp_native_frames.dll'),
        baseline=str(base),baseline_receipt_sha256=sha(base/'verification.json'),upstream_commit=PIN,functions=names,authored_builder_sha256=sha(__file__),
        original_source_sha256={path:sha((u/path).read_bytes())},original_bodies_sha256=original,original_binary_sha256=sha(binary),original_half_width_pool_address='0x8c616dc8',original_half_width_pool_word='0x3f066666',
        arithmetic_rewrite=stats,integer_conversion_rewrite=conversions,object_sha256=sha(obj),kept_objects_sha256=kept,
        generated_source_sha256={p.name:sha(p) for p in (src,flat,rz,final,ir)},commands=commands,
        complete_queue_bound_reserved=True,undefined_vertex_words_zeroed=True,existing_queue_owner_reused=True,
        private_only=True,runtime_verified=False,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(result,indent=2)+'\n');print('Complete original line producer linked with bounded native queue writes.')

if __name__=='__main__':main()
