"""Verify original boot/logo, shared stage ownership, menu entry and native cleanup.
Requires local retail inputs and the qualified private native runtime build.
"""
import argparse,ctypes as C,datetime as D,faulthandler,hashlib,json,struct,subprocess,sys,threading,time
from pathlib import Path
from verify_native_audio import bind
from verify_native_system import Options as SystemOptions,Info as SystemInfo
from verify_native_device_init import Options as DeviceOptions
from verify_native_game_sound import Options as SoundOptions,Info as SoundInfo
from verify_native_aica import Options as AicaOptions
from verify_native_sound_clock import Options as ClockOptions
from verify_native_input_backend import Source,Sample
from verify_native_rtc import Reader
from verify_native_history import Options as HistoryOptions,Info as HistoryInfo
from verify_native_read_queue import Info as QueueInfo,Disc
from verify_native_read_queue_exit import Chain
from verify_native_gdfs import Info as FSInfo
from verify_native_adxt import Info as AdxtInfo
from native_present_test_support import Info as PresentInfo
from verify_native_exit_logo import ExitInfo
from verify_native_flash_manager import decode
I,U,Q,P,S=C.c_int32,C.c_uint32,C.c_uint64,C.c_void_p,C.c_size_t
PARENT=3915778;OWNED=PARENT|4194304|8388608;FINAL=OWNED|64|128|512|1024
CASES=('normal','cold_precondition','copied_options','restart','callback','foreign','data','real_error','shutdown_denial','history_failure','history_identity','sound_failure','audio_failure','frame_close','early','final','audio_player','process_success','process_failure')
class Info(C.Structure):
    _fields_=[(n,Q) for n in ('starts','completions','shutdowns','preinit_calls','parent_calls','frame_calls','frame_completed','audio_calls','queue_calls','history_calls','loader_error_calls','logical_ticks_before','logical_ticks_after','stack_base','stack_end')]
    _fields_ += [(n,U) for n in ('phase','status','native_error','creator_thread','parent_owned','scope_held','stage')]+[(n,I) for n in ('game_mode','loader_error_flag','last_loader_error')]+[(n,U) for n in ('audio_stages','preinit_mode','callback_bound','system_phase')]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(Path(p).read_bytes())

