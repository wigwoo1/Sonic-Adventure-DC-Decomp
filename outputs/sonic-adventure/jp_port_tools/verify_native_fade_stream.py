"""Exercise fade-out against the real scheduled game stream owner."""
import ctypes as C
import json,time
from verify_native_audio import bind
from verify_native_game_stream import Info

def verify_in_game(f,sound,logos,present,output,check):
    I=C.c_int;P=C.c_void_p
    snap=bind(sound,'jp_game_stream_snapshot',I,P)
    observations={}
    def state(label):
        value=Info();check(snap(C.byref(value))==0,'fade stream snapshot '+label)
        observations[label]={n:getattr(value,n) for n,_ in Info._fields_}
        return value
    before=state('before')
    check(not before.active,'fade stream fixture begins with inactive owner')
    check(bind(sound,'jp_game_stream_initialize',I)()==0,'schedule real stream task under existing game parents')
    bind(f,'task_step_all',None)()
    ready=state('ready')
    check(ready.ready and ready.music and ready.voice and ready.archive_owned,'real music and voice players and archive initialized')
    check(bind(sound,'jp_game_stream_request_music',I,I)(46)==0,'request actual retail music through game owner')
    bind(f,'task_step_all',None)()
    active=state('requested')
    check(active.music_current==46 and active.music_request==-1,'original task consumes requested music')
    check(active.music_state==1 and not active.errors and not active.status and not active.native_error,
          'real music player enters preparation without provider errors')
    get_time=bind(sound,'ADXT_GetTime',None,P,P,P)
    get_status=bind(sound,'ADXT_GetStat',I,P)
    wait=bind(present,'frame_wait',None)
    deadline=time.monotonic()+15;playing=[]
    while time.monotonic()<deadline:
        wait();bind(f,'task_step_all',None)()
        count=I();rate=I();get_time(active.music,C.byref(count),C.byref(rate))
        if get_status(active.music)==3 and count.value>0:
            playing.append({'samples':count.value,'rate':rate.value})
            if len(playing)>1 and playing[-1]['samples']>playing[0]['samples']:break
    check(len(playing)>1 and playing[-1]['samples']>playing[0]['samples'],
          'actual native music playback sample clock advances before fade teardown')
    observations['playback_progress']=playing
    bind(logos,'fade_out_start',None)()
    after=state('after_fade')
    check(not any((after.active,after.task,after.pending_task,after.music,after.voice,after.archive_owned)),
          'fade-out destroys real stream task players and archive ownership')
    bind(present,'frame_wait',None)()
    check(bind(sound,'jp_game_stream_initialize',I)()==0,'audio owner can restart after fade teardown')
    bind(f,'task_step_all',None)()
    check(state('restarted').ready,'restarted original stream task becomes ready')
    check(bind(sound,'jp_game_stream_shutdown',I)()==0,'restarted stream owner shuts down normally')
    bind(logos,'fade_stop',None)()
    (output/'fade_stream.json').write_text(json.dumps({'observations':observations,'audible_playback_verified':False,'native_playback_progress_verified':True},indent=2)+'\n')
