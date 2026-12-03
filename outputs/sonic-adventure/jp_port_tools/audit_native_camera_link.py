"""Ask the real native linker for camera-family dependencies, without stubs."""
import argparse,hashlib,json,re,subprocess
from pathlib import Path

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','family','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();f=a.family.resolve()
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    proof=json.loads((f/'verification.json').read_bytes());base=Path(proof['baseline'])
    b=json.loads((base/'build_verification.json').read_bytes())
    assert sha(base/'build_verification.json')==proof['baseline_metadata_sha256']
    assert sha(b['frames_DLL'])==proof['baseline_DLL_sha256']
    for p,h in proof['kept_objects_sha256'].items():assert sha(p)==h
    recipe=next(b[k] for k in ('stage_camera_loader_build','camera_pushout_build','camera_paths_build','polygon_sweep_build','sdk_inner_product_build','camera_placement_build','camera_support_build','act_lighting_build') if k in b)
    link=recipe['command'][:];d.mkdir()
    for unit in proof['units'].values():
        assert sha(unit['object'])==unit['object_sha256'];link.insert(link.index('-o'),unit['object'])
    link[link.index('-o')+1]=str(d/'jp_native_frames.dll')
    for n in ('camera_mode_list','camera_mode_table','camera_advertise_layout','pathcam_routes'):
        link+=['-Xlinker','/export:'+n+',DATA']
    # Default lld diagnostic limits truncate the dependency inventory.
    link+=['-Xlinker','/errorlimit:0']
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]))
    x=subprocess.run([link[0],'@'+str(rsp)],capture_output=True)
    (d/'link.stdout').write_bytes(x.stdout);(d/'link.stderr').write_bytes(x.stderr)
    missing=sorted(set(re.findall(r'undefined symbol: ([^\r\n]+)',x.stderr.decode(errors='replace'))))
    assert not x.returncode or missing,('unexpected linker failure',x.stderr.decode(errors='replace'))
    assert sha(b['frames_DLL'])==proof['baseline_DLL_sha256']
    for p,h in proof['kept_objects_sha256'].items():assert sha(p)==h
    result=dict(status='UNRESOLVED_REAL_PROVIDERS' if x.returncode else 'LINKED_NOT_RUNTIME_VERIFIED',
        exit_code=x.returncode,command=link,link_stderr_sha256=sha(d/'link.stderr'),
        family_metadata_sha256=sha(f/'verification.json'),baseline_DLL_unchanged=True,
        unresolved=missing,stubs_added=False,force_unresolved_used=False,
        authored_source_sha256=sha(__file__),runtime_verified=False,private_only=True)
    (d/'verification.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(status=result['status'],unresolved=missing)))

if __name__=='__main__':main()
