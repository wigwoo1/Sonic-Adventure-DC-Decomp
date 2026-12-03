"""Verify the legacy void adapter cannot return after a cold-owner rejection."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--build',type=Path,required=True)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--child',action='store_true')
    args=parser.parse_args()
    if args.child:
        build=json.loads((args.build/'build_verification.json').read_bytes())
        directories=[os.add_dll_directory(p) for p in sorted({str(Path(v).parent)
                     for v in build.values() if isinstance(v,str) and v.endswith('.dll')})]
        present=ctypes.CDLL(build['present_DLL'])
        frames=ctypes.CDLL(build['frames_DLL'])
        release=frames.texture_release_characters
        release.argtypes=[];release.restype=None
        print('Calling cold-owner character cleanup',flush=True)
        release()
        raise AssertionError('Rejected legacy call returned')
    run=subprocess.run([sys.executable,'-B',__file__,'--build',str(args.build.resolve()),'--child'],
                       capture_output=True,text=True,timeout=30)
    assert run.returncode==77 and run.stdout.strip()=='Calling cold-owner character cleanup' and not run.stderr, (run.returncode,run.stdout,run.stderr)
    result={'status':'verified','exit_code':run.returncode,'stdout':run.stdout,'stderr':run.stderr}
    if args.output:
        assert not args.output.exists()
        args.output.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result))

if __name__=='__main__':main()
