"""Recover screen projection/material providers required by the actual task."""
import argparse,hashlib,json,re,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols
from native_movie_plan import PIN
def sha(p):return hashlib.sha256(p if isinstance(p,bytes) else Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    link=[b['commands'][-1]['command'][0]]+[json.loads(v) for v in (base/'runtime-link.rsp').read_text().splitlines()]
    kept={p:sha(p) for p in link if p.endswith('.obj')};providers={s['name'] for p in kept for s in coff_symbols(Path(p)) if s['section']>0}
    assert not {'draw_set_material','njProjectScreen'}&providers
    assert {'njCalcPoint','_nj_screen_','_nj_scr_aspect_x_','_nj_scr_aspect_y_','njSetConstantMaterial'}<=providers
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';original={}
    for path in ('src/draw/draw.c','sdk/ninja/njProjectScreen.c'):
        raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+path]);assert raw==(u/path).read_bytes();original[path]=raw
    d.mkdir();sdk=b['commands'][0]['command'];sdk=sdk[:sdk.index('-E') if '-E' in sdk else sdk.index('-c')];commands=[]
    def run(cmd,label):
        p=subprocess.run(cmd,capture_output=True);(d/(label+'.stderr')).write_bytes(p.stderr);commands.append(dict(command=cmd,exit_code=p.returncode,diagnostic_bytes=len(p.stderr)))
        assert not p.returncode and not p.stderr,(label,p.stderr.decode(errors='replace'));return p.stdout
    body=function(original['src/draw/draw.c'],'draw_set_material');src=d/'external_material.c';src.write_bytes(b'#include <ninja.h>\n'+body)
    projection=r/'outputs/sonic-adventure/native/jp_native_project_screen.c';objects=[];sources={}
    for tag,path in (('material',src),('project_screen',projection)):
        obj=d/(tag+'.obj');run(sdk+['-c',str(path),'-o',str(obj)],tag+'_compile');objects.append(obj)
        ir=d/(tag+'.ll');run(sdk+['-S','-emit-llvm',str(path),'-o',str(ir)],tag+'_llvm')
        assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|fcmp|fptosi|sitofp)\b',ir.read_text())
        sources[tag]=dict(source_sha256=sha(path),object_sha256=sha(obj),LLVM_sha256=sha(ir))
    bundle=d/'runtime-bundle';bundle.mkdir()
    for p in Path(b['frames_DLL']).parent.glob('*.dll'):shutil.copy2(p,bundle/p.name)
    for obj in objects:link.insert(link.index('-o'),str(obj))
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in ('draw_set_material','njProjectScreen'):link+=['-Xlinker','/export:'+n]
    rsp=d/'runtime-link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]));run([link[0],'@'+str(rsp)],'link')
    for p,h in kept.items():assert sha(p)==h
    report=dict(status='CAMERA_SCREEN_MATERIAL_LINKED_RUNTIME_PENDING',frames_DLL=str(bundle/'jp_native_frames.dll'),frames_DLL_sha256=sha(bundle/'jp_native_frames.dll'),
        baseline=str(base),baseline_receipt_sha256=sha(base/'verification.json'),upstream_commit=PIN,authored_builder_sha256=sha(__file__),
        original_source_sha256={p:sha(v) for p,v in original.items()},original_material_body_sha256=sha(body),sources=sources,commands=commands,
        kept_objects_sha256=kept,private_only=True,runtime_verified=False,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print('Real SDK screen projection and original material helper linked.')

if __name__=='__main__':main()
