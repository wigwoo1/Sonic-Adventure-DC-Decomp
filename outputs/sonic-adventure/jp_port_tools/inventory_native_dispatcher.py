"""Resolve known dispatcher imports against a selected coherent native bundle.

Export availability is not evidence of ABI compatibility or executed gameplay.
"""
import argparse,ctypes,hashlib,json,os
from pathlib import Path

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--build',type=Path,required=True)
    p.add_argument('--prior',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    sha=lambda path:hashlib.sha256(path.read_bytes()).hexdigest()
    manifest=a.build/'build_verification.json'
    b=json.loads(manifest.read_bytes());prior=json.loads(a.prior.read_bytes())
    bundle=Path(b['frames_DLL']).parent
    paths=sorted(bundle.glob('*.dll'))
    directory=os.add_dll_directory(str(bundle))
    # Match the established runtime load order for circular forwarded exports.
    present=ctypes.CDLL(b['present_DLL'])
    libraries={str(path):ctypes.CDLL(str(path)) for path in paths}
    imports=prior.get('original_imports',prior.get('undefined_symbols'))
    assert imports is not None
    providers={}
    for name in imports:
        owners=[]
        for path,library in libraries.items():
            try:getattr(library,name)
            except AttributeError:continue
            owners.append(path)
        if owners:providers[name]=owners
    result={'baseline_manifest_sha256':sha(manifest),'import_inventory_sha256':sha(a.prior),
            'original_imports':imports,'providers':providers,
            'missing':sorted(set(imports)-set(providers)),
            'provider_sha256':{str(path):sha(path) for path in paths},
            'original_dispatcher_linked':False,'runtime_ABI_not_proven_by_export_presence':True,
            'overall_completion_percent':10}
    assert not a.output.exists()
    a.output.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'available':len(providers),'total':len(imports),'missing':result['missing']}))

if __name__=='__main__':main()
