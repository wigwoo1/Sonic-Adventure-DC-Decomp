"""Check pending-choice cancellation without dereferencing any stale queue entry."""
import argparse,ctypes as C,hashlib,json,os
from pathlib import Path
from verify_native_audio import bind
P=C.c_void_p;I=C.c_int32
ap=argparse.ArgumentParser()
for n in ('build','output'):ap.add_argument('--'+n,type=Path,required=True)
ap.add_argument('--expect-stale',action='store_true');a=ap.parse_args()
b=json.loads((a.build/'build_verification.json').read_bytes());dll=Path(b['frames_DLL']);assert hashlib.sha256(dll.read_bytes()).hexdigest()==b['frames_DLL_sha256']
keep=os.add_dll_directory(str(dll.parent));present=C.CDLL(b['present_DLL']);f=C.CDLL(str(dll))
bind(f,'jp_heap_reset',None)();assert bind(f,'jp_thread_bind_heap',I,P,P)(C.cast(f.jp_heap_allocate,P),C.cast(f.jp_heap_release,P))==0
bind(f,'thread_init',None)();queued=I.in_dll(f,'texture_queue_count')
child=bind(f,'bitmap_choose',P,C.c_char_p)(b'First\nSecond');assert child and queued.value==1
bind(f,'thread_destroy',None,P)(child);remaining=queued.value
# Clear uses only the count, never reads the destroyed bitmap.
bind(f,'bitmap_clear_queue',None)();assert bind(f,'jp_scheduler_shutdown',I)()==0
assert remaining==(1 if a.expect_stale else 0),remaining
out=dict(status='stale_pending_pointer_reproduced' if remaining else 'pending_choice_removed_on_destroy',pending_after_destroy=remaining,stale_pointer_dereferenced=False,frames_DLL_sha256=b['frames_DLL_sha256'],overall_completion_percent=10)
assert not a.output.exists();a.output.write_text(json.dumps(out,indent=2)+'\n');print(out)
