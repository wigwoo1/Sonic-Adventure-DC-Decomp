"""Add allocation-safe camera handles to the qualified original task owner."""
import argparse,hashlib,json,re,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','camera-build','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,prior,d=(getattr(a,n).resolve() for n in ('workspace','baseline','camera_build','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'verification.json').read_bytes());old=json.loads((prior/'verification.json').read_bytes())
    assert sha(b['frames_DLL'])==b['frames_DLL_sha256'] and not old['missing']
    src=prior/'native.c';assert sha(src)==old['generated_source_sha256']['native.c'];raw=src.read_bytes()
    link=[b['commands'][-1]['command'][0]]+[json.loads(v) for v in (base/'runtime-link.rsp').read_text().splitlines()]
    oldobj=prior/'camera_task.obj';assert sha(oldobj)==old['object_sha256'] and str(oldobj) in link
    kept={p:sha(p) for p in link if p.endswith('.obj')}
    prefix=b'struct task;\nstatic struct task *jp_owned_camera;\nstatic unsigned long long jp_owned_camera_generation;\nstatic int jp_owned_camera_kind;\n'
    wrappers=[]
    for name,kind in [('camera_create',1),('camera_create_advertise',2)]:
        body=function(raw,name);newname='jp_'+name+'_owned'
        adapted=body.replace(('void '+name+'(void)').encode(),('struct task *'+newname+'(void)').encode(),1)
        assert adapted!=body
        guard=b'\n    if(jp_owned_camera || camera_work || !player_work[0])return (void *)0;\n'
        if kind==1:guard+=b'''
    unsigned stage_act=stage_get_stage_act(),stage=stage_act>>8,act=stage_act&255u;
    if(stage>=sizeof camera_layouts/sizeof camera_layouts[0] || act>=sizeof camera_layouts[0]/sizeof camera_layouts[0][0])return (void *)0;
    struct camera_collision *layout=camera_layouts[stage][act];
    if(!layout)return (void *)0;
    int count=*(const int *)layout;
    if(count<1 || count>0x1ff)return (void *)0;
    for(int i=1;i<=count;i++)
        if(layout[i].mode<0 || layout[i].mode>=camera_mode_table.mode_count ||
           layout[i].adjust>=camera_mode_table.adjust_count || layout[i].type<0 || layout[i].type>=CAMCOL_TYPES)return (void *)0;
'''
        at=adapted.index(b'{')+1;adapted=adapted[:at]+guard+adapted[at:]
        pattern=rb'(struct task \*task = task_create\([^;]+;)';assert len(re.findall(pattern,adapted))==1
        adapted=re.sub(pattern,rb'\1\n    if(!task)return (void *)0;',adapted)
        end=adapted.rfind(b'}');adapted=adapted[:end]+('    jp_owned_camera=task;jp_owned_camera_kind=%d;\n    if(!++jp_owned_camera_generation)++jp_owned_camera_generation;\n    return task;\n'%kind).encode()+adapted[end:]
        assert raw.count(body)==1;raw=raw.replace(body,adapted)
        wrappers.append(('void '+name+'(void){(void)'+newname+'();}\n').encode())
    body=function(raw,'camera_task_destroy');at=body.index(b'{')+1
    raw=raw.replace(body,body[:at]+b'\n    if(task==jp_owned_camera){jp_owned_camera=(void *)0;jp_owned_camera_kind=0;}\n'+body[at:])
    additions=b'''
struct task *jp_camera_task_owner(void){return jp_owned_camera;}
unsigned long long jp_camera_task_generation(void){return jp_owned_camera_generation;}
int jp_camera_task_kind(void){return jp_owned_camera_kind;}
'''
    raw=prefix+raw+b'\n'+b''.join(wrappers)+additions
    d.mkdir();native=d/'native.c';native.write_bytes(raw);commands=[]
    recipe=next(c['command'][:] for c in old['commands'] if '-c' in c['command'] and c['command'][c['command'].index('-o')+1]==str(oldobj))
    sdk=recipe[:recipe.index('-c')]
    def run(cmd,label):
        p=subprocess.run(cmd,capture_output=True);(d/(label+'.stderr')).write_bytes(p.stderr);commands.append(dict(command=cmd,exit_code=p.returncode,diagnostic_bytes=len(p.stderr)))
        assert not p.returncode and not p.stderr,(label,p.stderr.decode(errors='replace')[-6000:])
    obj=d/'camera_task.obj';run(sdk+['-c',str(native),'-o',str(obj)],'compile')
    ir=d/'native.ll';run(sdk+['-S','-emit-llvm',str(native),'-o',str(ir)],'llvm')
    assert not re.findall(r'\b(?:fadd|fsub|fmul|fdiv|frem|fcmp|fptosi|fptoui|sitofp|uitofp|fptrunc|fpext)\b',ir.read_text())
    prior_names={s['name'] for s in coff_symbols(oldobj) if s['section']>0}
    added={'jp_camera_create_owned','jp_camera_create_advertise_owned','jp_camera_task_owner','jp_camera_task_generation','jp_camera_task_kind'}
    assert prior_names|added=={s['name'] for s in coff_symbols(obj) if s['section']>0}
    bundle=d/'runtime-bundle';bundle.mkdir()
    for p in Path(b['frames_DLL']).parent.glob('*.dll'):
        if p.name!='jp_native_frames.dll':shutil.copy2(p,bundle/p.name)
    link[link.index(str(oldobj))]=str(obj);link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in sorted(added):link+=['-Xlinker','/export:'+n]
    rsp=d/'runtime-link.rsp';rsp.write_text('\n'.join(json.dumps(v) for v in link[1:]));run([link[0],'@'+str(rsp)],'link')
    for p,h in kept.items():assert sha(p)==h
    out=dict(status='ORIGINAL_CAMERA_WITH_NATIVE_OWNED_HANDLES_RUNTIME_PENDING',frames_DLL=str(bundle/'jp_native_frames.dll'),frames_DLL_sha256=sha(bundle/'jp_native_frames.dll'),
        baseline=str(base),baseline_receipt_sha256=sha(base/'verification.json'),prior_camera_build=str(prior),prior_camera_receipt_sha256=sha(prior/'verification.json'),
        authored_builder_sha256=sha(__file__),reused_qualified_source_sha256=sha(src),generated_source_sha256=sha(native),object_sha256=sha(obj),
        kept_objects_sha256={p:h for p,h in kept.items() if p!=str(oldobj)},replaced_objects_sha256={str(oldobj):kept[str(oldobj)]},
        additions=sorted(added),allocation_failure_guard=True,duplicate_owner_guard=True,stable_generation_handle=True,commands=commands,
        original_mode_callbacks_replaced=False,private_only=True,runtime_verified=False,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original camera task reuses its owner with checked allocation and generation handles.')

if __name__=='__main__':main()
