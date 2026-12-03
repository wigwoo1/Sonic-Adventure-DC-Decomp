"""Reproduce private camera data using the pinned, existing WSL baseline.

Never writes the baseline. Generated retail data and listings stay in work/.
"""
import argparse, hashlib, json, subprocess
from pathlib import Path
from native_movie_plan import PIN

SCRIPT = r'''
import hashlib,json,subprocess,sys
from pathlib import Path
r,d=map(Path,sys.argv[1:]);groups=('modes','mode_table','advertise','layouts','pathcam')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
assert not d.exists()
assert subprocess.check_output(['git','rev-parse','HEAD'],cwd=r).decode().strip()==PIN
tracked=subprocess.check_output(['git','ls-files','-z'],cwd=r).split(b'\0')
before={n.decode():sha(r/n.decode()) for n in tracked if n and (r/n.decode()).is_file()}
subprocess.run(['git','diff','--exit-code','HEAD','--'],cwd=r,check=True,capture_output=True)
image=r/'orig/1ST_READ.BIN';image_hash=sha(image)
assert image_hash=='e038db9029bc0ea8ffdb8ec8fc2e0690d1c324f5f7179f3dc58f56574b1aeeaf'
d.mkdir(parents=True);records={};commands=[]
for group in groups:
    out=d/'include/camera'/group;source='src/camera/'+group+'.c'
    listing=r/'build/stub/src/camera'/(group+'.lis')
    cmd=['python3','-B','tools/data.py','--bodies',str(image),source,str(listing),str(out),'1st_read']
    x=subprocess.run(cmd,cwd=r,capture_output=True)
    assert x.returncode==0 and not x.stderr,(group,x.stderr.decode())
    commands.append(cmd)
    expected=r/'build/gen/src/camera'/group
    assert {p.name for p in out.iterdir()}=={p.name for p in expected.iterdir()}
    for p in out.iterdir():
        assert p.read_bytes()==(expected/p.name).read_bytes(),str(p)
        records[p.relative_to(d).as_posix()]=dict(sha256=sha(p),bytes=p.stat().st_size,baseline=str(expected/p.name))
    records[source]=dict(sha256=sha(r/source),listing_sha256=sha(listing),dependency_sha256=sha(listing.with_suffix('.d')))
assert sha(image)==image_hash
assert before=={n:sha(r/n) for n in before}
subprocess.run(['git','diff','--exit-code','HEAD','--'],cwd=r,check=True,capture_output=True)
result=dict(upstream_commit=PIN,source_root=str(r),original_binary_sha256=image_hash,
    groups=list(groups),files=records,commands=commands,baseline_tracked_files_unchanged=len(before),
    generated_includes=sum(n.endswith('.inc') for n in records),private_only=True,
    limitation='Data reproduction only; not native camera gameplay verification.')
(d/'verification.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(dict(generated_includes=result['generated_includes'],groups=list(groups),original_binary_sha256=image_hash)))
'''


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--workspace',type=Path,required=True)
    ap.add_argument('--output',type=Path,required=True)
    ap.add_argument('--distro',default='sa-dc-source-review')
    ap.add_argument('--source-root',default='/root/sa-native-integration')
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve()
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    assert d.drive.lower()=='c:'
    wsl='/mnt/c/'+d.as_posix()[3:]
    script='PIN='+repr(PIN)+'\n'+SCRIPT
    subprocess.run(['wsl.exe','-d',a.distro,'-u','root','--','python3','-B','-c',script,a.source_root,wsl],check=True)
    proof=json.loads((d/'verification.json').read_bytes())
    for n,v in proof['files'].items():
        if n.startswith('include/'):
            assert hashlib.sha256((d/n).read_bytes()).hexdigest()==v['sha256']


if __name__=='__main__':main()
