"""Real missing-file failures against a disposable copy, preserving originals."""
import ctypes as C
import json,threading
from verify_native_audio import bind

def verify_in_game(frames,assets,output,check):
    assert assets.resolve()==(output/'failure-assets').resolve()
    I=C.c_int32;U=C.c_uint32
    load=bind(frames,'jp_regular_load',I,I);release=bind(frames,'jp_regular_release',I)
    count=bind(frames,'jp_regular_list_count',U);surfaces=bind(frames,'jp_textures_live_surfaces',U)
    clear=bind(frames,'jp_assets_clear_error',None);status=bind(frames,'jp_assets_status',I)
    baseline=surfaces();observations=[]
    for name in ('EFF_REGULAR.PRS','HINT.PRS','AL_BARRIA.PVR'):
        source=assets/name;held=assets/(name+'.withheld')
        assert source.is_file() and not held.exists()
        source.rename(held)
        try:
            check(load(0)==4 and status()==4,'missing file reports real partial-load failure '+name)
            retained=surfaces()
            check(retained>baseline,'earlier real textures retained after failed load '+name)
            check(release()==2 and surfaces()==retained,'latched error prevents silent partial cleanup '+name)
            clear()
            slots=count()
            check(slots>1,'failed destination remains tracked for cleanup '+name)
            check(release()==0 and count()==0 and surfaces()==baseline,'explicit recovery retires every partial texture '+name)
        finally:
            held.rename(source)
        check(load(0)==0 and count()==7,'restored files allow complete reload '+name)
        foreign=[]
        worker=threading.Thread(target=lambda:foreign.append((load(2),release())))
        worker.start();worker.join(10)
        check(not worker.is_alive() and foreign==[(2,2)] and count()==7,
              'foreign thread cannot load or retire manager resources '+name)
        check(release()==0 and surfaces()==baseline,'post-recovery full release returns to baseline '+name)
        observations.append(dict(missing=name,retained_surfaces=retained,tracked_slots=slots,foreign_results=foreign))
    (output/'regular_failure.json').write_text(json.dumps(dict(cases=observations,final_surfaces=surfaces()),indent=2)+'\n')
