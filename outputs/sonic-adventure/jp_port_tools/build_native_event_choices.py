"""Link original interactive choices into the native dialogue bundle."""
import argparse,copy,hashlib,json,re,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from native_movie_plan import PIN

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','baseline','output'):ap.add_argument('--'+n,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review'
    def pinned(p):
        raw=subprocess.check_output(['git','-C',str(u),'show',PIN+':'+p]);assert raw==(u/p).read_bytes();return raw
    util=pinned('src/system/util.c');play=pinned('src/event/play.c')
    names=['bitmap_alloc','bitmap_free','choice_destroy','choice_run','bitmap_choose_lines','bitmap_choose']
    bodies={n:function(util,n) for n in names};bodies['event_message_choose']=function(play,'event_message_choose')
    fontcmd=b['bitmap_font_build']['compile_command'];fontsource=Path(fontcmd[fontcmd.index('-c')+1]);oldobj=fontcmd[fontcmd.index('-o')+1]
    assert sha(fontsource)==b['bitmap_font_build']['generated_sha256']
    defines=re.findall(rb'^#define (?:WINDOW_X|WINDOW_WIDTH|CHOICE_Y|CHOICE_LINE|CHOICE_TEXTURE|LETTER_SPACING|LINE_SPACING|INK_WHITE) [^\r\n]+',util,re.M)
    choice=re.search(rb'struct choice \{.*?\n\};',util,re.S).group();event=re.search(rb'struct event_thread \{.*?\n\};',play,re.S).group()
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    src=d/'external_font_choices.c';src.write_bytes(fontsource.read_bytes()+b'\n#include <string.h>\n#include "main.h"\n#include "hud/hud.h"\n#include "system/pad.h"\n#include "system/util.h"\n#include "system/thread.h"\n#include "event/play.h"\n'+b'\n'.join(defines)+b'\n'+choice+b'\n'+event+b'\n'+b'\n'.join(bodies.values()))
    obj=d/'font_choices.obj';cmd=fontcmd[:];cmd[cmd.index('-c')+1]=str(src);cmd[cmd.index('-o')+1]=str(obj)
    run=subprocess.run(cmd,capture_output=True);(d/'compile.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    fixture=r/'outputs/sonic-adventure/native/test_native_choice_parent.c';fixture_obj=d/'choice_parent.obj'
    fixture_cmd=cmd[:];fixture_cmd[fixture_cmd.index('-c')+1]=str(fixture);fixture_cmd[fixture_cmd.index('-o')+1]=str(fixture_obj)
    run=subprocess.run(fixture_cmd,capture_output=True);(d/'fixture.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    link=b['event_dialogue_build']['command'][:];link.insert(link.index('-o'),str(fixture_obj));assert link.count(oldobj)==1;link[link.index(oldobj)]=str(obj);link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in ['bitmap_alloc','bitmap_free','bitmap_choose_lines','bitmap_choose','event_message_choose','jp_test_choice_parent_start','jp_test_choice_parent_phase','jp_test_choice_parent_result']:link+=['-Xlinker','/export:'+n]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]))
    run=subprocess.run([link[0],'@'+str(rsp)],capture_output=True);(d/'link.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['event_choices_build']=dict(command=link,compile_command=cmd,generated_sha256=sha(src),original_bodies_sha256={n:hashlib.sha256(body).hexdigest() for n,body in bodies.items()},fixture_sha256=sha(fixture),fixture_compile_command=fixture_cmd,private_only=True,runtime_verified=False)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original choice child threads and event choice API linked without duplicate font ownership.')
if __name__=='__main__':main()
