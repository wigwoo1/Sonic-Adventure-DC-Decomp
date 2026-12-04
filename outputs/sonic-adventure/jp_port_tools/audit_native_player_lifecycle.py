"""Compile original player lifecycle and inventory real unresolved providers."""
import argparse,hashlib,json,re,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols
from rewrite_sprite_float_operations import rewrite
from build_native_camera_family import nested_integer_floats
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
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';raw={}
    for path in ('src/player/player.c','src/player/target.c'):
        raw[path]=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+path]);assert raw[path]==(u/path).read_bytes()
    bodies={n:function(raw['src/player/player.c'],n) for n in ('player_clear_slots','player_init','player_free','player_clear_speed')}
    bodies.update({n:function(raw['src/player/target.c'],n) for n in ('player_targets_alloc','player_targets_free')})
    assert not set(bodies)&providers
    tables=re.findall(rb'^static struct character_constants character_constants\[CHARACTER_COUNT\] = \{.*?^\};',raw['src/player/player.c'],re.M|re.S);assert len(tables)==1
    prefix=b'''#include <ninja.h>
#include "player/player.h"
#include "player/target.h"
#include "player/effects.h"
#include "collision/polygon.h"
#include "event/event.h"
#include "progress/progress.h"
#include "system/task.h"
#include "system/util.h"
#include "jp_native_sprite_numeric.h"
float jp_sdk_motion_from_int(int32_t);
'''
    d.mkdir();commands=[];sdk=b['commands'][0]['command'];sdk=sdk[:sdk.index('-c')]
    def run(cmd,label):
        p=subprocess.run(cmd,capture_output=True);(d/(label+'.stderr')).write_bytes(p.stderr);commands.append(dict(command=cmd,exit_code=p.returncode,diagnostic_bytes=len(p.stderr)))
        assert not p.returncode and not p.stderr,(label,p.stderr.decode(errors='replace')[-5000:]);return p.stdout
    src=d/'external_player_lifecycle.c';src.write_bytes(prefix+tables[0]+b'\n'+b'\n'.join(bodies.values()))
    flat=d/'flat.c';flat.write_bytes(run(sdk+['-E','-P',str(src)],'preprocess'))
    def ast(p,label):return json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(p)],label))
    adapted,stats=rewrite(flat.read_bytes(),ast(flat,'ast'),list(bodies));rz=d/'rz.c';rz.write_bytes(adapted)
    adapted,casts=nested_integer_floats(adapted,ast(rz,'conversion_ast'),list(bodies));final=d/'native.c';final.write_bytes(adapted)
    obj=d/'player_lifecycle.obj';run(sdk+['-c',str(final),'-o',str(obj)],'compile')
    ir=d/'native.ll';run(sdk+['-S','-emit-llvm',str(final),'-o',str(ir)],'llvm')
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
    definitions={s['name'] for s in coff_symbols(obj) if s['section']>0 and not s['name'].startswith('__')};assert definitions==set(bodies) and not definitions&providers
    bundle=d/'runtime-bundle';bundle.mkdir()
    for p in Path(b['frames_DLL']).parent.glob('*.dll'):
        if p.name!='jp_native_frames.dll':shutil.copy2(p,bundle/p.name)
    link.insert(link.index('-o'),str(obj));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in bodies:link+=['-Xlinker','/export:'+n]
    rsp=d/'runtime-link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]))
    p=subprocess.run([link[0],'@'+str(rsp)],capture_output=True);(d/'link.stderr').write_bytes(p.stderr)
    commands.append(dict(command=[link[0],'@'+str(rsp)],exit_code=p.returncode,diagnostic_bytes=len(p.stderr)))
    errors=p.stderr.decode(errors='replace');missing=sorted(set(re.findall(r'undefined symbol: ([^\r\n]+)',errors)))
    unexpected=[v for v in errors.splitlines() if 'error:' in v and not v.startswith(('lld-link: error: undefined symbol: ','clang: error: linker command failed with exit code '))]
    assert not unexpected and (not p.returncode or missing),errors
    if missing:assert not (bundle/'jp_native_frames.dll').exists()
    for p,h in kept.items():assert sha(p)==h
    out=dict(status='ORIGINAL_PLAYER_LIFECYCLE_LINK_PENDING' if missing else 'ORIGINAL_PLAYER_LIFECYCLE_RUNTIME_PENDING',functions=list(bodies),missing=missing,
        baseline=str(base),baseline_receipt_sha256=sha(base/'verification.json'),upstream_commit=PIN,authored_builder_sha256=sha(__file__),
        original_source_sha256={p:sha(v) for p,v in raw.items()},original_bodies_sha256={n:sha(v) for n,v in bodies.items()},
        character_constants_source_sha256=sha(tables[0]),object_sha256=sha(obj),arithmetic_rewrite=stats,conversion_rewrite=casts,
        kept_objects_sha256=kept,commands=commands,private_only=True,linked=not missing,runtime_verified=False,playable=False,overall_completion_percent=10)
    if not missing:out.update(frames_DLL=str(bundle/'jp_native_frames.dll'),frames_DLL_sha256=sha(bundle/'jp_native_frames.dll'))
    (d/'verification.json').write_text(json.dumps(out,indent=2)+'\n');print(json.dumps(dict(status=out['status'],missing=missing)))

if __name__=='__main__':main()
