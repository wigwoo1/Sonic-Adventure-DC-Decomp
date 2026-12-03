"""Typed call/global closure for the real polygon sweep/collection family.

This is a source audit, not a native compile/runtime qualification. Private
preprocessed upstream source and Clang AST stay under the requested work path.
"""
import argparse,hashlib,json,subprocess
from pathlib import Path
from build_native_renderer_object_v3 import coff_symbols
from native_movie_plan import PIN

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','inputs','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';source=u/'src/collision/polygon.c'
    assert source.read_bytes()==subprocess.check_output(['git','-C',str(u),'show',PIN+':src/collision/polygon.c'])
    proof=json.loads((a.inputs/'verification.json').read_bytes());assert proof['source_sha256']==sha(source)
    for n,h in proof['files_sha256'].items():assert sha(a.inputs/n)==h
    d.mkdir();sdk=b['event_queues_build']['compile_commands'][0];sdk=sdk[:sdk.index('-c')];sdk+=['-Wno-error','-I'+str(a.inputs.resolve()/'include')]
    commands=[]
    def run(cmd,label):
        x=subprocess.run(cmd,capture_output=True);(d/(label+'.log')).write_bytes(x.stderr);commands.append(cmd)
        assert not x.returncode,(label,x.stderr.decode(errors='replace')[-5000:]);return x.stdout
    flat=d/'polygon_flat.c';flat.write_bytes(run(sdk+['-E','-P',str(source)],'preprocess'))
    tree=json.loads(run(sdk+['-Xclang','-ast-dump=json','-fsyntax-only',str(flat)],'ast'))
    functions={n['name']:n for n in tree['inner'] if n.get('kind')=='FunctionDecl' and any(c.get('kind')=='CompoundStmt' for c in n.get('inner',[]))}
    globals={n['name']:n for n in tree['inner'] if n.get('kind')=='VarDecl'}
    def references(node):
        calls=set();state=set()
        def visit(n):
            if n.get('kind')=='DeclRefExpr':
                v=n.get('referencedDecl',{});name=v.get('name')
                if v.get('kind')=='FunctionDecl':calls.add(name)
                if v.get('kind')=='VarDecl' and name in globals:state.add(name)
            for c in n.get('inner',[]):visit(c)
        for c in node['inner']:
            if c.get('kind')=='CompoundStmt':visit(c)
        return calls,state
    roots=['polygon_collect_near','polygon_sweep'];todo=roots[:];closure={};external=set();state=set()
    while todo:
        name=todo.pop()
        if name in closure:continue
        calls,variables=references(functions[name]);state|=variables
        closure[name]=dict(calls=sorted(calls),globals=sorted(variables),storage=functions[name].get('storageClass','external'))
        for n in calls:
            if n in functions:todo.append(n)
            else:external.add(n)
    link=b['sdk_inner_product_build']['command'];providers={}
    for p in link:
        if p.endswith('.obj'):
            for s in coff_symbols(Path(p)):
                if s['section']>0:providers.setdefault(s['name'],[]).append(p)
    result=dict(status='TYPED_DEPENDENCY_AUDIT_ONLY',upstream_commit=PIN,original_polygon_source_sha256=sha(source),
        baseline_metadata_sha256=sha(base/'build_verification.json'),inputs_metadata_sha256=sha(a.inputs/'verification.json'),roots=roots,functions=closure,
        external_calls=sorted(external),globals={n:dict(type=globals[n]['type'],storage=globals[n].get('storageClass','external'),current_object_providers=providers.get(n,[])) for n in sorted(state)},
        existing_height_provider=providers.get('polygon_find_heights',[]),
        current_external_call_object_providers={n:providers[n] for n in sorted(external) if n in providers},
        commands=commands,flattened_source_sha256=sha(flat),diagnostic_log_sha256=sha(d/'ast.log'),
        diagnostics_present=bool((d/'ast.log').stat().st_size),authored_source_sha256=sha(__file__),
        GCC_repair_branches_selected=False,source_variant='Original Clang-visible source, before native adaptation',
        native_polygon_family_compiled=False,runtime_verified=False,private_only=True,playable=False,overall_completion_percent=10)
    (d/'verification.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(closure_functions=len(closure),globals=sorted(state),external_calls=sorted(external))))

if __name__=='__main__':main()
