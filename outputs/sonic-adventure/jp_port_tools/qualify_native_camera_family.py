"""Collect hash-checked camera support, compile, link and regression evidence."""
import argparse,hashlib,json
from pathlib import Path
from build_native_renderer_object_v3 import coff_symbols
from build_native_texture_runtime import function

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','inputs','family','support','before-audit','after-audit','output'):
        ap.add_argument('--'+n,dest=n.replace('-','_'),type=Path,required=True)
    a=ap.parse_args();r=a.workspace.resolve();out=a.output.resolve()
    assert not out.exists() and out.is_relative_to(r/'work/sonic-adventure')
    documents={}
    def read(label,p):
        documents[label]=dict(path=str(p.resolve()),sha256=sha(p));return json.loads(p.read_bytes())
    data=read('reproduced_data',a.inputs/'verification.json')
    family=read('compiled_family',a.family/'verification.json')
    b=read('support_build',a.support/'build_verification.json');support=b['camera_support_build']
    original=read('support_original_comparisons',a.support/'original-comparison/verification.json')
    old=read('before_link',a.before_audit/'verification.json');new=read('after_link',a.after_audit/'verification.json')
    game=read('initialized_game',a.support/'runtime/result.json')
    camera=read('camera_regression',a.support/'camera-regression/verification.json')
    assert original['status']=='VERIFIED' and game['status']==0
    assert camera['original_dependency_hooks_used'] is False
    assert family['runtime_verified'] is False and family['status']=='COMPILE_VERIFIED_NOT_LINKED'
    assert not family['duplicate_providers']
    assert new['status']==old['status']=='UNRESOLVED_REAL_PROVIDERS'
    assert '/errorlimit:0' in new['command'] and '/errorlimit:0' in old['command']
    assert new['family_metadata_sha256']==documents['compiled_family']['sha256']
    assert original['frames_DLL_sha256']==b['frames_DLL_sha256']==sha(b['frames_DLL'])
    assert original['build_metadata_sha256']==documents['support_build']['sha256']
    assert family['baseline_metadata_sha256']==documents['support_build']['sha256']
    assert family['input_manifest_sha256']==documents['reproduced_data']['sha256']
    tool=r/'outputs/sonic-adventure/jp_port_tools'
    assert family['builder_sha256']==sha(tool/'build_native_camera_family.py')
    assert original['verifier_sha256']==sha(tool/'verify_native_camera_support.py')
    assert old['authored_source_sha256']==new['authored_source_sha256']==sha(tool/'audit_native_camera_link.py')
    for n,h in b['authored_source_sha256'].items():assert sha(r/n)==h,n
    for p,h in support['kept_objects_sha256'].items():assert sha(p)==h
    for p,h in support['new_objects_sha256'].items():assert sha(p)==h
    for n,v in data['files'].items():
        if n.startswith('include/'):assert sha(a.inputs/n)==v['sha256']
    for unit in family['units'].values():
        assert sha(unit['object'])==unit['object_sha256'] and not unit['residual_FP_operators']
        for n,h in unit['source_sha256'].items():assert sha(a.family/n)==h
    mode_source=(r/'work/sonic-adventure/reshaped-sonic-adventure-review/src/camera/modes.c').read_bytes()
    assert hashlib.sha256(mode_source).hexdigest()==family['units']['modes']['original_source_sha256']
    mode_bodies={n:hashlib.sha256(function(mode_source,n)).hexdigest() for n in family['units']['modes']['functions']}
    assert set(old['unresolved'])-set(new['unresolved'])==set(support['functions'])
    assert not set(new['unresolved'])-set(old['unresolved'])
    assert not new['stubs_added'] and not new['force_unresolved_used']
    providers={}
    for p in list(support['kept_objects_sha256'])+list(support['new_objects_sha256']):
        for s in coff_symbols(Path(p)):
            if s['section']>0:providers.setdefault(s['name'],[]).append(p)
    assert all(len(providers[n])==1 for n in support['functions'])
    captures=[]
    # The preserved prior runtime is supplied by the known support parent,
    # identified through its own metadata hash, rather than by an image cache.
    candidates=[p.parent for p in (r/'work/sonic-adventure').glob('*/build_verification.json') if sha(p)==support['baseline_sha256']]
    assert len(candidates)==1;candidates=candidates[0]
    names=['sonic-event-actor-'+x+'.png' for x in ('0_0','8_5','16_0')]
    for folder in (Path('.'),Path('camera-view')):
        for n in names:
            p=a.support/'runtime'/folder/n;oldp=candidates/'runtime'/folder/n
            assert sha(p)==sha(oldp)
            captures.append(dict(path=str(p.resolve()),sha256=sha(p),matches_preserved_baseline=True))
    report=dict(status='PARTIALLY_VERIFIED',overall_completion_percent=10,goal_paused=False,
        source_baseline='Japanese matching and Dreamcast GCC baselines preserved; not a PC port',
        support_status='VERIFIED',support_functions=support['functions'],
        support_checks=original['checks'],support_whole_original_calls=original['total_original_calls'],
        support_calls_by_function=original['original_calls'],single_provider_per_support_function=True,
        preserved_objects=len(support['kept_objects_sha256']),new_objects=len(support['new_objects_sha256']),
        initialized_game_checks=game['checks'],camera_regression_checks=camera['checks'],
        camera_regression_original_calls=camera['original_complete_calls'],
        reproduced_includes=data['generated_includes'],reproduced_data_sha256=data['files'],
        tracked_baseline_files_preserved=data['baseline_tracked_files_unchanged'],
        compiled_function_bodies=sum(len(v['functions']) for v in family['units'].values()),
        compiled_function_count_note='96 original modes.c bodies; reuses already qualified camera_step_event.',
        original_mode_bodies_sha256=mode_bodies,
        arithmetic_operators_lowered=family['units']['modes']['arithmetic_rewrite']['total_operators_rewritten'],
        explicit_conversions=family['units']['modes']['cast_rewrite'],implicit_conversions=family['units']['modes']['implicit_conversions'],
        complete_link_dependencies_before=len(old['unresolved']),complete_link_dependencies_after=len(new['unresolved']),
        unresolved=new['unresolved'],layout_mapping=family['deferred_layout_table'],
        documents=documents,captures=captures,qualifier_sha256=sha(__file__),
        native_gameplay_or_localization_or_later_platforms_complete=False,
        family_runtime_verified=False,full_stage_camera_task_linked=False,playable=False,
        public_retail_data_or_upstream_bodies_included=False,
        next='Recover camera owner helpers/collision and path providers, map real stage-loader areas, then qualify full modes/task startup.')
    out.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({n:report[n] for n in ('status','support_checks','support_whole_original_calls','compiled_function_bodies','complete_link_dependencies_before','complete_link_dependencies_after')}))

if __name__=='__main__':main()
