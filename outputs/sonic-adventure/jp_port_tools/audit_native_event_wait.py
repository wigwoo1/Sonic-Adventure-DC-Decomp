"""Compile original event waiting with GCC skip behavior; inventory native links."""
import argparse,hashlib,json,re,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols
from native_movie_plan import PIN

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    ap.add_argument('--with-history',action='store_true')
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review';inputs={}
    def pinned(path):
        raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+path]);assert raw==(u/path).read_bytes()
        inputs[path]=hashlib.sha256(raw).hexdigest();return raw
    play=pinned('src/event/play.c');skip=pinned('gcc/src/event/skip.c');player=pinned('src/player/player.c')
    header=play[:play.index(b'/* where an event')]
    struct=re.search(rb'struct event_thread \{.*?\n\};',play,re.S).group()
    data=re.search(rb'^static Sint8 dat_8c751dfe;',play,re.M).group()
    source_bytes=header+b'\n'+struct+b'\n'+data+b'\nextern Bool event_skipping;\nint skip_owed;\nint skip_wait(int left);\n#define RUN_REACH 1.0F\n'+function(skip,'skip_wait')+b'\n'+function(play,'event_set_pos')+b'\n'+function(player,'player_get_task')+b'\n#define GCC 1\n'+function(play,'event_wait')
    if a.with_history:
        definitions=re.findall(rb'^\w+ player_history_(?:index|pos|ang)\[[^;]+;',player,re.M)
        assert len(definitions)==3
        definitions.append(re.search(rb'^struct task_work \*player_work\[[^;]+;',player,re.M).group())
        source_bytes+=b'\n#undef GCC\n'+b'\n'.join(definitions)+b'\n'+function(player,'player_get_history')+b'\n'+function(player,'player_set_history')
    d.mkdir();src=d/'external_event_wait.c';src.write_bytes(source_bytes);obj=d/'event_wait.obj'
    cmd=b['bitmap_draw_build']['selector_compile_command'][:];cmd[cmd.index('-c')+1]=str(src);cmd[cmd.index('-o')+1]=str(obj)
    run=subprocess.run(cmd,capture_output=True);(d/'compile.log').write_bytes(run.stdout+run.stderr)
    assert run.returncode==0,(run.stdout+run.stderr).decode()
    refs=sorted({x['name'] for x in coff_symbols(obj) if x['section']==0 and x['value']==0 and x['name']})
    link=b['bitmap_draw_build']['command'][:];link.insert(link.index('-o'),str(obj));link[link.index('-o')+1]=str(d/'candidate.dll')
    for n in ('event_wait','skip_wait','event_set_pos','player_get_task'):link+=['-Xlinker','/export:'+n]
    if a.with_history:
        for n in ('player_get_history','player_set_history','player_work','player_history_index','player_history_pos','player_history_ang','skip_owed'):link+=['-Xlinker','/export:'+n]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]))
    run=subprocess.run([link[0],'@'+str(rsp)],capture_output=True);(d/'link.log').write_bytes(run.stdout+run.stderr)
    result=dict(status='event_wait_skip_dependencies_compiled',pinned_revision=PIN,source_sha256=inputs,generated_sha256=sha(src),object_sha256=sha(obj),compile_command=cmd,undefined_symbols=refs,link_command=link,link_exit_code=run.returncode,link_diagnostics=(run.stdout+run.stderr).decode(),runtime_verified=False,overall_completion_percent=10)
    (d/'inventory.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(dict(undefined_symbols=refs,link_exit_code=run.returncode,diagnostics=result['link_diagnostics'])))
if __name__=='__main__':main()
