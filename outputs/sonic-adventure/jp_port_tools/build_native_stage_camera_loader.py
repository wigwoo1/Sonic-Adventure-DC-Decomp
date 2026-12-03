"""Merge the qualified disc loader into the current Frame and bind camera areas."""
import argparse,copy,hashlib,json,re,shlex,shutil,subprocess
from pathlib import Path
from build_native_renderer_object_v3 import coff_symbols
from build_native_emerald_stage_loader import schedule
from native_movie_plan import PIN

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','loader','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,prior,d=(getattr(a,n).resolve() for n in ('workspace','baseline','loader','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());m=json.loads((prior/'build_verification.json').read_bytes())
    assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    assert sha(b['read_queue_DLL'])==b['read_queue_DLL_sha256']==m['read_queue_DLL_sha256']
    recipe=m['emerald_loader_wait']['commands'][0];old=Path(recipe[recipe.index('-c')+1]);raw=old.read_bytes().replace(b'\r\n',b'\n')
    assert sha(old)==m['emerald_loader_wait']['source_sha256'] and m['emerald_loader_wait']['timeout_ms']==30000
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';expected=schedule(u)+['OBJ_REGULAR.PRS','EFF_REGULAR.PRS']
    actual=re.findall(rb'"([^"]+)"',re.search(rb'static const char \*const names\[\] = \{([^}]+)\}',raw)[1])
    assert [v.decode() for v in actual]==expected
    link=b['camera_pushout_build']['command'][:];kept={p:sha(p) for p in link if p.endswith('.obj')}
    providers={s['name'] for p in kept for s in coff_symbols(Path(p)) if s['section']>0}
    assert not any(n.startswith('jp_stage_resources_') for n in providers)
    assert {'prskit_decompress','jp_camera_area_import','jp_camera_area_select','jp_camera_areas_clear'}<=providers
    imports=next(Path(v) for v in shlex.split((prior/'link.rsp').read_text()) if v.endswith('jp_native_read_queue.lib'))
    assert all(n.encode() in imports.read_bytes() for n in ('jp_read_queue_add','jp_read_queue_snapshot','jp_read_queue_serve','jp_read_queue_cancel'))
    def replace(old,new):
        nonlocal raw
        assert raw.count(old)==1,old;raw=raw.replace(old,new)
    replace(b'static int ready, pending;',b'static int ready, pending;\n#include "jp_native_stage_camera.inc"')
    replace(b'static void release(void)\n{',b'static void release(void)\n{\n    stage_camera_release();')
    replace(b'    owner_thread = GetCurrentThreadId();',b'    if (stage_camera_begin()) return -1;\n    owner_thread = GetCurrentThreadId();')
    replace(b'            for (unsigned i = 0; i < RESOURCE_COUNT; ++i) {',b'            if (stage_camera_import()) goto failed;\n            for (unsigned i = 0; i < RESOURCE_COUNT; ++i) {')
    replace(b'            ready = 1;\n            return 0;',b'            ready = 1;\n            if (jp_stage_resources_select_act(stage_camera_start_act)) goto failed;\n            return 0;')
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle);src=d/'stage_camera_loader.c';src.write_bytes(raw);obj=d/'stage_camera_loader.obj'
    compile=recipe[:recipe.index('-c')]+['-c',str(src),'-o',str(obj)];commands=[]
    def run(cmd,label):
        x=subprocess.run(cmd,capture_output=True);(d/(label+'.log')).write_bytes(x.stderr);commands.append(cmd)
        assert not x.returncode and not x.stderr,(label,x.stderr.decode(errors='replace')[-6000:])
    run(compile,'compile');link.insert(link.index('-o'),str(obj));link.insert(link.index('-o'),str(imports));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]));run([link[0],'@'+str(rsp)],'link')
    for p,h in kept.items():assert sha(p)==h
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    authored=[Path(__file__).resolve(),r/'outputs/sonic-adventure/native/jp_native_stage_camera.inc',r/'outputs/sonic-adventure/jp_port_tools/verify_native_stage_camera_loader.py']
    out['authored_source_sha256'].update({p.relative_to(r).as_posix():sha(p) for p in authored})
    out['stage_camera_loader_build']=dict(command=link,commands=commands,upstream_commit=PIN,private_only=True,runtime_verified=False,
        baseline_metadata_sha256=sha(base/'build_verification.json'),kept_objects_sha256=kept,new_objects_sha256={str(obj):sha(obj)},
        prior_loader_metadata_sha256=sha(prior/'build_verification.json'),prior_loader_source_sha256=sha(old),generated_source_sha256=sha(src),
        retained_file_schedule=expected,retained_timeout_ms=30000,import_library_sha256=sha(imports),read_queue_DLL_sha256=sha(b['read_queue_DLL']),
        camera_area_owner_reused=True,supported_stage=1,supported_acts=[0,1,2],game_camera_task_created=False)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Existing ten-file stage loader linked with native camera import/select/retirement; qualification pending.')
if __name__=='__main__':main()
