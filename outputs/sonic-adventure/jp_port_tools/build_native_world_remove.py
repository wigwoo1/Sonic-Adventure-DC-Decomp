"""Extend the existing original world owner with removal/mesh invalidation."""
import argparse,hashlib,json,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols
from native_movie_plan import PIN

def sha(p):return hashlib.sha256(p if isinstance(p,bytes) else Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','parent','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,parent,d=(getattr(a,n).resolve() for n in ('workspace','baseline','parent','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    link=[b['commands'][-1]['command'][0]]+[json.loads(v) for v in (base/'runtime-link.rsp').read_text().splitlines()]
    objects={p:sha(p) for p in link if p.endswith('.obj')}
    providers={s['name'] for p in objects for s in coff_symbols(Path(p)) if s['section']>0}
    assert not {'world_remove','collision_mesh_forget'}&providers
    assert {'world_add','world_collect_all','collision_mesh_list'}<=providers
    meta=json.loads((parent/'build_verification.json').read_bytes())
    owners=[Path(p) for p in objects if any(s['name']=='world_add' and s['section']>0 for s in coff_symbols(Path(p)))]
    assert len(owners)==1;old_object=owners[0]
    # Event-actor integration previously extended this same static owner.
    # Follow the actual current provider, retaining that complete derivative.
    old=meta['event_assets_build']
    recipes=[c[:] for c in old['commands'] if '-c' in c and Path(c[c.index('-o')+1])==old_object]
    assert len(recipes)==1;recipe=recipes[0];old_source=Path(recipe[recipe.index('-c')+1])
    assert sha(old_source)==old['generated_source_sha256'][old_source.name]
    ground_fixture=r/'outputs/sonic-adventure/native/test_native_ground_world.h'
    assert sha(ground_fixture)==meta['event_paths_build']['authored_source_sha256'][str(ground_fixture.relative_to(r))]
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';sources={};bodies={}
    for path,name in [('src/collision/world.c','world_remove'),('src/collision/polygon.c','collision_mesh_forget')]:
        raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+path]);assert raw==(u/path).read_bytes()
        sources[path]=sha(raw);bodies[name]=function(raw,name)
    assert sources['src/collision/world.c']==meta['ground_world_build']['original_source_sha256']['world']
    d.mkdir();commands=[]
    def run(cmd,label):
        p=subprocess.run(cmd,capture_output=True);(d/(label+'.stderr')).write_bytes(p.stderr)
        commands.append(dict(command=cmd,exit_code=p.returncode,diagnostic_bytes=len(p.stderr)))
        assert not p.returncode and not p.stderr,(label,p.stderr.decode(errors='replace')[-6000:])
    fixture=r/'outputs/sonic-adventure/native/test_native_world_remove.h'
    src=d/'external_world_remove.c';src.write_bytes(old_source.read_bytes()+b'\n'+b'\n'.join(bodies.values())+b'\n#include "test_native_world_remove.h"\n')
    obj=d/'ground_world.obj';recipe[recipe.index('-c')+1]=str(src);recipe[recipe.index('-o')+1]=str(obj);run(recipe,'compile')
    old_defined={s['name'] for s in coff_symbols(old_object) if s['section']>0}
    new_defined={s['name'] for s in coff_symbols(obj) if s['section']>0}
    additions=set(bodies)|{'jp_test_world_remove_layout','jp_test_world_remove_seed','jp_test_world_remove_observe','jp_test_world_remove_mesh_head'}
    compiler_constants={s['name'] for s in coff_symbols(obj) if s['section']>0 and not s['function'] and s['name'].startswith('__xmm@')}
    assert old_defined|additions|compiler_constants==new_defined and not additions&providers
    bundle=d/'runtime-bundle';bundle.mkdir()
    for p in Path(b['frames_DLL']).parent.glob('*.dll'):
        if p.name!='jp_native_frames.dll':shutil.copy2(p,bundle/p.name)
    link[link.index(str(old_object))]=str(obj);link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in sorted(additions):link+=['-Xlinker','/export:'+n]
    rsp=d/'runtime-link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]));run([link[0],'@'+str(rsp)],'link')
    for path,h in objects.items():assert sha(path)==h
    out=dict(status='ORIGINAL_WORLD_REMOVAL_LINKED_RUNTIME_PENDING',frames_DLL=str(bundle/'jp_native_frames.dll'),frames_DLL_sha256=sha(bundle/'jp_native_frames.dll'),
        baseline=str(base),baseline_receipt_sha256=sha(base/'verification.json'),upstream_commit=PIN,functions=list(bodies),
        original_source_sha256=sources,original_bodies_sha256={n:sha(v) for n,v in bodies.items()},authored_builder_sha256=sha(__file__),
        parent_metadata_sha256=sha(parent/'build_verification.json'),reused_source_sha256=sha(old_source),fixture_sha256=sha(fixture),
        generated_source_sha256=sha(src),object_sha256=sha(obj),
        kept_objects_sha256={p:h for p,h in objects.items() if p!=str(old_object)},replaced_objects_sha256={str(old_object):objects[str(old_object)]},
        one_original_world_owner=True,existing_collision_mesh_list_owner_reused=True,commands=commands,
        private_only=True,runtime_verified=False,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original world removal/mesh invalidation linked in the existing world owner.')

if __name__=='__main__':main()
