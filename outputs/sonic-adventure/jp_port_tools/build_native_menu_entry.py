"""Integrate original menu entry with current shared frame and presentation owners.
Generated external source and combined native libraries remain private.
"""
import argparse,copy,hashlib,json,re,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from native_movie_plan import PIN

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def external_sources(upstream):
 inputs={}
 def pinned(relative):
  raw=(upstream/relative).read_bytes()
  if raw!=subprocess.check_output(['git','-C',str(upstream),'show',PIN+':'+relative]):
   raise ValueError('External input differs from pinned revision: '+relative)
  inputs[relative]=hashlib.sha256(raw).hexdigest()
  return raw
 demo=pinned('src/progress/demo.c'); stage=pinned('src/stage/stage.c')
 declaration,=re.findall(rb'^int demo_event_ended = 0;',demo,re.M)
 hud,=re.findall(rb'^Sint8 hud_hidden;',stage,re.M)
 prefix=b'\n'.join(re.findall(rb'^#include [^\r\n]+\.h[">]',demo,re.M))
 menu=prefix+b'\n'+declaration+b'\n'+hud+b'\n'+function(demo,'menu_begin')
 progress=pinned('src/progress/progress.c')
 flag,=re.findall(rb'^static Bool story_enabled = TRUE;',progress,re.M)
 story=b'#include <ninja.h>\n'+flag+b'\n'+b'\n'.join(
  b'__declspec(dllexport) '+function(progress,n) for n in ('story_enable','story_disable','story_is_enabled'))
 download=pinned('src/object/download.c'); parts=[]
 for n in ['COUNTED_ITEMS','RING_COST']:
  value,=re.findall(rb'^#define '+n.encode()+rb'[^\r\n]*',download,re.M);parts.append(value)
 state,=re.findall(rb'enum mission_state \{.*?\};',download,re.S);parts.append(state)
 for n in ['mission_state','mission_time','mission_limit','items_needed','mission_kept','item_ring_cost','items_taken']:
  value,=re.findall(rb'^static [^;\r\n]*\b'+n.encode()+rb'[^;\r\n]*;',download,re.M);parts.append(value)
 parts.append(function(download,'download_reset'))
 return {'external_menu_begin.c':menu,'external_story_switch.c':story,
         'external_download_reset.c':b'\n'.join(parts)},inputs
def build(r,u,base,d):
 r,u,base,d=[p.resolve() for p in (r,u,base,d)]
 assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
 b=json.loads((base/'build_verification.json').read_text()); prior=json.loads((r/'outputs/sonic-adventure/analysis/jp_native_menu_entry_frontier.json').read_text())
 sources,input_hashes=external_sources(u)
 assert sha(b['frames_DLL'])==b['frames_DLL_sha256']
 current_present=sha(b['present_DLL']); commands=[]
 def visit(v):
  if isinstance(v,dict):
   c=v.get('command',[])
   if isinstance(c,list) and '-o' in c and str(c[-1]).endswith('jp_native_present.dll') and Path(c[-1]).is_file() and sha(c[-1])==current_present: commands.append(c)
   for x in v.values(): visit(x)
  elif isinstance(v,list):
   for x in v: visit(x)
 visit(b); assert commands
 d.mkdir(); log=[]
 def run(c):
  response=d/('command-'+str(len(log))+'.rsp')
  # Clang uses GNU response-file escaping here, not CreateProcess quoting.
  # Quote every argument and escape backslashes, including paths without spaces.
  response.write_text('\n'.join(json.dumps(arg) for arg in c[1:]),encoding='utf-8')
  subprocess.run([c[0],'@'+str(response)],check=True);log.append(c)
 present=d/'jp_native_present.dll';cmd=list(commands[0]);cmd[-1]=str(present);cmd+=['-Xlinker','/export:draw_off,DATA'];run(cmd)
 includes=d/'include/system';includes.mkdir(parents=True)
 raw=(u/'src/system/timer.h').read_bytes();assert raw==subprocess.check_output(['git','-C',str(u),'show',PIN+':src/system/timer.h'])
 assert raw.count(b'extern Bool draw_off;')==1
 (includes/'timer.h').write_bytes(raw.replace(b'extern Bool draw_off;',b'extern __declspec(dllimport) Bool draw_off;'))
 for name,data in sources.items():(d/name).write_bytes(data)
 source=d/'external_menu_begin.c'
 common=prior['compile_command'][:prior['compile_command'].index('-c')]; common.insert(1,'-I'+str(d/'include'))
 obj=d/'menu_begin.obj';run(common+['-c',str(source),'-o',str(obj)])
 story=d/'story_switch.obj';run(common+['-c',str(d/'external_story_switch.c'),'-o',str(story)])
 mission_source=d/'external_download_reset.c'
 mission_obj=d/'download_reset.obj';run([common[0],'--target=x86_64-pc-windows-msvc','-std=c17','-O2','-c',str(mission_source),'-o',str(mission_obj)])
 cmd=list(b['current_upload_rebuild']['link_command']);frame=d/'jp_native_frames.dll';cmd[cmd.index('-o')+1]=str(frame)
 cmd+=[str(obj),str(story),str(mission_obj),str(d/'jp_native_present.lib')]
 for name in ['fade_set_cover','stage_set_stage_act']:
  providers=prior['providers'][name]
  assert len(providers)==1
  provider=Path(providers[0]);assert sha(provider)==prior['provider_sha256'][str(provider)]
  cmd.append(str(provider.with_suffix('.lib')))
 for n in ['menu_begin','story_enable','story_disable','story_is_enabled','download_reset']:cmd+=['-Wl,/export:'+n]
 for n in ['demo_event_ended','hud_hidden']:cmd+=['-Xlinker','/export:'+n+',DATA']
 run(cmd)
 out=copy.deepcopy(b);out.update(frames_DLL=str(frame),frames_DLL_sha256=sha(frame),present_DLL=str(present),present_DLL_sha256=sha(present),menu_entry_build_commands=log,menu_entry_runtime_verified=False,menu_entry_builder_sha256=sha(__file__),menu_entry_external_input_sha256=input_hashes,menu_entry_generated_sha256={n:sha(d/n) for n in sources})
 (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n')
 return dict(frames_DLL=str(frame),frames_DLL_sha256=sha(frame),present_DLL=str(present),present_DLL_sha256=sha(present),commands=log,runtime_verified=False,playable=False,overall_completion_percent=10)
if __name__=='__main__':
 ap=argparse.ArgumentParser()
 for n in ['workspace','upstream','baseline','output','report']:ap.add_argument('--'+n,type=Path,required=True)
 a=ap.parse_args();v=build(a.workspace,a.upstream,a.baseline,a.output)
 with a.report.open('x') as f:json.dump(v,f,indent=2);f.write('\n')
 print('Original menu entry linked with existing presentation draw_off owner.')
