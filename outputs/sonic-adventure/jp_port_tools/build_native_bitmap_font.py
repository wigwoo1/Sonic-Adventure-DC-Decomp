"""Build original dialogue glyph rendering; keep generated font inputs private."""
import argparse,copy,hashlib,json,re,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from native_movie_plan import PIN

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','font-inputs','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,fonts,d=(getattr(a,n).resolve() for n in ('workspace','baseline','font_inputs','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review'
    raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':src/system/util.c']);assert raw==(u/'src/system/util.c').read_bytes()
    names=['bitmap_clear','font_glyph','font_width','bitmap_newline','bitmap_put_char','bitmap_print','bitmap_print_line','bitmap_print_centered','bitmap_print_block']
    bodies=[function(raw,n) for n in names]
    defines=re.findall(rb'^#define (?:GLYPH_\w+|WIDE_\w+|ASCII_GLYPHS) [^\r\n]+',raw,re.M)
    tables=re.findall(rb'static const (?:Uint32|Sint8) font_(?:ascii|wide|widths)\[.*?\n\};',raw,re.S);assert len(tables)==3
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    inc=d/'private-includes/system/util';inc.mkdir(parents=True);inputs={}
    for name in ('font_ascii.inc','font_wide.inc','font_widths.inc'):
        src=fonts/name;shutil.copyfile(src,inc/name);assert sha(src)==sha(inc/name)
        inputs[name]=dict(source=str(src),sha256=sha(src),bytes=src.stat().st_size)
    source=d/'external_bitmap_font.c'
    source.write_bytes(b'#include "system/bitmap.h"\n'+b'\n'.join(defines+tables)+b'\nstatic void bitmap_print_centered(struct bitmap*,const char*);\nstatic void bitmap_print_block(struct bitmap*,const char*);\n'+b'\n'.join(bodies))
    obj=d/'bitmap_font.obj';cmd=b['bitmap_fade_build']['compile_commands'][0][:]
    cmd[cmd.index('-c')+1]=str(source);cmd[cmd.index('-o')+1]=str(obj);cmd.insert(1,'-I'+str(d/'private-includes'))
    run=subprocess.run(cmd,capture_output=True);(d/'compile.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    link=b['bitmap_fade_build']['command'][:];link.insert(link.index('-o'),str(obj));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in ('bitmap_clear','bitmap_newline','bitmap_print'):link+=['-Xlinker','/export:'+n]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]))
    run=subprocess.run([link[0],'@'+str(rsp)],capture_output=True);(d/'link.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['bitmap_font_build']=dict(command=link,compile_command=cmd,generated_sha256=sha(source),font_inputs=inputs,original_bodies_sha256={n:hashlib.sha256(body).hexdigest() for n,body in zip(names,bodies)},private_only=True,runtime_verified=False)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original dialogue font renderer linked; font tables stay private.')
if __name__=='__main__':main()
