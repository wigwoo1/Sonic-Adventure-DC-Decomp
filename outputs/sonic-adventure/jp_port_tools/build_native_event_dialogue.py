"""Integrate original event messages with native-width bitmap storage alignment."""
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
    names=['bitmap_init','bitmap_init_window','bitmap_release','bitmap_queue']
    messages=['event_message_show','event_message_close','event_message_clear','event_message_wait']
    originals={n:function(util,n) for n in names};originals.update({n:function(play,n) for n in messages})
    init=originals['bitmap_init'];assert init.count(b'(int)memory')==2
    init=init.replace(b'(int)memory',b'(__UINTPTR_TYPE__)memory').replace(b'& ~31',b'& ~(__UINTPTR_TYPE__)31')
    constants=re.findall(rb'^#define (?:WINDOW_X|WINDOW_WIDTH|MESSAGE_Y|MESSAGE_HEIGHT|MESSAGE_TEXTURE|MESSAGE_TEXTURE_PIXELS|LETTER_SPACING|LINE_SPACING|INK_WHITE) [^\r\n]+',util,re.M)
    memory=re.search(rb'Uint16 message_window_memory\[MESSAGE_TEXTURE_PIXELS \+ 16\]\s+__attribute__\(\(aligned\(32\)\)\);',util).group()
    structure=re.search(rb'struct event_thread \{.*?\n\};',play,re.S).group()
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    src=d/'external_event_dialogue.c';src.write_bytes(b'#include "system/bitmap.h"\n#include "system/thread.h"\n#include "event/play.h"\n#include "hud/hud.h"\nextern Bool event_skipping;\n'+b'\n'.join(constants)+b'\n'+memory+b'\n'+structure+b'\n'+init+b'\n'+b'\n'.join(originals[n] for n in names[1:])+b'\n#define GCC 1\n'+b'\n'.join(originals[n] for n in messages))
    obj=d/'event_dialogue.obj';cmd=b['bitmap_font_build']['compile_command'][:];cmd[cmd.index('-c')+1]=str(src);cmd[cmd.index('-o')+1]=str(obj)
    run=subprocess.run(cmd,capture_output=True);(d/'compile.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    fixture=r/'outputs/sonic-adventure/native/test_native_event_dialogue.c';fixture_obj=d/'test_event_dialogue.obj'
    fixture_cmd=cmd[:];fixture_cmd[fixture_cmd.index('-c')+1]=str(fixture);fixture_cmd[fixture_cmd.index('-o')+1]=str(fixture_obj)
    run=subprocess.run(fixture_cmd,capture_output=True);(d/'fixture.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    link=b['bitmap_font_build']['command'][:];link.insert(link.index('-o'),str(fixture_obj));link.insert(link.index('-o'),str(obj));link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in names+messages+['message_window_memory','jp_test_event_dialogue_start','jp_test_event_dialogue_phase','jp_test_event_dialogue_released','jp_test_event_timed_start']:link+=['-Xlinker','/export:'+n]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]))
    run=subprocess.run([link[0],'@'+str(rsp)],capture_output=True);(d/'link.log').write_bytes(run.stdout+run.stderr);assert run.returncode==0,(run.stdout+run.stderr).decode()
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    out['event_dialogue_build']=dict(command=link,compile_command=cmd,generated_sha256=sha(src),original_bodies_sha256={n:hashlib.sha256(body).hexdigest() for n,body in originals.items()},fixture_sha256=sha(fixture),fixture_compile_command=fixture_cmd,adaptation='bitmap_init aligns full-width native addresses; original 32-bit cast replaced',private_only=True,runtime_verified=False)
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n');print('Original event messages linked with native-safe window alignment.')
if __name__=='__main__':main()
