"""Bind existing parent-runner metadata to the hash-checked full camera Frame."""
import argparse,copy,hashlib,json
from pathlib import Path
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();build=a.build.resolve()
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    proof=json.loads((build/'verification.json').read_bytes());base=Path(proof['baseline'])
    assert proof['status']=='COMPLETE_CAMERA_FAMILY_LINKED_RUNTIME_PENDING' and not proof['missing_after']
    family=json.loads((build/'camera-family/verification.json').read_bytes())
    assert sha(base/'build_verification.json')==family['baseline_metadata_sha256']
    for p,h in proof['kept_objects_sha256'].items():assert sha(p)==h
    for unit in family['units'].values():assert sha(unit['object'])==unit['object_sha256']
    assert sha(proof['frames_DLL'])==proof['frames_DLL_sha256']
    b=json.loads((base/'build_verification.json').read_bytes());out=copy.deepcopy(b);bundle=Path(proof['frames_DLL']).parent
    for k,v in b.items():
        if isinstance(v,str) and v.lower().endswith('.dll') and (bundle/Path(v).name).is_file():
            new=bundle/Path(v).name
            # All other owners must be byte-identical to the parent baseline.
            if k!='frames_DLL':assert sha(new)==sha(v),(k,v)
            out[k]=str(new);out[k+'_sha256']=sha(new)
    assert out['frames_DLL']==proof['frames_DLL']
    out['camera_family_build']=dict(source_build=str(build),source_receipt_sha256=sha(build/'verification.json'),
        metadata_preparer_sha256=sha(__file__),kept_objects_sha256=proof['kept_objects_sha256'],
        unresolved=[],runtime_verified=False,private_only=True)
    d.mkdir();(d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n')
    print('Hash-checked parent metadata prepared for the complete camera Frame.')
if __name__=='__main__':main()