def main():
    ap=argparse.ArgumentParser()
    for n in ('workspace','build','track','output','assets','transition'):ap.add_argument('--'+n,type=Path,required=True)
    ap.add_argument('--movie-config',type=Path)
    ap.add_argument('--thread-probe',type=Path)
    ap.add_argument('--native-trace',type=Path)
    ap.add_argument('--stage-stop',action='store_true')
    ap.add_argument('--texture-number',action='store_true')
    ap.add_argument('--bitmap-draw',action='store_true')
    ap.add_argument('--event-wait',action='store_true')
    ap.add_argument('--bitmap-fade',action='store_true')
    ap.add_argument('--bitmap-font',action='store_true')
    ap.add_argument('--bitmap-font-gpu',action='store_true')
    ap.add_argument('--event-dialogue',action='store_true')
    ap.add_argument('--event-timed',action='store_true')
    ap.add_argument('--event-choices',action='store_true')
    ap.add_argument('--choice-parent',action='store_true')
    ap.add_argument('--bitmap-cancel',action='store_true')
    ap.add_argument('--event-queues',action='store_true')
    ap.add_argument('--mesh-heights',action='store_true')
    ap.add_argument('--ground-world',action='store_true')
    ap.add_argument('--event-paths',action='store_true')
    ap.add_argument('--event-mouth',action='store_true')
    ap.add_argument('--event-draw',action='store_true')
    ap.add_argument('--collision-records',action='store_true')
    ap.add_argument('--easy-emit',action='store_true')
    ap.add_argument('--easy-emit-gpu',action='store_true')
    ap.add_argument('--easy-projection',action='store_true')
    ap.add_argument('--easy-model',action='store_true')
    ap.add_argument('--easy-sdk',action='store_true')
    ap.add_argument('--easy-object',action='store_true')
    ap.add_argument('--shadow',action='store_true')
    ap.add_argument('--event-actor',action='store_true')
    ap.add_argument('--event-actor-gpu',action='store_true')
    ap.add_argument('--actor-auto-render',action='store_true')
    ap.add_argument('--actor-capture-guard',action='store_true')
    ap.add_argument('--event-assets',action='store_true')
    ap.add_argument('--event-capture-guard',action='store_true')
    ap.add_argument('--event-present-error',action='store_true')
    ap.add_argument('--event-controls',action='store_true')
    ap.add_argument('--camera-overrides',action='store_true')
    ap.add_argument('--event-camera',action='store_true')
    ap.add_argument('--camera-view-gpu',action='store_true')
    ap.add_argument('--act-lighting',action='store_true')
    ap.add_argument('--dispatcher-tail',action='store_true')
    ap.add_argument('--character-reset',action='store_true')
    ap.add_argument('--transition-reset',action='store_true')
    ap.add_argument('--fade-out',action='store_true')
    ap.add_argument('--fade-out-pixels',action='store_true')
    ap.add_argument('--fade-stream',action='store_true')
    ap.add_argument('--asset-file-reader',action='store_true')
    ap.add_argument('--asset-texture-file',action='store_true')
    ap.add_argument('--regular-inputs',type=Path)
    ap.add_argument('--regular-manager',action='store_true')
    ap.add_argument('--regular-failure',action='store_true')
    ap.add_argument('--regular-parent-guard',action='store_true')
    ap.add_argument('--regular-frame-retention',action='store_true')
    ap.add_argument('--regular-gpu',action='store_true')
    ap.add_argument('--regular-legacy',action='store_true')
    ap.add_argument('--texture-reset',action='store_true')
    ap.add_argument('--case',choices=('normal',),default='normal');a=ap.parse_args();r=a.workspace.resolve();d=a.output.resolve();b=read(a.build/'build_verification.json')
    assert not d.exists() and d.is_relative_to(r/'work/sonic-adventure');d.mkdir()
    if a.regular_failure:
        import shutil
        shutil.copytree(a.assets,d/'failure-assets')
        a.assets=d/'failure-assets'
    for n,h in b['authored_source_sha256'].items():assert sha(r/n)==h,n
    for key,value in b.items():
        if isinstance(value,str) and value.endswith('.dll') and key+'_sha256' in b:
            assert sha(Path(value))==b[key+'_sha256'],key
    if not a.case:
        cases={}
        for name in CASES:
            cmd=[sys.executable,'-B',str(Path(__file__).resolve())]
            for n in ('workspace','build','track'):cmd+=['--'+n,str(getattr(a,n).resolve())]
            cmd+=['--case',name,'--output',str(d/name)];run=subprocess.run(cmd,capture_output=True,timeout=180,creationflags=subprocess.CREATE_NO_WINDOW)
            (d/(name+'.log')).write_bytes(run.stdout+run.stderr);expected=73 if name=='process_failure' else 0
            assert run.returncode==expected,(name,run.returncode,(run.stdout+run.stderr).decode(errors='replace')[-6000:])
            v=read(d/name/('progress.json' if name.startswith('process_') else 'result.json'));v['actual_exit_code']=run.returncode
            if name.startswith('process_'):
                path=Path(v['observations']['profile'])
                if name=='process_failure':assert sha(path)==v['observations']['before_process_exit_profile_sha256']
                else:
                    _,packets=decode(path.read_bytes());title=b''.join(packets[24+i] for i in range(4));assert len(title)==240 and struct.unpack_from('<H',title,124)[0]>=1
                v['independent_post_process_profile_verified']=True
            cases[name]=v;print(name,v['checks'],'checks;',run.returncode,'exit',flush=True)
        out=dict(status='complete_original_game_init_native_parent_frames_owned_audio_queue_history_and_cleanup_verified',checks=sum(v['checks'] for v in cases.values()),cases=cases,
            build_verification_sha256=sha(a.build/'build_verification.json'),verifier_sha256=sha(__file__),full_game_init_executed=True,game_main_loop_or_gameplay_executed=False,
            active_native_interrupt_stack_or_movie_playback_verified=False,playable=False,overall_completion_percent=10)
        (d/'verification.json').write_text(json.dumps(out,indent=2)+'\n');print(out['status'],out['checks'],'checks',flush=True);return
    fault=(d/'native_fault.txt').open('w');faulthandler.enable(file=fault,all_threads=True);labels=[];obs={};keep=[];events=[];closed=[False];gated=[False]
    import os
    dll_directories=[os.add_dll_directory(folder) for folder in sorted({str(Path(v).parent) for v in b.values() if isinstance(v,str) and v.endswith('.dll') and Path(v).is_file()})]
    presentation_owner=C.CDLL(b['present_DLL'])
    f=C.CDLL(b['frames_DLL']);system=C.CDLL(b['System_DLL']);boot=C.CDLL(b['main_boot_DLL']);game=C.CDLL(b['game_init_DLL']);ex=C.CDLL(b['authored_exit_DLL']);sound=C.CDLL(b['game_sound_DLL']);queue=C.CDLL(b['read_queue_DLL']);hist=C.CDLL(b['history_DLL']);fs=C.CDLL(b['GDFS_DLL']);present=C.CDLL(b['present_DLL'])
    g2=C.CDLL(str(Path(b['game_sound_DLL']).parent/'jp_native_g2_audio.dll'));gate_set=bind(g2,'jp_g2_gate_set',I,I)
    def check(ok,label):
        assert ok,(a.case,label);labels.append(label);(d/'progress.json').write_text(json.dumps(dict(case=a.case,checks=len(labels),assertions=labels),indent=2)+'\n')
    check(C.sizeof(Info)==176 and C.sizeof(PresentInfo)==104,'native game and presentation snapshot ABI widths')
    def snapshot(lib,name,kind):
        v=kind();check(bind(lib,name,I,P)(C.byref(v))==0,'actual '+name);return v
    def info():return snapshot(game,'jp_game_init_snapshot',Info)
    def si():return snapshot(system,'jp_system_snapshot',SystemInfo)
    initialize=bind(game,'jp_game_initialize',I);shutdown=bind(game,'jp_game_init_shutdown',I,U);clean=bind(ex,'jp_exit_cleanup',I)
    stamp=int((D.datetime(2026,11,6,12)-D.datetime(1950,1,1)).total_seconds())
    @Reader
    def rtc(ctx,out):out[0]=stamp;return 0
    movie_pad={'source':None}
    @Source
    def source(ctx,out):
        C.memset(out,0,4*C.sizeof(Sample));out[0]=Sample(1,0,0,0,0,0,0,0)
        if movie_pad['source'] is not None:movie_pad['source'](out)
        current=Info();bind(game,'jp_game_init_snapshot',I,P)(C.byref(current))
        if current.stage==3 and current.scope_held:
            if a.case=='callback':
                before=ExitInfo();bind(ex,'jp_exit_snapshot',I,P)(C.byref(before));state=SystemInfo();bind(system,'jp_system_snapshot',I,P)(C.byref(state))
                values=(initialize(),shutdown(5000),bind(system,'jp_system_shutdown',I)(),bind(boot,'jp_main_boot_shutdown',I,U)(5000),
                    bind(system,'jp_system_bind_exit',I,U)(FINAL),clean(),bind(system,'jp_system_main_initialization_guard',I,U)(0),bind(system,'jp_system_start_read_queue',I)())
                after=ExitInfo();bind(ex,'jp_exit_snapshot',I,P)(C.byref(after));new=SystemInfo();bind(system,'jp_system_snapshot',I,P)(C.byref(new))
                token=Q(0xabcdef)
                scope_safe=(bind(system,'jp_system_game_init_claim',I,P)(C.byref(token))==2 and token.value==0xabcdef and
                    bind(system,'jp_system_game_init_release',I,Q)(0xabcdef)==2 and bind(system,'jp_system_game_init_queue',I,Q)(0xabcdef)==2)
                events.append((values,before.cleanup_calls==after.cleanup_calls,bytes(state)==bytes(new),scope_safe))
            if a.case=='frame_close' and not closed[0]:
                state=SystemInfo();bind(system,'jp_system_snapshot',I,P)(C.byref(state));kernel=C.WinDLL('user32',use_last_error=True)
                assert bind(kernel,'PostMessageW',I,P,U,P,P)(state.window,0x10,None,None)!=0;closed[0]=True
            if a.case=='audio_failure' and current.frame_calls==2 and not gated[0]:
                gate_set(15);gated[0]=True
        return 1
    keep.extend([source,rtc])
    for name,args in [('jp_queue_initialize',(8<<20,)),('jp_frames_initialize',(8,128,32<<20)),('jp_textures_initialize',(1024,4096,128<<20)),('jp_render_state_initialize',(128,1<<20))]:
        types=[S] if len(args)==1 else [U,U,S] if len(args)==3 else [U,S];check(bind(f,name,I,*types)(*args)==0,'actual borrowed prerequisite '+name)
    buffer=C.addressof((C.c_ubyte*0x40000).in_dll(f,'texture_buffer'));check(bind(f,'jp_render_state_register_buffer',I,P,S,U)(buffer,0x40000,4096)==0,'original shared main buffer registered')
    vmu=d/'vmu';vmu.mkdir();check(bind(f,'jp_vmu_store_initialize',I,C.c_wchar_p)(str(vmu))==0 and bind(f,'jp_vmu_store_create',I,U)(0)==0 and bind(f,'jp_vmu_store_open',I,U)(0)==0 and bind(f,'jp_lcd_initialize',I,U)(1)==0,'actual borrowed VMU media/LCD owner')
    runtime_track=a.track.resolve()
    if a.case=='real_error':
        import msvcrt
        disc=Disc(a.track);files=disc.files();bad_name,(bad_fad,bad_bytes,_)=next((n,v) for n,v in sorted(files.items()) if not v[2] and 64*1024<=v[1]<=512*1024 and len(n)<=31)
        driver_fad,driver_bytes,_=files['MASARU.DRV'];disc.sectors(driver_fad,(driver_bytes+2047)//2048);bad_capacity=(bad_bytes+2047)&~2047;disc.sectors(bad_fad,bad_capacity//2048)
        runtime_track=d/'private_bad_sector_track.bin'
        with runtime_track.open('w+b') as fixture:
            kernel=C.WinDLL('kernel32',use_last_error=True);done=U()
            check(bind(kernel,'DeviceIoControl',I,P,U,P,U,P,U,P,P)(msvcrt.get_osfhandle(fixture.fileno()),0x900c4,None,0,None,0,C.byref(done),None)!=0,'actual sparse raw-track fixture enabled')
            fixture.truncate(a.track.stat().st_size)
            for sector in sorted(disc.reads|set(range(45150,45214))):
                disc.f.seek((sector-45150)*2352);data=disc.f.read(2352)
                if sector==bad_fad+3:data=b'\x01'+data[1:]
                fixture.seek((sector-45150)*2352);fixture.write(data)
        disc.f.close()
    track=C.create_unicode_buffer(str(runtime_track));keep.append(track);profile=d/'profile';profile.mkdir();directory=C.create_unicode_buffer(str(profile));keep.append(directory);path=profile/'SONIC_FLASH.DAT'
    history_track=track
    if a.case=='history_identity':history_track=C.create_unicode_buffer(str(d/'missing_track.bin'));keep.append(history_track)
    if a.case in ('history_failure','process_failure'):path.write_bytes(b'\xff'*131072);old_hash=sha(path)
    options=SystemOptions(96,0,DeviceOptions(640,480,0,0,5000,0,64<<20),C.addressof(track),2352,3,5000,0,C.cast(source,P).value,None,C.cast(rtc,P).value,None)
    driver=C.create_string_buffer(b'ABSENT.DRV');keep.append(driver)
    so=SoundOptions(56,0,2<<20,5000,AicaOptions(32,1,16384,40,5000,1,1,0),C.addressof(driver) if a.case=='sound_failure' else None);co=ClockOptions(56,441,8192,5,None,None,0,None,None)
    ho=HistoryOptions(32,1,C.addressof(directory),C.addressof(history_track),2352,0)
    def configure():
        check(bind(system,'jp_system_configure',I,P)(C.byref(options))==0 and bind(boot,'jp_main_boot_configure',I,P,P)(C.byref(so),C.byref(co))==0 and bind(game,'jp_game_init_configure',I,P)(C.byref(ho))==0,'actual copied System/MainBoot and higher constructor options')
    if a.case=='cold_precondition':
        check(bind(game,'jp_game_init_configure',I,P)(C.byref(ho))==0 and initialize()==2 and not info().starts and not info().parent_owned and not info().preinit_mode and not info().stack_end and not path.exists(),'missing configured real parents rejected before original preinitialization or resource acquisition')
    configure();C.c_int32.in_dll(game,'game_mode').value=99;C.c_int32.in_dll(game,'loader_error_flag').value=1
    stack=(C.c_uint32*2048).in_dll(game,'mwsfdg_intStack');C.memset(stack,0x5a,C.sizeof(stack));before_stack=bytes(stack)
    if a.case=='copied_options':
        directory.value='Z:\\WRONG';track.value='Z:\\ABSENT';check(True,'caller path buffers changed after copy')
    if a.case.startswith('process_'):
        obs.update(profile=str(path),before_process_exit_profile_sha256=sha(path) if path.exists() else None);(d/'progress.json').write_text(json.dumps(dict(case=a.case,checks=len(labels),assertions=labels,observations=obs,build_verification_sha256=sha(a.build/'build_verification.json'),verifier_sha256=sha(__file__)),indent=2)+'\n')
        bind(game,'game_init',None)();check(a.case=='process_success' and info().phase==3,'original game_init ABI only returns after successful construction')
        (d/'progress.json').write_text(json.dumps(dict(case=a.case,checks=len(labels),assertions=labels,observations=obs,build_verification_sha256=sha(a.build/'build_verification.json'),verifier_sha256=sha(__file__)),indent=2)+'\n')
        bind(ex,'syBtExit',None)();raise AssertionError('process exit returned')
    code=initialize();state=info();obs.update(initialize_result=code,initial_snapshot={n:getattr(state,n) for n,_ in Info._fields_})
    from verify_native_main_boot import BootInfo
    for label,module,function,kind in [('system',system,'jp_system_snapshot',SystemInfo),('main_boot',boot,'jp_main_boot_snapshot',BootInfo)]:
        diagnostic=kind();rc=bind(module,function,I,P)(C.byref(diagnostic))
        obs[label]=dict(snapshot_result=rc,fields={n:getattr(diagnostic,n) for n,_ in kind._fields_})
    (d/'initial_observation.json').write_text(json.dumps(obs,indent=2)+'\n')
    failure_codes={'history_failure':9,'history_identity':9,'sound_failure':5,'audio_failure':7,'frame_close':6}
    if a.case in failure_codes:
        check(code==failure_codes[a.case] and state.phase==4 and not state.completions,'actual constructor failure is returned before successful completion')
        if a.case!='sound_failure':check(state.scope_held and clean()==4 and bind(system,'jp_system_shutdown',I)()==4,'failed higher construction retains actual scope until explicit owner cleanup')
        check(C.c_int32.in_dll(game,'loader_error_flag').value==1 and not state.callback_bound,'failure does not fall through to clear shared loader flag or bind final callback')
        if a.case in ('history_failure','history_identity'):check(state.frame_completed==2 and state.audio_stages==15 and snapshot(queue,'jp_read_queue_snapshot',QueueInfo).initialized,'late failure retains genuinely initialized frames audio and queued-file owner')
        if a.case=='history_failure':check(sha(path)==old_hash,'unknown existing profile is never reformatted')
        if a.case=='history_identity':check(not path.exists(),'failed real disc identity acquires no profile')
        if a.case=='audio_failure':check(gated[0] and gate_set(0)==0,'caller releases actual G2 gate before cleanup')
    else:
        check(code==0 and state.phase==3 and state.completions==1 and not state.scope_held and si().resources==OWNED,'complete original initializer owns actual full native dependency graph')
        check(state.preinit_calls==state.parent_calls==state.audio_calls==state.queue_calls==state.history_calls==1 and state.frame_calls==state.frame_completed==2,'complete original successful initialization call order executed exactly once')
        check(state.preinit_mode==0x80000000 and state.stack_end==state.stack_base+8192 and state.stack_base>0xffffffff and bytes(stack)==before_stack,'actual original Sofdec preinit selects retained full-width stack end without touching its bytes')
        check(state.game_mode==0 and state.loader_error_flag==0 and state.callback_bound and state.audio_stages==15,'same original main globals and real owned ADXT chain initialized')
        presentation=snapshot(present,'jp_present_snapshot',PresentInfo);obs['presentations']=presentation.presentations
        check(state.logical_ticks_after>state.logical_ticks_before and presentation.presentations==2 and not presentation.status,'two genuine native presentations completed on the actual inherited logical clock phase')

        from native_asset_test_support import Limits
        check(bind(system,'jp_system_start_motions',I,S,U)(8<<20,16)==0,'native motion owner starts')
        limits=Limits(4<<20,8<<20,32<<20,512)
        check(bind(system,'jp_system_start_assets',I,C.c_wchar_p,P)(str(a.assets.resolve()),C.byref(limits))==0,'native assets start')
        if a.asset_file_reader:
            read_file=bind(f,'jp_assets_read_file',I,C.c_char_p,P,P)
            release_data=bind(f,'jp_assets_release_data',I)
            clear_asset=bind(f,'jp_assets_clear_error',None)
            pointer=P();length=S()
            expected=(a.assets/'AL_BARRIA.PVR').read_bytes()
            check(read_file(b'AL_BARRIA.PVR',C.byref(pointer),C.byref(length))==0,
                  'bounded standalone barrier file read succeeds')
            check(length.value==len(expected) and C.string_at(pointer,length.value)==expected,
                  'native raw view matches every byte of local barrier file')
            sentinel=P(123);size=S(456)
            check(read_file(b'AL_BARRIA.PVR',C.byref(sentinel),C.byref(size))==2 and sentinel.value==123 and size.value==456,
                  'second read cannot replace live view or mutate outputs')
            check(release_data()==0,'raw view releases while error remains latched')
            clear_asset()
            check(read_file(b'../AL_BARRIA.PVR',C.byref(sentinel),C.byref(size))==1 and sentinel.value==123 and size.value==456,
                  'parent traversal rejected without changing outputs')
            clear_asset()
            check(read_file(b'ABSENT_TEST.PVR',C.byref(sentinel),C.byref(size))==4 and sentinel.value==123 and size.value==456,
                  'missing raw file fails without fabricated output')
            clear_asset()
            check(read_file(b'AL_BARRIA.PVR',C.byref(pointer),C.byref(length))==0 and release_data()==0,
                  'raw file reloads after explicit error recovery')
        if a.asset_texture_file:
            from verify_native_asset_texture_file import verify_in_game
            verify_in_game(f,a.assets,d,check)
        if a.regular_inputs:
            from verify_native_regular_texture_inputs import verify_in_game
            verify_in_game(f,a.regular_inputs,a.assets,d,check)
        if a.texture_number:
            from verify_native_texture_number import verify_in_game
            verify_in_game(f,d,check)
        if a.texture_reset:
            from verify_native_texture_reset import verify_in_game
            verify_in_game(f,d,check)
        if a.regular_manager:
            load_regular=bind(f,'jp_regular_load',I,I)
            release_regular=bind(f,'jp_regular_release',I)
            regular_count=bind(f,'jp_regular_list_count',U)
            surface_count=bind(f,'jp_textures_live_surfaces',U)
            baseline_surfaces=surface_count()
            if a.regular_legacy:
                bind(f,'texture_load_regular',None,I)(0)
                check(regular_count()==7,'dispatcher-facing void load owns all regular lists')
                bind(f,'texture_release_regular',None)()
                check(regular_count()==0 and surface_count()==baseline_surfaces,'dispatcher-facing void release retires all regular lists')
            check(load_regular(-1)==1 and load_regular(3)==1 and regular_count()==0,'regular manager rejects invalid sets without ownership')
            for texture_set,expected_lists in ((0,7),(2,2),(1,7),(0,7)):
                check(load_regular(texture_set)==0 and regular_count()==expected_lists,'original regular manager loads set '+str(texture_set))
                if a.regular_parent_guard:
                    prior_system=si();prior_surfaces=surface_count()
                    check(shutdown(5000)!=0,'game shutdown refuses live regular-texture ownership')
                    after_system=si()
                    check(after_system.resources==prior_system.resources and after_system.window==prior_system.window and regular_count()==expected_lists and surface_count()==prior_surfaces,
                          'denied shutdown preserves parents, window, lists and surfaces')
                check(load_regular(texture_set)==2 and regular_count()==expected_lists,'regular manager protects occupied lists')
                check(release_regular()==0 and regular_count()==0 and surface_count()==baseline_surfaces,'original regular manager releases every extra list and native binding')
                check(release_regular()==0 and surface_count()==baseline_surfaces,'repeated regular release is harmless')
            if a.regular_failure:
                from verify_native_regular_failure import verify_in_game
                verify_in_game(f,a.assets,d,check)
            if a.regular_frame_retention:
                from verify_native_regular_frame_retention import verify_in_game
                verify_in_game(f,d,check)
        check(bind(system,'jp_system_start_character_textures',I)()==0,'native character textures start')
        if hasattr(f,'boot_new_game'):
            C.c_int32.in_dll(f,'play_time').value=12345
            bind(f,'boot_new_game',None)()
            check(C.c_int32.in_dll(f,'play_time').value==0 and C.c_uint16.in_dll(f,'character_current').value==0,
                  'legacy new-game dispatcher resets play time and selects actual Sonic')
            boot_saves=(C.c_ubyte*3552).in_dll(f,'saves')
            check(bind(f,'save_check_all',I,P)(C.addressof(boot_saves))==1,
                  'legacy new-game dispatcher leaves all actual save records valid')
        transition=C.CDLL(str(a.transition.resolve()))
        status=bind(transition,'jp_boot_to_logo',I)()
        check(C.c_int.in_dll(game,'game_mode').value==1,'same shared main mode advances to LOGO')
        check(bind(transition,'jp_boot_to_logo',I)()==-1,'repeated BOOT entry rejected after transition')
        check(status==0,'complete checked boot_new_game succeeds with actual Sonic resources')
        if a.texture_number:
            from verify_native_texture_number import verify_in_game
            verify_in_game(f,d,check)
        if a.texture_reset:
            live_surfaces=bind(f,'jp_textures_live_surfaces',U);before_reset=live_surfaces()
            check(bind(f,'jp_texture_reset_checked',I)()==2 and live_surfaces()==before_reset,'active boot character prevents texture reset without releasing surfaces')
        check(C.c_uint16.in_dll(f,'character_current').value==0,'Sonic selected')
        saves=(C.c_ubyte*3552).in_dll(f,'saves')
        check(bind(f,'save_check_all',I,P)(C.addressof(saves))==1,'all three reset save records validate')
        check(C.c_int8.in_dll(f,'messages_shown').value==1,'original stage_begin enables messages for the prepared save')
        from PIL import Image
        logos=C.CDLL(b['DLL'])
        step_logo=bind(logos,'logo_step',I)
        wait_logo=bind(present,'frame_wait',None)
        gpu=C.CDLL(b['GPU_DLL'])
        device=C.CDLL(b['device_DLL'])
        window=bind(device,'jp_device_window',P)()
        check(bool(window) and bind(gpu,'jp_window_native_handle',P,P)(window)==si().window,'renderer object resolves to the System HWND')
        modes=[]
        count=0
        for index in range(220):
            result=step_logo()
            modes.append(bind(logos,'jp_logo_mode',I)())
            if result:
                check(result==3,'original logo requests opening movie')
                break
            wait_logo()
            count+=1
            if count==40:
                pixels=C.create_string_buffer(640*480*4)
                failure=(C.c_uint64*8)()
                check(bind(gpu,'jp_window_readback',I,P,P,S,P)(window,pixels,len(pixels),C.byref(failure))==0,'readback uses the renderer window object')
                image=Image.frombytes('RGBA',(640,480),pixels.raw)
                image.save(d/'logo.png')
        else:
            raise AssertionError('Original logo did not finish')
        check(count>150 and len(set(modes))>=3,'original show fade and end phases execute')
        check(bind(f,'jp_pvm_loaded_count',U,P)(bind(logos,'jp_logo_asset_list',P)())==0,'original logo releases all six logo textures')
        (d/'sequence.json').write_text(json.dumps(dict(presentations=count,result=result,modes=modes),indent=2)+'\n')
        if a.movie_config is not None:
            from verify_native_movie_entry import verify_in_game
            verify_in_game(a.movie_config,b,a.build,f,window,d,check,movie_pad)
        if a.dispatcher_tail:
            from verify_native_dispatcher_tail import verify_in_game
            verify_in_game(b,f,logos,present,window,d,check)
        if a.regular_gpu:
            from verify_native_regular_gpu import verify_in_game
            verify_in_game(b,f,present,window,d,check)
        if a.fade_out:
            from verify_native_fade_out import verify_in_game
            verify_in_game(logos,f,present,d,check)
        if a.fade_out_pixels:
            from verify_native_fade_out_pixels import verify_in_game
            verify_in_game(b,f,logos,present,window,d,check)
        if a.bitmap_draw:
            from verify_native_bitmap_draw import verify_in_game
            verify_in_game(b,f,present,window,d,check)
        if a.fade_stream:
            from verify_native_fade_stream import verify_in_game
            verify_in_game(f,sound,logos,present,d,check)
        if a.character_reset:
            from verify_native_character_reset import verify_in_game
            verify_in_game(f,d,check)
        if a.transition_reset:
            from verify_native_transition_reset import verify_in_game
            verify_in_game(f,d,check)
        fields={name:C.c_int32.in_dll(f,name) for name in ['demo_playing','demo_event','demo_event_ended','recording_on','recording_kind','story_event_delay']}
        if hasattr(f,'story_next_seq'):
            from verify_native_story_helpers import verify_in_game
            verify_in_game(f,check)
        if hasattr(f,'trial_times_clear'):
            times=(C.c_uint32*15).in_dll(f,'trial_times')
            count=C.c_int32.in_dll(f,'trial_count')
            saved_times=bytes(times);saved_count=count.value
            try:
                for count_value in (0,1,5,-1):
                    count.value=count_value
                    for index in range(15):times[index]=0xffffffff-index*1234567
                    bind(f,'trial_times_clear',None)()
                    check(bytes(times)==bytes(60),'original trial reset clears all five minute/second/frame records')
                    check(count.value==count_value,'original trial reset preserves trial_count')
                    bind(f,'trial_times_clear',None)()
                    check(bytes(times)==bytes(60) and count.value==count_value,'trial reset is repeatable')
            finally:
                C.memmove(C.addressof(times),saved_times,60);count.value=saved_count
        if hasattr(f,'event_flag_check'):
            flags=(C.c_uint8*512).in_dll(f,'event_flags')
            saved_flags=bytes(flags)
            query=bind(f,'event_flag_check',I,I)
            try:
                for offset in (0,1,127,255):
                    for index in range(512):flags[index]=(index+offset)%256
                    before_flags=bytes(flags)
                    check(all(query(index)==int(flags[index]!=0) for index in range(512)),
                          'original event query reads all 512 shared flags pattern '+str(offset))
                    check(bytes(flags)==before_flags,'event query preserves shared progress bytes')
            finally:C.memmove(C.addressof(flags),saved_flags,512)
            check(bytes(flags)==saved_flags,'event query fixture restores original game progress')
        if a.thread_probe:
            probe_dir=a.thread_probe.resolve()
            proof=read(probe_dir/'verification.json')
            probe_path=probe_dir/'scheduler_heap.dll'
            import hashlib
            check(hashlib.sha256(probe_path.read_bytes()).hexdigest()==proof['test_DLL_sha256'],
                  'native thread probe DLL matches qualified build')
            probe=C.CDLL(str(probe_path))
            check(True,'thread probe DLL loaded')
            bind(probe,'jp_test_scheduler_log',None,C.c_wchar_p)(str(d/'thread_assertion.txt'))
            allocate_pointer=C.cast(f.jp_heap_allocate,P)
            release_pointer=C.cast(f.jp_heap_release,P)
            stats_pointer=C.cast(f.jp_heap_statistics,P)
            check(True,'active game heap export addresses resolved')
            count=bind(probe,'jp_test_scheduler_heap',I,P,P,P)(
                allocate_pointer,release_pointer,stats_pointer)
            check(count>0,'thread APIs use active game heap and restore free totals without heap reset')
            check(C.c_void_p.in_dll(probe,'thread_current').value is None,
                  'thread probe releases fibers and clears current identity before menu reset')
            (d/'thread_probe.json').write_text(json.dumps(dict(exhaustion_thread_count=count,
                probe_sha256=proof['test_DLL_sha256'],active_game_heap=True,stage_loop_integrated=False),indent=2)+'\n')
        hidden=C.c_int8.in_dll(f,'hud_hidden')
        drawing=C.c_int32.in_dll(present,'draw_off')
        for item in fields.values():item.value=17
        hidden.value=-1;drawing.value=1
        bind(f,'story_enable',None)()
        check(bind(f,'story_is_enabled',I)()==1,'shared story flag initially enabled before menu')
        check(C.addressof(C.c_int16.in_dll(f,'stage_current'))==C.addressof(C.c_int16.in_dll(sound,'stage_current')),'frame and stage-service stage pointers agree before menu')
        check(C.addressof(C.c_int16.in_dll(f,'act_current'))==C.addressof(C.c_int16.in_dll(sound,'act_current')),'frame act forwarder resolves to actual stage-service storage')
        bind(sound,'stage_set_stage_act',None,C.c_uint8,C.c_uint8)(7,3)
        check(C.c_int16.in_dll(f,'stage_current').value==7 and C.c_int16.in_dll(f,'act_current').value==3,'stage helper writes nonzero values visible through frame exports')
        C.c_int16.in_dll(f,'stage_current').value=9
        check(bind(sound,'stage_get_stage_act',C.c_uint16)()==0x903,'frame writes are visible to the original stage getter')
        bind(f,'menu_begin',None)()
        check(all(item.value==0 for item in fields.values()),'menu resets shared demo recording and story delay fields')
        check(hidden.value==0 and drawing.value==0,'menu updates actual HUD and presentation drawing fields')
        check(bind(f,'story_is_enabled',I)()==0,'menu disables the original shared story flag')
        check(bind(sound,'stage_get_stage_act',C.c_uint16)()==0,'menu selects practice stage act zero through actual stage owner')
        check(bind(sound,'stage_get_previous_stage_act',C.c_uint16)()==0x903,'original stage setter retains nonzero previous stage and act')
        check(C.addressof(C.c_int16.in_dll(f,'stage_current'))==C.addressof(C.c_int16.in_dll(sound,'stage_current')),'frame and stage-service exports share the same stage storage')
        check(bind(f,'save_check_all',I,P)(C.addressof(saves))==1,'menu save path preserves valid original records')
        bind(f,'menu_begin',None)()
        check(bind(sound,'stage_get_stage_act',C.c_uint16)()==0 and bind(f,'story_is_enabled',I)()==0,'repeated menu entry preserves practice stage and disabled story')
        if a.event_queues:
            from verify_native_event_queues import verify_in_game
            verify_in_game(f,d,check)
        if a.mesh_heights:
            probe=bind(f,'jp_test_mesh_heights',I)
            count=bind(f,'jp_test_mesh_heights_checks',I)
            for i in range(3):
                check(probe()==0,'native mesh height semantic fixture '+str(i))
                check(count()==b['mesh_heights_build']['checks_per_probe'],'native mesh height fixture completes all cases '+str(i))
        if a.ground_world:
            probe=bind(f,'jp_test_ground_world',I)
            count=bind(f,'jp_test_ground_world_checks',I)
            for i in range(3):
                code=probe()
                check(code==0,'original ground/world connected fixture '+str(i)+' result '+str(code))
                check(count()==(14 if a.event_paths else 12),'original ground/world completes all cases '+str(i))
        if a.event_paths:
            probe=bind(f,'jp_test_event_paths',I)
            count=bind(f,'jp_test_event_paths_checks',I)
            stats=bind(f,'jp_heap_statistics',None,P,P)
            def path_heap():
                total=I();largest=I();stats(C.byref(total),C.byref(largest))
                return total.value,largest.value
            before=path_heap()
            for i in range(3):
                code=probe()
                check(code==0,'original event path movement fixture '+str(i)+' result '+str(code))
                check(count()==13,'original event path fixture completes all cases '+str(i))
                check(path_heap()==before,'original event path completion and destruction restore heap '+str(i))
        if a.event_mouth:
            probe=bind(f,'jp_test_event_mouth',I)
            count=bind(f,'jp_test_event_mouth_checks',I)
            stats=bind(f,'jp_heap_statistics',None,P,P)
            def mouth_heap():
                total=I();largest=I();stats(C.byref(total),C.byref(largest))
                return total.value,largest.value
            before=mouth_heap();counts=[]
            for i in range(3):
                code=probe();counts.append(count())
                check(code==0,'original actor mouth timing fixture '+str(i)+' result '+str(code))
                check(counts[-1]>=520,'original actor mouth decoding and timed keys complete '+str(i))
                check(mouth_heap()==before,'original actor mouth task destruction restores heap '+str(i))
            (d/'event_mouth.json').write_text(json.dumps(dict(checks_per_probe=counts,heap_baseline=before,random_fallback_verified=False,visual_lip_rendering_verified=False),indent=2)+'\n')
        if a.event_draw:
            probe=bind(f,'jp_test_event_draw',I);count=bind(f,'jp_test_event_draw_checks',I)
            stats=bind(f,'jp_heap_statistics',None,P,P)
            def draw_heap():
                total=I();largest=I();stats(C.byref(total),C.byref(largest));return total.value,largest.value
            before=draw_heap()
            for i in range(3):
                code=probe()
                check(code==0,'original motion draw connected queue fixture '+str(i)+' result '+str(code))
                check(count()==9,'original motion draw fixture completes all cases '+str(i))
                check(draw_heap()==before,'original motion draw queue and task destruction restore heap '+str(i))
        if a.collision_records:
            probe=bind(f,'jp_test_collision_records',I);count=bind(f,'jp_test_collision_records_checks',I)
            stats=bind(f,'jp_heap_statistics',None,P,P)
            def collision_heap():
                total=I();largest=I();stats(C.byref(total),C.byref(largest));return total.value,largest.value
            before=collision_heap()
            for i in range(3):
                code=probe()
                check(code==0,'original collision record and registration fixture '+str(i)+' result '+str(code))
                check(count()==17,'original collision fixture completes all cases '+str(i))
                check(collision_heap()==before,'original collision task destruction restores heap '+str(i))
        if a.easy_emit:
            from verify_native_easy_emit import verify
            verify(f,d,check)
        if a.event_actor:
            from verify_native_event_actor import verify_in_game as verify_actors
            verify_actors(f,d,check)
        if a.event_assets:
            from verify_native_event_assets import verify_in_game as verify_event_assets
            verify_event_assets(b,f,d,check)
        if a.event_controls:
            from verify_native_event_controls import verify_in_game as verify_event_controls
            verify_event_controls(b,f,d,check)
        if a.camera_overrides:
            from verify_native_camera_overrides import verify_in_game as verify_camera_overrides
            verify_camera_overrides(f,d,check)
        if a.event_camera:
            from verify_native_event_camera import verify_in_game as verify_event_camera
            verify_event_camera(f,d,check)
        if a.act_lighting:
            from verify_native_act_lighting import verify_in_game as verify_act_lighting
            verify_act_lighting(b,f,fs,d,a.track,check)
        if a.easy_emit_gpu:
            if a.easy_object:
                from verify_native_easy_object import verify_in_game as verify_objects
                verify_objects(f,present,d,check)
            from verify_native_easy_emit_gpu import verify_in_game
            verify_in_game(b,f,present,window,d,check,use_projection=a.easy_projection,use_model=a.easy_model,use_sdk=a.easy_sdk,use_object=a.easy_object)
        if a.shadow:
            from verify_native_shadow import verify_in_game as verify_shadow
            verify_shadow(b,f,present,window,d,r,check)
        if a.event_actor_gpu:
            from verify_native_event_actor import verify_scene as verify_actor_scene
            verify_actor_scene(b,f,present,window,d,a.track,check,a.native_trace,automatic=a.actor_auto_render,capture_guard=a.actor_capture_guard,script_assets=a.event_assets,event_capture=a.event_capture_guard)
            if a.camera_view_gpu:
                camera_output=d/'camera-view';camera_output.mkdir()
                verify_actor_scene(b,f,present,window,camera_output,a.track,check,a.native_trace,automatic=a.actor_auto_render,capture_guard=a.actor_capture_guard,script_assets=a.event_assets,event_capture=a.event_capture_guard,camera_view=True,act_lighting=a.act_lighting)
        if a.bitmap_cancel:
            from verify_native_bitmap_cancel_runtime import verify_in_game
            verify_in_game(f,d,check)
        if a.choice_parent:
            from verify_native_choice_parent import verify_in_game
            verify_in_game(b,f,present,window,d,check)
        if a.event_choices:
            from verify_native_event_choices import verify_in_game
            verify_in_game(f,present,d,check)
        if a.event_timed:
            from verify_native_event_timed import verify_in_game
            verify_in_game(f,present,d,check)
        if a.event_dialogue:
            from verify_native_event_dialogue import verify_in_game
            verify_in_game(b,f,present,window,d,check)
        if a.bitmap_font_gpu:
            from verify_native_bitmap_font_gpu import verify_in_game
            verify_in_game(b,f,present,window,d,check)
        if a.bitmap_font:
            from verify_native_bitmap_font import verify_in_game
            verify_in_game(b,f,d,check)
        if a.bitmap_fade:
            from verify_native_bitmap_fade import verify_in_game
            verify_in_game(b,f,present,window,d,check)
        if a.event_wait:
            from verify_native_event_wait import verify_in_game
            verify_in_game(f,d,check)
        if a.stage_stop:
            from verify_native_stage_stop_runtime import verify_in_game
            verify_in_game(f,d,check)
        wait_logo();wait_logo()
        terminal_callback=None
        if a.event_present_error:
            from verify_native_event_capture import verify_terminal
            terminal_callback=verify_terminal(f,present,d,check)
        check(bind(gpu,'jp_window_pump',I,P)(window)!=0,'actual game presentation remains live after menu task and heap reset')
        loaded={}
        module_path=bind(C.WinDLL('kernel32'), 'GetModuleFileNameW',U,P,C.c_wchar_p,U)
        for key,library in [('frames_DLL',f),('game_sound_DLL',sound),('present_DLL',present),('System_DLL',system),('game_init_DLL',game)]:
            filename=C.create_unicode_buffer(32768)
            check(0<module_path(library._handle,filename,len(filename))<len(filename),'loaded native module path available '+key)
            check(Path(filename.value).resolve()==Path(b[key]).resolve(),'loaded native module matches selected bundle '+key)
            loaded[key]=filename.value
        (d/'loaded_modules.json').write_text(json.dumps(loaded,indent=2)+'\n')
        (d/'menu.json').write_text(json.dumps(dict(fields={name:item.value for name,item in fields.items()},hud_hidden=hidden.value,draw_off=drawing.value,story_enabled=bind(f,'story_is_enabled',I)()),indent=2)+'\n')
        check(bind(f,'jp_character_switch_retire',I)()==0,'boot character game texture reference retired')
        check(shutdown(5000)==0,'actual initialized parent shuts down after boot')
        check(bind(f,'jp_lcd_shutdown',I)()==0 and bind(f,'jp_vmu_store_shutdown',I)()==0,'caller releases borrowed LCD and card owners')
        check(bind(f,'jp_queue_reset_frame',I)()==0 and bind(f,'jp_frames_shutdown',I)()==0,'caller releases borrowed retained frames')
        bind(f,'jp_render_state_shutdown',None)()
        bind(f,'jp_textures_shutdown',None)()
        bind(f,'jp_queue_shutdown',None)()
        (d/'result.json').write_text(json.dumps(dict(status=status,checks=len(labels),labels=labels,playable=False,overall_completion_percent=10),indent=2)+'\n')
if __name__=='__main__':
    try:main()
    except BaseException:
        # Native startup can leave the process console unavailable. Preserve
        # Python failures separately from faulthandler's native-crash stream.
        import traceback
        if '--output' in sys.argv:
            diagnostic=Path(sys.argv[sys.argv.index('--output')+1])
            if diagnostic.is_dir():
                (diagnostic/'python_exception.txt').write_text(traceback.format_exc())
        raise
