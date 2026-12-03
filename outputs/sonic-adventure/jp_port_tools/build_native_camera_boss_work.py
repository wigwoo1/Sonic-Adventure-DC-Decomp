"""Integrate the pinned original shared boss_work data owner into the camera link."""
import argparse,ctypes as C,hashlib,json,re,subprocess,sys
from pathlib import Path

PIN='25a3d3154dbe657325e97dbe8c5291086f6af5c0'
NAME='boss_work'

def sha(value):
    data=value if isinstance(value,bytes) else Path(value).read_bytes()
    return hashlib.sha256(data).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','camera-family','output'):ap.add_argument('--'+n,dest=n.replace('-','_'),type=Path,required=True)
    a=ap.parse_args();root=a.workspace.resolve();base=a.baseline.resolve();family=a.camera_family.resolve();out=a.output.resolve()
    assert out.is_relative_to(root/'work/sonic-adventure') and not out.exists()
    upstream=root/'work/sonic-adventure/reshaped-sonic-adventure-review'
    head=subprocess.check_output(['git','-C',str(upstream),'rev-parse','HEAD'],text=True).strip();assert head==PIN,head
    path='src/draw/motion.c';original=subprocess.check_output(['git','-C',str(upstream),'show',PIN+':'+path]);assert original==(upstream/path).read_bytes()
    decls=re.findall(rb'^struct task_work \*boss_work;\s*$',original,re.M);assert len(decls)==1
    sym_path='config/1st_read/symbols.txt';sym=subprocess.check_output(['git','-C',str(upstream),'show',PIN+':'+sym_path]);assert sym==(upstream/sym_path).read_bytes()
    addresses=re.findall(rb'^(0x[0-9a-f]+)  boss_work\s*$',sym,re.M);assert addresses==[b'0x8c6c041c'],addresses
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    fp=json.loads((family/'verification.json').read_bytes());assert sha(family/'verification.json')==fp['family_metadata_sha256'] if 'family_metadata_sha256' in fp else True
    prior_audit_path=family.parent/'link-audit'/'verification.json';prior_audit=json.loads(prior_audit_path.read_bytes())
    prior_missing=prior_audit['unresolved'];assert len(prior_missing)==6 and NAME in prior_missing,prior_missing
    out.mkdir();source=out/'boss_work.c';source.write_bytes(b'#include <ninja.h>\n#include "system/task.h"\n'+decls[0]+b'\n')
    previous=json.loads((root/'work/sonic-adventure/jp-native-player-turn-world-v6/verification.json').read_bytes())
    compiler=previous['compile_command'];compiler=compiler[:compiler.index('-c')]
    obj=out/'boss_work.obj';cmd=compiler+['-c',str(source),'-o',str(obj)]
    proc=subprocess.run(cmd,capture_output=True);(out/'compile.stderr').write_bytes(proc.stderr)
    assert proc.returncode==0 and not proc.stderr,proc.stderr.decode(errors='replace')[-5000:]
    sys.path.insert(0,str(root/'outputs/sonic-adventure/jp_port_tools'))
    from build_native_renderer_object_v3 import coff_symbols
    symbols=coff_symbols(obj);defined=[x for x in symbols if x['name']==NAME and x['section']>0];assert len(defined)==1,defined
    probe=out/'boss_work_owner_probe.dll';link_cmd=[compiler[0],'--target=x86_64-pc-windows-msvc','-shared','-fuse-ld=lld',str(obj),'-Xlinker','/export:boss_work,DATA','-o',str(probe)]
    linked=subprocess.run(link_cmd,capture_output=True);(out/'probe-link.stderr').write_bytes(linked.stderr)
    assert linked.returncode==0 and not linked.stderr,linked.stderr.decode(errors='replace')[-3000:]
    owner=C.CDLL(str(probe));slot=C.c_void_p.in_dll(owner,NAME);assert slot.value is None
    initial=slot.value;slot.value=0x123456789ABC;written=slot.value;slot.value=0;cleared=slot.value
    assert initial is None and written==0x123456789ABC and cleared is None
    proof=json.loads((family/'verification.json').read_bytes());proof['units'][NAME]=dict(functions=[],defined=[NAME],undefined=[],object=str(obj),object_sha256=sha(obj),original_source_sha256=sha(decls[0]))
    fpdir=out/'camera-family';fpdir.mkdir();(fpdir/'verification.json').write_text(json.dumps(proof,indent=2)+'\n')
    audit=out/'link-audit';audit_script=root/'outputs/sonic-adventure/jp_port_tools/audit_native_camera_link.py'
    checked=subprocess.run([sys.executable,'-B',str(audit_script),'--workspace',str(root),'--family',str(fpdir),'--output',str(audit)],capture_output=True,text=True)
    (out/'audit.stdout').write_text(checked.stdout);(out/'audit.stderr').write_text(checked.stderr)
    assert checked.returncode==0,checked.stderr[-5000:]
    report=json.loads((audit/'verification.json').read_bytes());missing=report['unresolved']
    assert NAME not in missing and len(missing)==5,missing
    result=dict(status='ORIGINAL_SHARED_BOSS_POINTER_LINKED_CAMERA_FAMILY_HAS_FIVE_REMAINING_PROVIDERS',upstream_commit=PIN,
      source_path=path,source_file_sha256=sha(original),original_declaration_sha256=sha(decls[0]),symbol_file_sha256=sha(sym),symbol_address=addresses[0].decode(),
      object_sha256=sha(obj),defined_symbol=NAME,pointer_storage_runtime_test=dict(initial=initial,written=written,cleared=cleared,probe_dll_sha256=sha(probe)),baseline=str(base),baseline_frame_sha256=b['frames_DLL_sha256'],
      camera_family=str(family),camera_family_missing_before=prior_missing,
      camera_family_missing_after=missing,link_audit_sha256=sha(audit/'verification.json'),stubs_added=False,force_unresolved_used=False,
      pointer_storage_runtime_verified=True,integrated_gameplay_tested=False,playable=False,private_only=True)
    (out/'verification.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:result[k] for k in ('status','symbol_address','object_sha256','camera_family_missing_after')}))

if __name__=='__main__':main()
