"""Bind a verified camera-extension chain to existing initialization metadata."""
import argparse,copy,hashlib,json
from pathlib import Path
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','parent','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    parent=json.loads((a.parent/'build_verification.json').read_bytes());proof=json.loads((a.build/'verification.json').read_bytes())
    ancestor=Path(parent['camera_family_build']['source_build']).resolve();current=a.build.resolve();chain=[];visited=set()
    while current!=ancestor:
        assert current not in visited,'Cyclic camera-extension baseline chain';visited.add(current)
        p=current/'verification.json';record=json.loads(p.read_bytes())
        assert sha(record['frames_DLL'])==record['frames_DLL_sha256']
        for object_path,h in record['kept_objects_sha256'].items():assert sha(object_path)==h
        for object_path,h in record.get('replaced_objects_sha256',{}).items():assert sha(object_path)==h
        baseline=Path(record['baseline']);assert sha(baseline/'verification.json')==record['baseline_receipt_sha256']
        chain.append(dict(build=str(current),receipt_sha256=sha(p)));current=baseline.resolve()
    assert sha(current/'verification.json')==parent['camera_family_build']['source_receipt_sha256']
    out=copy.deepcopy(parent);bundle=Path(proof['frames_DLL']).parent
    for item in reversed(chain):
        record=json.loads((Path(item['build'])/'verification.json').read_bytes())
        for relative,h in record.get('authored_source_sha256',{}).items():
            assert sha(r/relative)==h,relative
            out['authored_source_sha256'][relative]=h
    for k,v in parent.items():
        if isinstance(v,str) and v.lower().endswith('.dll') and (bundle/Path(v).name).is_file():
            new=bundle/Path(v).name
            if k!='frames_DLL':assert sha(new)==sha(v),(k,v)
            out[k]=str(new);out[k+'_sha256']=sha(new)
    assert out['frames_DLL']==proof['frames_DLL']
    out['camera_extension_build']=dict(chain=chain,parent_metadata_sha256=sha(a.parent/'build_verification.json'),
        preparer_sha256=sha(__file__),full_link_recipe=str(a.build.resolve()/'runtime-link.rsp'),
        full_link_recipe_sha256=sha(a.build/'runtime-link.rsp'),private_only=True)
    d.mkdir();(d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Camera extension chain verified and initialization metadata prepared.')

if __name__=='__main__':main()
