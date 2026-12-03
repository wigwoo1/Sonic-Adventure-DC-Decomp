"""Reproduce private polygon initializers from the preserved WSL baseline."""
import argparse,json,subprocess
from pathlib import Path
from native_movie_plan import PIN

SCRIPT=r'''
import sys,hashlib,json,subprocess
from pathlib import Path
r=Path('/root/sa-native-integration');d=Path(sys.argv[1]);assert not d.exists()
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
assert subprocess.check_output(['git','rev-parse','HEAD'],cwd=r).decode().strip()==PIN
source=r/'src/collision/polygon.c';before=sha(source);image=r/'orig/1ST_READ.BIN';ih=sha(image)
assert ih=='e038db9029bc0ea8ffdb8ec8fc2e0690d1c324f5f7179f3dc58f56574b1aeeaf'
assert source.read_bytes()==subprocess.check_output(['git','show',PIN+':src/collision/polygon.c'],cwd=r)
out=d/'include/collision/polygon';listing=r/'build/stub/src/collision/polygon.lis'
cmd=['python3','-B','tools/data.py','--bodies',str(image),'src/collision/polygon.c',str(listing),str(out),'1st_read']
x=subprocess.run(cmd,cwd=r,capture_output=True);assert not x.returncode and not x.stderr,x.stderr.decode()
expected=r/'build/gen/src/collision/polygon';assert {p.name for p in out.iterdir()}=={p.name for p in expected.iterdir()}
files={}
for p in out.iterdir():
 assert p.read_bytes()==(expected/p.name).read_bytes();files[p.relative_to(d).as_posix()]=sha(p)
assert sha(source)==before and sha(image)==ih
(d/'verification.json').write_text(json.dumps(dict(upstream_commit=PIN,source_sha256=before,original_binary_sha256=ih,files_sha256=files,command=cmd,private_only=True),indent=2)+'\n')
print('Real polygon initializers regenerated and matched preserved build/gen.')
'''
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--workspace',type=Path,required=True);ap.add_argument('--output',type=Path,required=True);a=ap.parse_args()
    r=a.workspace.resolve();d=a.output.resolve();assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure') and d.drive.lower()=='c:'
    subprocess.run(['wsl.exe','-d','sa-dc-source-review','-u','root','--','python3','-B','-c','PIN='+repr(PIN)+'\n'+SCRIPT,'/mnt/c/'+d.as_posix()[3:]],check=True)
if __name__=='__main__':main()
