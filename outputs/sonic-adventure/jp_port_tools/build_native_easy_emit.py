"""Adapt original Easy packet writers to bounded native memory, retaining RZ math."""
import argparse,copy,hashlib,json,re,shutil,subprocess
from pathlib import Path
from native_movie_plan import PIN
from rewrite_sprite_float_operations import rewrite
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
FUNCTIONS=['draw_solid_strips','draw_solid_triangles','draw_solid_quads','draw_tex_strips',
    'draw_tex_triangles','draw_tex_quads','clip_solid_triangle','njDrawNearClipTexture',
    'draw_solid_strips_near','draw_solid_triangles_near','draw_solid_quads_near',
    'draw_tex_strips_near','draw_tex_triangles_near','draw_tex_quads_near']
def derive(raw):
    prefix=raw[:raw.index(b'/* 20 bytes of bss')]
    prefix=re.sub(rb'^#define (?:QACR0|QACR1|SQ_AREA\(address\)|SQ_ADDRESS|SQ_BASE) [^\n]*\n',b'',prefix,flags=re.M)
    body=raw[raw.index(b'/* PUT_SOLID and PUT_TEX'):raw.index(b'/* draw model as njEasyDrawModel')]
    edits=[(b'register Uint32 address;',b'register uintptr_t address;'),
           (b'(Uint32)packet_cursor',b'(uintptr_t)packet_cursor'),
           (b'queue = (Float *)strips;',b'queue = (Float *)(uintptr_t)(Uint32)strips;'),
           (b'x = x;',b'(void)x;')]
    counts={}
    for before,after in edits:
        count=body.count(before);assert count>0,before
        counts[before.decode()]=count;body=body.replace(before,after)
    return (b'#include <stdint.h>\n#include "jp_native_sprite_numeric.h"\n'+prefix+
        b'static struct vertex_packet *packet_cursor;\nstatic struct calc_work calc;\n'+body),counts
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':sdk/ninja/njModelE.c']);assert raw==(u/'sdk/ninja/njModelE.c').read_bytes()
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    adapted,edits=derive(raw);source=d/'external_easy_emit.c';source.write_bytes(adapted+b'\n#include "jp_native_easy_emit_impl.h"\n')
    template=b['event_queues_build']['compile_commands'][0];sdk=template[:template.index('-c')]
    # Keep the established native type flags, but remove the output from the template.
    commands=[]
    def run(cmd,name):
        result=subprocess.run(cmd,capture_output=True);(d/(name+'.stderr')).write_bytes(result.stderr);(d/(name+'.stdout')).write_bytes(result.stdout)
        assert result.returncode==0,result.stderr.decode(errors='replace');commands.append(cmd);return result.stdout
    flat=d/'easy_flat.c';flat.write_bytes(run(sdk+['-E','-P',str(source)],'preprocess'))
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(flat)],'ast'))
    rewritten,stats=rewrite(flat.read_bytes(),tree,FUNCTIONS)
    native=d/'easy_rz.c';native.write_bytes(rewritten)
    obj=d/'easy_emit.obj';run(sdk+['-c',str(native),'-o',str(obj)],'compile')
    ir=d/'easy_rz.ll';run(sdk+['-S','-emit-llvm',str(native),'-o',str(ir)],'llvm')
    ir_text=ir.read_text()
    # Clang recognizes the authored finite-value bit test and emits comparisons
    # against infinity. Audit numerical producers separately from validation.
    producers='\n'.join(text for name,text in re.findall(r'^define [^@]*@([^ (]+)\([^\n]*\n(.*?)^}',ir_text,re.M|re.S) if name!='jp_easy_emit_mesh')
    assert not re.search(r'\b(?:fadd|fsub|fmul|fdiv|fcmp)\b',producers)
    link=b['collision_records_build']['command'][:];link.insert(link.index('-o'),str(obj));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for name in ('jp_easy_emit_mesh','_nj_vertex_buf_','_nj_calc_polygon_','_nj_draw_polygon_'):
        if not any('/export:'+name==x or x.endswith('/export:'+name) for x in link):link+=['-Xlinker','/export:'+name]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]))
    run([link[0],'@'+str(rsp)],'link')
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    authored=[r/'outputs/sonic-adventure/native'/n for n in ('jp_native_easy_emit.h','jp_native_easy_emit_impl.h')]
    out['easy_emit_build']=dict(command=link,commands=commands,upstream_commit=PIN,original_source_sha256=hashlib.sha256(raw).hexdigest(),functions=FUNCTIONS,pointer_adaptations=edits,float_rewrite=stats,generated_sha256={p.name:sha(p) for p in (source,flat,native,obj,ir)},authored_source_sha256={str(p.relative_to(r)):sha(p) for p in authored},runtime_verified=False,private_only=True)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original Easy packet writers linked with bounded native cursors and software RZ arithmetic.')
if __name__=='__main__':main()
