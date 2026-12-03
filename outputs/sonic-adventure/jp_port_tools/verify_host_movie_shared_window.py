"""Verify opening clips borrow one native window and leave cleanup to its owner."""

import argparse
import hashlib
import json
from pathlib import Path

from host_movie_preview import preview
from host_movie_window import MovieWindow
from host_opening_sequence import opening_sequence
from host_windows_input import Sample, Source


def verify(args):
    callbacks = []

    def factory(index):
        polls = 0

        @Source
        def source(_context, samples):
            nonlocal polls
            for port in range(4):
                samples[port] = Sample()
            samples[0].connected = 1
            samples[0].buttons = 8 if index == 1 and 60 <= polls < 65 else 0
            polls += 1
            return 1

        callbacks.append(source)
        return source

    sequence = opening_sequence(args.upstream, args.assets, args.build, args.decoder,
                                args.audio, args.fades, args.input, muted=True,
                                input_source_factory=factory)
    clips = [movie['playback'] for movie in sequence['movies']]
    assert len(clips) == 2 and [clip['presents'] for clip in clips] == [200, 76]
    assert clips[0]['window_identity'] == clips[1]['window_identity']
    assert all(clip['borrowed_window'] for clip in clips)
    assert sequence['opening_completed'] and sequence['window_closed_after_sequence']
    assert clips[0]['audio']['queued_frames'] == 0 and clips[1]['fades']['skipped']
    movie = args.assets / 'SLH448_1.SFD'
    with MovieWindow(args.build, 640, 480) as display:
        try:
            preview(args.build, args.decoder, movie.with_suffix('.missing'), 320, 448,
                    30000, 1001, opening_geometry=True, display=display)
        except ValueError:
            pass
        else:
            raise AssertionError('Missing movie was accepted.')
        assert not display.closed and display.pump(display.window)
        reuse = preview(args.build, args.decoder, movie, 320, 448, 30000, 1001,
                        limit=2, opening_geometry=True, display=display)
        assert reuse['presents'] == 2 and not display.closed
    assert display.closed
    display.close()  # Idempotent owner cleanup.
    return dict(sequence=sequence, reuse_after_input_error=reuse,
                borrowed_window_survived_error=True, owner_cleanup_verified=True,
                overall_completion_percent=10, playable=False,
                source_sha256={name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                               for name in ('host_movie_window.py', 'host_movie_preview.py',
                                            'host_opening_sequence.py', 'verify_host_movie_shared_window.py')},
                limitations=['Audio/input sessions still restart between clips.',
                             'Original game startup dispatcher remains pending.'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('upstream', 'assets', 'build', 'decoder', 'audio', 'fades', 'input', 'report'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    result = verify(args)
    with args.report.open('x') as stream:
        json.dump(result, stream, indent=2)
        stream.write('\n')
    print('Same native window across both clips, borrowed-window error recovery and owner cleanup verified.')
