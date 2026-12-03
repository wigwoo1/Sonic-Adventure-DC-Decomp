"""Verify opening Start press edges through native input and movie cleanup."""

import argparse
import ctypes as C
import hashlib
import json
from pathlib import Path

from host_movie_preview import preview
from host_windows_audio import Info
from host_windows_input import Sample, Source


def verify(args):
    results = []
    for press_frame, expected_frames in ((15, 47), (60, 76)):
        polls = 0

        @Source
        def source(_context, samples):
            nonlocal polls
            for port in range(4):
                samples[port] = Sample()
            samples[0].connected = 1
            # Hold Start for several polls to also exercise native press edges.
            samples[0].buttons = 8 if press_frame <= polls < press_frame + 5 else 0
            polls += 1
            return 1

        result = preview(args.build, args.decoder, args.movie, 320, 448, 30000, 1001,
                         opening_geometry=True, audio_library=args.audio, mute_audio=True,
                         fade_build=args.fades, fade_frame=170,
                         input_library=args.input, input_source=source)
        assert result['presents'] == expected_frames, result
        assert result['fades']['skipped'] and result['fades']['start_presses'] == 1
        assert result['fades']['minimum_brightness'] == 0
        assert polls == expected_frames
        lib = C.CDLL(str(args.audio.resolve()))
        snapshot = lib.jp_audio_snapshot
        snapshot.argtypes, snapshot.restype = [C.POINTER(Info)], C.c_int
        info = Info()
        assert snapshot(C.byref(info)) == 0 and info.worker_live == 0
        result.update(press_frame=press_frame, input_polls=polls, audio_worker_closed=True)
        results.append(result)
    return dict(results=results, overall_completion_percent=10, playable=False,
                verification='Native input press edges, actual decoded/rendered movie and closed audio worker.',
                source_sha256={name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                               for name in ('host_movie_preview.py', 'host_movie_fades.py',
                                            'verify_host_movie_skip.py')},
                limitations=['Injected pad samples exercise the actual native input provider.',
                             'Physical key/controller operation was not manually exercised.',
                             'Skip audio-volume attenuation and original game dispatch remain pending.'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('build', 'decoder', 'movie', 'audio', 'fades', 'input', 'report'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    report = verify(args)
    with args.report.open('x') as stream:
        json.dump(report, stream, indent=2)
        stream.write('\n')
    print('Both opening skip paths and native audio-worker cleanup verified.')
