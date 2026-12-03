"""Native movie checks run inside verify_native_menu_entry's real game runtime.

Pass --movie-config JSON to that verifier. All paths in the configuration are
local inputs: upstream, assets, decoder, audio, fades. No assets are published.
"""

import ctypes as C
import json
from pathlib import Path
import subprocess
import sys
import threading

from host_movie_entry import NativeMovieEntry, MovieInfo, Provider
from host_windows_input import WindowsInput


def verify_in_game(config, manifest, build, frames, window, output, check, movie_pad=None):
    values = json.loads(config.read_text())
    paths = {name: Path(values[name]).resolve() for name in ('upstream', 'assets', 'decoder', 'audio', 'fades')}
    entry = NativeMovieEntry(manifest, build, window, **paths, muted=True)
    result = C.c_int(12345)
    check(entry.checked(0, C.byref(result)) == 6 and result.value == 12345,
          'unbound native movie entry rejects playback without changing caller result')
    guard_codes = []

    @Provider
    def failing(_context, _list, _result):
        nested = C.c_int(54321)
        guard_codes.extend([entry.bind(None, None), entry.checked(0, C.byref(nested))])
        guard_codes.append(nested.value)
        return 17

    check(entry.bind(C.cast(failing, C.c_void_p), None) == 0, 'test callback binds to native movie owner')
    foreign = []

    def other_thread():
        out = C.c_int(9876)
        foreign.extend([entry.checked(0, C.byref(out)), out.value])

    thread = threading.Thread(target=other_thread)
    thread.start()
    thread.join(5)
    check(not thread.is_alive() and foreign == [3, 9876], 'native movie entry rejects foreign thread')
    C.c_int.in_dll(frames, 'movie_request').value = 7
    check(entry.checked(0, C.byref(result)) == 7 and result.value == 12345,
          'provider failure remains separate from game movie result')
    check(guard_codes == [4, 4, 54321], 'native callback cannot unbind or reenter playback')
    check(C.c_int.in_dll(frames, 'movie_request').value == 0,
          'adapted original shell resets shared request after callback failure')
    failed = entry.info()
    check(not failed['busy'] and failed['failures'] == 1 and failed['provider_error'] == 17,
          'native owner records callback failure and releases busy state')
    check(entry.bind(None, None) == 0, 'failed provider releases binding')
    with entry:
        check(entry.play(0) == 1, 'native original movie shell invokes real host opening provider')
        check([clip['playback']['presents'] for clip in entry.playback['movies']] == [200, 3257],
              'real movie entry presents both complete opening movies')
        check(all(clip['playback']['audio']['queued_frames'] == 0 for clip in entry.playback['movies']),
              'real movie entry drains both opening audio streams')
        check(C.c_int.in_dll(frames, 'movie_request').value == 0, 'successful shell resets actual shared movie request')
        state = entry.info()
        check(state['starts'] == 2 and state['completions'] == 1 and state['invocations'] == 2,
              'native shell accounts for failed and successful provider invocations')
    check(not entry.info()['bound'], 'real host movie callback unbinds before game shutdown')
    natural_playback = entry.playback
    skips = []
    if values.get('verify_skip'):
        if movie_pad is None:
            raise ValueError('Skip verification requires the existing System source control.')
        original = entry.callback
        for case, press_frame, port, expected in (
                ('early_a', 15, 0, 47), ('mature_b', 60, 1, 76),
                ('held_then_repress', 60, 0, 76), ('first_connected_priority', 60, 0, 76)):
            polls = 0

            def scripted(samples):
                nonlocal polls
                for slot in range(4):
                    samples[slot].connected = 0
                    samples[slot].buttons = 0
                samples[port].connected = 1
                # Prime is source poll 0; movie frame 0 reads source poll 1.
                held = case == 'held_then_repress' and polls < 5
                if held or press_frame + 1 <= polls < press_frame + 6:
                    samples[port].buttons = 8
                if case == 'first_connected_priority':
                    samples[1].connected = 1
                    samples[1].buttons = 8 if 16 <= polls < 21 else 0
                polls += 1

            @Provider
            def armed(context, index, result):
                movie_pad['source'] = scripted
                try:
                    return original(context, index, result)
                finally:
                    movie_pad['source'] = None

            entry.callback = armed
            pads = WindowsInput.borrow(manifest['frames_DLL'], first_connected=True)
            before = pads.info().polls
            with entry:
                check(entry.play(0) == 1, 'embedded Start returns original opening result ' + case)
            check(len(entry.playback['movies']) == 1, 'embedded skip prevents second movie ' + case)
            clip = entry.playback['movies'][0]['playback']
            check(clip['presents'] == expected and polls == expected + 1,
                  'embedded skip follows original deferred/normal fade frame counts ' + case)
            check(clip['fades']['skipped'] and clip['fades']['start_presses'] == 1,
                  'held Start produces exactly one selected-controller press edge ' + case)
            check(entry.playback['input']['last_port'] == port,
                  'embedded movie selects original first-connected controller ' + case)
            after = pads.info().polls
            check(after > before and not pads.info().status,
                  'borrowed input preserves cumulative live owner state ' + case)
            with pads:
                pads.next_pad()
            check(pads.info().polls > after,
                  'game input remains usable after movie and borrowed-view release ' + case)
            skips.append(dict(case=case, source_polls=polls, playback=entry.playback,
                              polls_before=before, polls_after=after))
        entry.callback = original
    # A legacy caller must not continue into another mode after provider failure.
    child = ('import ctypes as C,os; '
             'directory=os.add_dll_directory(' + repr(str(Path(manifest['movie_DLL']).parent)) + '); '
             'C.CDLL(' + repr(manifest['movie_DLL']) + ').movie_play(0)')
    process = subprocess.run([sys.executable, '-B', '-c', child], capture_output=True, timeout=30)
    check(process.returncode == 74, 'legacy movie ABI exits nonzero on unbound provider failure')
    (output / 'movie_entry.json').write_text(json.dumps(dict(
        native_state=state, failed_state=failed, callback_guards=guard_codes,
        legacy_failure_exit_code=process.returncode, playback=natural_playback, skip_cases=skips,
        physical_av_sync_verified=False, full_dispatcher_integrated=False), indent=2) + '\n')
