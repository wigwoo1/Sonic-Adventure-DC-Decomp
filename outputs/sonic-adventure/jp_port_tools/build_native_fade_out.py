"""Extend the existing cover owner with pinned original fade-out bodies."""
import argparse,copy,hashlib,json,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from native_movie_plan import PIN

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','upstream','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,u,base,d=(getattr(a,n).resolve() for n in ('workspace','upstream','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['DLL'])==b['DLL_sha256']
    raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':src/draw/fade.c'])
    assert raw==(u/'src/draw/fade.c').read_bytes()
    old=b['dispatcher_tail_build'];compile=old['commands'][0]['command'][:]
    cover=Path(compile[compile.index('-c')+1]);assert sha(cover)==old['generated_source_sha256'][cover.name]
    names=['fade_set_cover_black','fade_start','fade_stop','fade_draw','fade_out_start','fade_out_step']
    bodies={n:function(raw,n) for n in names}
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    source=d/'external_fade_out.c'
    source.write_bytes(cover.read_bytes()+b'\n#include "main.h"\n#include "sound/stream.h"\n#define SEE_THROUGH (NJD_DRAW_CONNECTED | NJD_FILL | NJD_TRANSPARENT)\n#define FADE_RATE 6\nstatic Uint8 fading,fade_hold;\nstatic Uint16 fade_level;\n'+b'\n'.join(bodies.values()))
    compile[compile.index('-c')+1]=str(source);obj=d/'fade_out.obj';compile[compile.index('-o')+1]=str(obj)
    link=old['commands'][-1]['command'][:]
    matches=[i for i,x in enumerate(link) if x.endswith('cover.obj')];assert len(matches)==1
    link[matches[0]]=str(obj);link[link.index('-o')+1]=str(bundle/Path(b['DLL']).name)
    sound_outputs=[Path(row['command'][row['command'].index('-o')+1]) for row in b['stage_owner_repair']['commands'] if '-o' in row['command']]
    sound=next(p for p in sound_outputs if p.name==Path(b['game_sound_DLL']).name)
    assert sha(sound)==sha(b['game_sound_DLL'])
    link += [str(sound.with_suffix('.lib'))]
    for n in ('fade_start','fade_stop','fade_out_start','fade_out_step'):link+=['-Xlinker','/export:'+n]
    commands=[]
    for i,c in enumerate((compile,link)):
        rsp=d/f'command-{i}.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in c[1:]))
        run=subprocess.run([c[0],'@'+str(rsp)],capture_output=True);log=d/f'command-{i}.log';log.write_bytes(run.stdout+run.stderr)
        commands.append({'command':c,'exit_code':run.returncode});assert run.returncode==0,log.read_text()
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['fade_out_build']={'commands':commands,'original_body_sha256':{n:hashlib.sha256(v).hexdigest() for n,v in bodies.items()},'source_sha256':sha(source),'builder_sha256':sha(__file__),'private_only':True,'runtime_verified':False}
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n')
    print('Original fade-out linked into shared cover owner.')
if __name__=='__main__':main()
