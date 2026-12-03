"""Collect hash-checked original placement, runtime and full-family evidence."""
import argparse,hashlib,json,re,subprocess
from pathlib import Path
from build_native_renderer_object_v3 import coff_symbols

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','baseline','family','audit','before-audit','output'):
        ap.add_argument('--'+n,dest=n.replace('-','_'),type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve()
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    documents={}
    def read(label,p):
        documents[label]=dict(path=str(p.resolve()),sha256=sha(p));return json.loads(p.read_bytes())
    b=read('build',a.build/'build_verification.json');recipe=b['camera_placement_build']
    base=read('baseline',a.baseline/'build_verification.json')
    comparison=read('original_comparison',a.build/'original-comparison/verification.json')
    game=read('initialized_game',a.build/'runtime/result.json')
    camera=read('camera_light_regression',a.build/'camera-regression/verification.json')
    family=read('compiled_family',a.family/'verification.json')
    audit=read('link_audit',a.audit/'verification.json');before=read('previous_link_audit',a.before_audit/'verification.json')
    assert recipe['baseline_sha256']==documents['baseline']['sha256']
    assert comparison['status']=='VERIFIED' and comparison['build_metadata_sha256']==documents['build']['sha256']
    assert comparison['frames_DLL_sha256']==b['frames_DLL_sha256']==sha(b['frames_DLL'])
    assert camera['build_verification_sha256']==documents['build']['sha256'] and camera['original_dependency_hooks_used'] is False
    assert game['status']==0 and game['checks']==5370
    for n,h in b['authored_source_sha256'].items():assert sha(r/n)==h,n
    for field in ('kept_objects_sha256','replaced_objects_sha256','new_objects_sha256'):
        for p,h in recipe[field].items():assert sha(p)==h
    for n,h in recipe['generated_source_sha256'].items():assert sha(a.build/n)==h
    assert sha(a.build/'placement.ll')==recipe['LLVM_sha256']
    owner=a.build/'external_camera_with_placement.c'
    old=Path(next(iter(recipe['replaced_objects_sha256']))).parent/'external_camera_overrides.c'
    assert sha(old)==recipe['previous_camera_owner_source_sha256']
    assert owner.read_bytes().startswith(old.read_bytes())
    # Independently inspect the newly added numeric adapter's LLVM too.
    compile_cmd=next(c for c in recipe['commands'] if '-c' in c and c[c.index('-c')+1].endswith('jp_native_camera_atan2.c'))
    ir=d/'numeric_adapter.ll';cmd=compile_cmd[:compile_cmd.index('-c')]+['-S','-emit-llvm',compile_cmd[compile_cmd.index('-c')+1],'-o',str(ir)]
    x=subprocess.run(cmd,capture_output=True);(d/'numeric_adapter.log').write_bytes(x.stderr)
    assert not x.returncode and not x.stderr
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
    link=recipe['command'];providers={}
    for p in link:
        if p.endswith('.obj'):
            for s in coff_symbols(Path(p)):
                if s['section']>0:providers.setdefault(s['name'],[]).append(p)
    required=recipe['functions']+['camera_state','camera_state_record','camera_control_record','camera_adjust_record','jp_pad_atan2','jp_sdk_math_errno','jp_camera_atan2','jp_camera_fmac']
    assert all(len(providers[n])==1 for n in required)
    for n,p in recipe['reused_atan2_value_and_errno_owners'].items():assert providers[n]==[p]
    assert family['baseline_metadata_sha256']==documents['build']['sha256'] and not family['runtime_verified']
    assert not family['duplicate_providers']
    for v in family['units'].values():assert sha(v['object'])==v['object_sha256']
    assert audit['family_metadata_sha256']==documents['compiled_family']['sha256']
    assert before['status']==audit['status']=='UNRESOLVED_REAL_PROVIDERS'
    assert '/errorlimit:0' in audit['command'] and '/errorlimit:0' in before['command']
    assert set(before['unresolved'])-set(audit['unresolved'])==set(recipe['functions'])
    assert not set(audit['unresolved'])-set(before['unresolved'])
    assert not audit['stubs_added'] and not audit['force_unresolved_used']
    captures=[]
    for folder in (Path('.'),Path('camera-view')):
        for frame in ('0_0','8_5','16_0'):
            rel=folder/('sonic-event-actor-'+frame+'.png');p=a.build/'runtime'/rel
            assert sha(p)==sha(a.baseline/'runtime'/rel)
            captures.append(dict(path=str(p.resolve()),sha256=sha(p),matches_previous_baseline=True))
    report=dict(status='PARTIALLY_VERIFIED',milestone_status='VERIFIED',overall_completion_percent=10,goal_paused=False,
        source_baselines='Japanese matching and Dreamcast GCC baselines preserved; complete native gameplay unfinished',
        comparison=comparison,build_recipe=recipe,initialized_game_checks=game['checks'],
        camera_light_regression_checks=camera['checks'],camera_light_regression_original_calls=camera['original_complete_calls'],
        documents=documents,qualification_tool_sha256=sha(__file__),numeric_adapter_LLVM_sha256=sha(ir),numeric_adapter_LLVM_command=cmd,
        single_providers={n:providers[n][0] for n in required},previous_link_dependency_count=len(before['unresolved']),
        link_dependency_count=len(audit['unresolved']),remaining_dependencies=audit['unresolved'],
        full_family_functions_compiled=sum(len(v['functions']) for v in family['units'].values()),
        full_camera_family_linked=False,full_family_runtime_verified=False,stage_layout_native_mapping_complete=False,
        all_previous_camera_owner_source_preserved_as_prefix=True,captures=captures,
        retail_assets_or_combined_game_binaries_public=False,public_builds_changed=False,playable=False,
        next='Recover real camera collision/path/loader dependencies and qualify complete camera-task startup.')
    (d/'verification.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(milestone='VERIFIED',original_calls=comparison['total_original_calls'],checks=comparison['checks'],remaining_dependencies=len(audit['unresolved']))))

if __name__=='__main__':main()
