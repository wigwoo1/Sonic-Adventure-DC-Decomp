"""Connect original script actors to shared native motion/texture lifetimes."""
import argparse,copy,hashlib,json,shutil,subprocess
from pathlib import Path
from build_native_texture_runtime import function
from build_native_renderer_object_v3 import coff_symbols
from native_movie_plan import PIN


def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    ap=argparse.ArgumentParser()
    for name in ('workspace','baseline','output'):ap.add_argument('--'+name,type=Path,required=True)
    a=ap.parse_args();r,base,d=(getattr(a,n).resolve() for n in ('workspace','baseline','output'))
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure')
    b=json.loads((base/'build_verification.json').read_bytes());p=r/'outputs/sonic-adventure'
    for name in ('frames','motion'):assert sha(b[name+'_DLL'])==b[name+'_DLL_sha256']
    link=b['actor_capture_build']['command'][:];kept={s:sha(s) for s in link if s.endswith('.obj')}
    providers={}
    for obj in kept:
        for s in coff_symbols(Path(obj)):
            if s['section']>0:providers.setdefault(s['name'],[]).append(obj)
    for n in ('event_motions_clear','jp_character_textures_release','event_motions_add_action'):assert len(providers[n])==1,n
    names=('event_place_actor','event_place_task','event_kill_task','event_set_ang','event_set_flags',
           'event_set_offset','event_set_shadow','event_set_radius','event_play_action','event_play_motion','event_clear_motions')
    assert not set(names)&set(providers)
    u=r/'work/sonic-adventure/reshaped-sonic-adventure-review'
    original=subprocess.check_output(['git','-C',str(u),'show',PIN+':src/event/play.c'])
    assert original==(u/'src/event/play.c').read_bytes()
    bodies={n:function(original,n) for n in names}
    d.mkdir();bundle=d/'runtime-bundle';shutil.copytree(Path(b['frames_DLL']).parent,bundle)
    src=d/'external_script_actors.c'
    src.write_bytes(b'#include <ninja.h>\n#include "collision/collision.h"\n#include "event/event.h"\n#include "event/play.h"\n'
        b'#define event_play_action jp_original_event_play_action\n#define event_play_motion jp_original_event_play_motion\n'+b'\n'.join(bodies.values()))
    old_life=providers['event_motions_clear'][0];life_source=Path(old_life).with_name('external_lifecycle.c')
    life=life_source.read_bytes();needle=b'void event_motions_clear(struct task_work *work)';assert life.count(needle)==1
    life=life.replace(needle,b'void jp_original_event_motions_clear(struct task_work *work)')
    lifecycle=d/'external_lifecycle_assets.c';lifecycle.write_bytes(life)
    old_queue=providers['event_motions_add_action'][0]
    qcmd=b['event_queues_build']['compile_commands'][0][:];qsource=Path(qcmd[qcmd.index('-c')+1]);queue=qsource.read_bytes()
    # Redirect only the original allocation calls, after external prototypes.
    at=queue.index(b'void event_alloc(')
    queue=queue[:at]+b'void *jp_event_assets_queue_calloc(int,int);\n#define heap_calloc jp_event_assets_queue_calloc\n'+queue[at:]
    qsrc=d/'external_event_queues_assets.c';qsrc.write_bytes(queue)
    old_char=providers['jp_character_textures_release'][0]
    charcmd=next(x['command'][:] for x in b['commands'] if '-c' in x['command'] and Path(x['command'][-1]).resolve()==Path(old_char).resolve())
    charsrc=Path(charcmd[charcmd.index('-c')+1]);charinc=charsrc.with_name('character_textures_with_switch.inc');text=charinc.read_bytes()
    body=function(text,'jp_character_textures_release');anchor=b'    if(!character_owner.switch_call'
    assert body.count(anchor)==1
    changed=body.replace(anchor,b'''    uint32_t floor=jp_event_assets_texture_floor(character);
    if(floor&&character_users[character]<=(int)(floor+(!character_owner.switch_call&&character_owner.switching.owned_character==(int32_t)character)))return character_result(JP_CHARACTER_TEXTURE_BUSY,0);
'''+anchor);text=text.replace(body,changed)
    body=function(text,'jp_character_textures_release_all');anchor=b'    int rc=character_access();if(rc)return rc;';assert body.count(anchor)==1
    text=text.replace(body,body.replace(anchor,anchor+b'for(unsigned c=0;c<8;c++)if(jp_event_assets_texture_floor(c))return character_result(JP_CHARACTER_TEXTURE_BUSY,0);'))
    (d/charinc.name).write_bytes(text)
    character=d/'character_family_event_assets.c';character.write_bytes(b'#include "jp_native_event_assets.h"\n'+charsrc.read_bytes())
    old_ground=providers['jp_test_event_actor_scene'][0]
    groundcmd=next(c[:] for c in b['event_actor_build']['commands'] if '-c' in c and Path(c[c.index('-o')+1]).resolve()==Path(old_ground).resolve())
    ground_source=Path(groundcmd[groundcmd.index('-c')+1]);fixture=p/'native/test_native_event_actor.h'
    raw_fixture=fixture.read_bytes();scene=raw_fixture[raw_fixture.index(b'__declspec(dllexport) int jp_test_event_actor_scene('):]
    assert scene.count(b'__declspec(dllexport)')==1 and scene.rstrip().endswith(b'}')
    scene=scene.replace(b'jp_test_event_actor_scene(',b'jp_test_event_script_scene(',1)
    needle=b'    actor_world_begin(&state,sloped);njGetMatrix(&before);';assert scene.count(needle)==1
    scene=scene.replace(needle,b'    struct jp_event_asset_info initial_assets={0},held_assets={0};\n'+needle+b'\n    SCHECK(jp_event_assets_snapshot(&initial_assets)==0&&!initial_assets.status);')
    needle=b'event_motions_add_action(w,action,textures,.5f,EVENT_REPEAT,0);';assert scene.count(needle)==1
    scene=scene.replace(needle,b'event_play_action(task,action,textures,.5f,EVENT_REPEAT,0); SCHECK(jp_event_assets_snapshot(&held_assets)==0&&!held_assets.status&&held_assets.enqueues==initial_assets.enqueues+1&&held_assets.actors==initial_assets.actors+1&&held_assets.banks&&held_assets.textures);')
    needle=b'    return result;';assert scene.count(needle)==1
    scene=scene.replace(needle,b'    if(!result&&(jp_event_assets_snapshot(&held_assets)||held_assets.actors!=initial_assets.actors||held_assets.banks!=initial_assets.banks||held_assets.textures!=initial_assets.textures))result=__LINE__;\n'+needle)
    ground=d/'external_ground_script_actor.c';ground.write_bytes(ground_source.read_bytes()+b'\n#include "event/play.h"\n#include "jp_native_event_assets.h"\n'+scene)
    sdk=qcmd[:qcmd.index('-c')];commands=[];objects=[]
    sources=(src,lifecycle,qsrc,character,p/'native/jp_native_event_assets.c',p/'native/test_native_event_assets.c',ground)
    for source in sources:
        obj=d/(source.stem+'.obj')
        if source==ground:
            cmd=groundcmd[:];cmd[cmd.index('-c')+1]=str(source);cmd[cmd.index('-o')+1]=str(obj)
        else:
            cmd=charcmd[:charcmd.index('-c')] if source==character else sdk[:]
            cmd+=['-Wno-missing-braces','-c',str(source),'-o',str(obj)]
        run=subprocess.run(cmd,capture_output=True);(d/(source.stem+'.log')).write_bytes(run.stdout+run.stderr)
        assert run.returncode==0 and not run.stdout and not run.stderr,(source.name,run.stderr.decode(errors='replace'))
        commands.append(cmd);objects.append(obj)
    for old,new in ((old_life,objects[1]),(old_queue,objects[2]),(old_char,objects[3]),(old_ground,objects[6])):
        assert link.count(old)==1;link[link.index(old)]=str(new)
    for obj in (objects[0],objects[4],objects[5]):link.insert(link.index('-o'),str(obj))
    motionlibs=[x for x in link if x.endswith('.lib') and Path(x).name=='jp_native_motion_data.lib'];assert len(motionlibs)==1
    current_lib=Path(b['motion_DLL']).with_suffix('.lib');assert current_lib.exists()
    link[link.index(motionlibs[0])]=str(current_lib)
    link[link.index('-o')+1]=str(bundle/'jp_native_frames.dll')
    for n in names:link+=['-Xlinker','/export:'+n]
    link+=['-Xlinker','/export:jp_test_event_script_scene']
    # The inherited recipe repeats three data exports without their DATA tag.
    # Preserve each original DATA export and remove only its redundant option.
    for n in ('_nj_vertex_buf_','_nj_calc_polygon_','_nj_draw_polygon_'):
        redundant='/export:'+n;assert link.count(redundant)==1 and link.count(redundant+',DATA')==1
        at=link.index(redundant);assert link[at-1]=='-Xlinker';del link[at-1:at+1]
    rsp=d/'link.rsp';rsp.write_text('\n'.join(json.dumps(x) for x in link[1:]))
    run=subprocess.run([link[0],'@'+str(rsp)],capture_output=True);(d/'link.log').write_bytes(run.stdout+run.stderr)
    assert run.returncode==0 and not run.stdout and not run.stderr,run.stderr.decode(errors='replace')
    for path,h in kept.items():assert sha(path)==h,path
    out=copy.deepcopy(b)
    for k,v in b.items():
        if isinstance(v,str) and v.endswith('.dll') and (bundle/Path(v).name).exists():
            out[k]=str(bundle/Path(v).name);out[k+'_sha256']=sha(out[k])
    authored=[p/'native'/n for n in ('jp_native_event_assets.c','jp_native_event_assets.h','test_native_event_assets.c')]+[Path(__file__).resolve()]
    authored += [p/'jp_port_tools'/n for n in ('verify_native_event_assets.py','verify_native_menu_entry.py','verify_native_event_actor.py')]
    out['authored_source_sha256'].update({n.relative_to(r).as_posix():sha(n) for n in authored})
    out['event_assets_build']=dict(command=link,commands=commands,private_only=True,runtime_verified=False,
        baseline_sha256=sha(base/'build_verification.json'),pinned_original_play_source_sha256=hashlib.sha256(original).hexdigest(),
        original_bodies_sha256={n:hashlib.sha256(v).hexdigest() for n,v in bodies.items()},
        previous_sources_sha256={str(n):sha(n) for n in (life_source,qsource,charsrc,charinc,ground_source,fixture)},
        previous_link_objects_sha256=kept,changed_object_providers=[old_life,old_queue,old_char,old_ground],
        generated_source_sha256={n.name:sha(n) for n in (src,lifecycle,qsrc,character,d/charinc.name,ground)})
    (d/'build_verification.json').write_text(json.dumps(out,indent=2)+'\n')
    print('Eleven original script actor helpers linked with shared motion/texture leases and original queue cleanup.',flush=True)


if __name__=='__main__':main()
